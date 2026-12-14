"""Email and Slack delivery of Lantern messages and approval requests.

The Daybreak inbox stays the record; email and Slack carry copies. Delivery is opt-in per person and channel.
Addresses come from the company directory (never typed in by users), so a message can only reach the person
it was meant for. Sends go through an outbox in the platform database: queued when a message is created,
claimed atomically by whichever server's scheduler gets there first, retried with backoff, and re-checked just
before sending (the person may have opted out, an approval may already be decided).

Formatting is deliberately plain: email is text/plain, and Slack text is escaped so a message cannot ping
@channel, mention people or disguise a link.
"""
from __future__ import annotations

import asyncio
import json
import logging
import smtplib
import ssl
import re
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

import httpx
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from daybreak.enterprise_data import USERS

log = logging.getLogger("daybreak.delivery")

CHANNELS = ("email", "slack")
MAX_ATTEMPTS = 5
BACKOFF = [60, 300, 1800, 7200]       # seconds before attempts 2..5
CLAIM_LEASE = 120                     # a claimed send is retried by another server if not finished in this time
BATCH = 20
SLACK_PERMANENT = {"invalid_auth", "not_authed", "account_inactive", "token_revoked", "channel_not_found",
                   "user_not_found", "user_disabled", "cannot_dm_bot", "missing_scope", "is_archived",
                   "msg_too_long", "no_text", "invalid_arguments"}


class PermanentError(Exception):
    """Retrying cannot help (bad address, revoked token): mark failed at once."""


class RetryLater(Exception):
    def __init__(self, message: str, after: float | None = None):
        super().__init__(message)
        self.after = after


def members(principal: str) -> list[str]:
    """A recipient is a person or a group; groups expand to their members."""
    if principal in USERS:
        return [principal]
    return sorted(u for u, info in USERS.items() if principal in info["groups"])


def slack_escape(text: str) -> str:
    """Slack treats <...> as mentions and links, and & starts entities. Escape all three."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def one_line(text: str, limit: int = 180) -> str:
    return " ".join(text.split())[:limit]


# ---------------------------------------------------------------- digests and quiet hours

DIGESTS = ("off", "hourly", "daily")
DEFAULT_SCHEDULE = {"digest": "off", "digest_at": "08:00", "tz": "UTC", "quiet_start": None, "quiet_end": None}
QUIET_NOTE = "waiting for quiet hours to end"
DIGEST_ITEMS = 25          # items shown in one digest; the rest are summarised as "and N more"


def _hhmm(v: str) -> tuple[int, int]:
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v or ""):
        raise ValueError(f"{v!r} is not a time (use HH:MM, 24-hour)")
    h, m = v.split(":")
    return int(h), int(m)


def validate_schedule(s: dict) -> dict:
    out = {**DEFAULT_SCHEDULE, **{k: v for k, v in s.items() if k in DEFAULT_SCHEDULE}}
    if out["digest"] not in DIGESTS:
        raise ValueError("digest must be off, hourly or daily")
    _hhmm(out["digest_at"])
    try:
        ZoneInfo(out["tz"])
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"unknown time zone {out['tz']!r}")
    if bool(out["quiet_start"]) != bool(out["quiet_end"]):
        raise ValueError("quiet hours need both a start and an end")
    if out["quiet_start"]:
        if _hhmm(out["quiet_start"]) == _hhmm(out["quiet_end"]):
            raise ValueError("quiet hours must not start and end at the same time")
    return out


def _at(day: datetime, hhmm: str) -> datetime:
    h, m = _hhmm(hhmm)
    return day.replace(hour=h, minute=m, second=0, microsecond=0)


def quiet_until(sched: dict, now: float) -> float | None:
    """If now is inside the person's quiet hours, when they end (epoch seconds); otherwise None.
    Windows may cross midnight (22:00-07:00). Wall-clock arithmetic, so DST changes keep the local times."""
    if not sched.get("quiet_start"):
        return None
    tz = ZoneInfo(sched["tz"])
    local = datetime.fromtimestamp(now, tz)
    start, end = _hhmm(sched["quiet_start"]), _hhmm(sched["quiet_end"])
    t = (local.hour, local.minute)
    if start < end:
        inside = start <= t < end
        end_day = local
    else:                                       # crosses midnight
        inside = t >= start or t < end
        end_day = local + timedelta(days=1) if t >= start else local
    if not inside:
        return None
    return _at(end_day, sched["quiet_end"]).timestamp()


def next_digest(sched: dict, now: float) -> float | None:
    """When held messages next go out, or None when digests are off."""
    if sched["digest"] == "off":
        return None
    tz = ZoneInfo(sched["tz"])
    local = datetime.fromtimestamp(now, tz)
    if sched["digest"] == "hourly":
        return (local.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)).timestamp()
    candidate = _at(local, sched["digest_at"])
    if candidate.timestamp() <= now:
        candidate = _at(local + timedelta(days=1), sched["digest_at"])
    return candidate.timestamp()


class Directory:
    """Where to reach people. Demo: emails in the user directory, Slack IDs from DAYBREAK_SLACK_USERS."""

    def __init__(self, slack_users: dict[str, str] | None = None):
        self.slack_users = slack_users or {}

    def user_for_slack(self, slack_id: str) -> str | None:
        """Who a Slack member is, by the same directory (never by anything the request claims about itself)."""
        matches = [u for u, s in self.slack_users.items() if s == slack_id and u in USERS]
        return matches[0] if len(matches) == 1 else None

    def address(self, user_id: str, channel: str) -> str | None:
        if channel == "email":
            return USERS.get(user_id, {}).get("email")
        if channel == "slack":
            return self.slack_users.get(user_id)
        return None


class SmtpSender:
    def __init__(self, host: str, port: int, sender: str, security: str = "starttls",
                 username: str | None = None, password: str | None = None, timeout: float = 20):
        self.host, self.port, self.sender, self.security = host, port, sender, security
        self.username, self.password, self.timeout = username, password, timeout

    def send(self, to: str, subject: str, text: str, headers: dict[str, str]) -> str:
        msg = EmailMessage()
        msg["From"] = formataddr(("Daybreak", self.sender))
        msg["To"] = to
        msg["Subject"] = one_line(subject, 200)          # no CR/LF can reach a header
        msg["Message-ID"] = make_msgid(domain=self.sender.split("@")[-1])
        msg["Auto-Submitted"] = "auto-generated"
        for k, v in headers.items():
            msg[k] = one_line(v, 200)
        msg.set_content(text)                            # text/plain only
        try:
            if self.security == "ssl":
                smtp = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout, context=ssl.create_default_context())
            else:
                smtp = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
            with smtp:
                if self.security == "starttls":
                    smtp.starttls(context=ssl.create_default_context())
                if self.username:
                    smtp.login(self.username, self.password or "")
                refused = smtp.send_message(msg)
            if refused:
                raise PermanentError(f"recipient refused: {list(refused.values())[0]}")
        except smtplib.SMTPRecipientsRefused as e:
            raise PermanentError(f"recipient refused: {list(e.recipients.values())[0]}")
        except smtplib.SMTPAuthenticationError as e:
            raise PermanentError(f"SMTP login failed ({e.smtp_code})")
        except smtplib.SMTPResponseException as e:
            if 500 <= e.smtp_code < 600:
                raise PermanentError(f"SMTP {e.smtp_code}")
            raise RetryLater(f"SMTP {e.smtp_code}")
        except (OSError, smtplib.SMTPException) as e:
            raise RetryLater(f"SMTP unavailable: {type(e).__name__}")
        return msg["Message-ID"]


class SlackSender:
    def __init__(self, token: str, api_url: str = "https://slack.com/api", timeout: float = 15):
        self.token, self.api_url, self.timeout = token, api_url.rstrip("/"), timeout

    def send(self, to: str, text: str, blocks: list | None = None) -> str:
        """to: a Slack member ID (the bot DMs them). Needs the chat:write scope (and im:write for DMs).
        Returns "<channel>|<ts>", which chat.update needs to change the message later."""
        payload = {"channel": to, "text": text, "unfurl_links": False, "unfurl_media": False, "mrkdwn": True}
        if blocks:
            payload["blocks"] = blocks
        body = self._call("chat.postMessage", payload)
        return f"{body.get('channel', to)}|{body.get('ts', '')}"

    def update(self, ref: str, text: str, blocks: list | None = None) -> None:
        channel, _, ts = ref.partition("|")
        if not ts:
            raise PermanentError("no message reference to update")
        self._call("chat.update", {"channel": channel, "ts": ts, "text": text, "blocks": blocks or []})

    def _call(self, method: str, payload: dict) -> dict:
        try:
            r = httpx.post(f"{self.api_url}/{method}", timeout=self.timeout,
                           headers={"Authorization": f"Bearer {self.token}"}, json=payload)
        except httpx.HTTPError as e:
            raise RetryLater(f"Slack unavailable: {type(e).__name__}")
        if r.status_code == 429:
            raise RetryLater("Slack rate limit", after=float(r.headers.get("Retry-After", "30")))
        if r.status_code >= 500:
            raise RetryLater(f"Slack HTTP {r.status_code}")
        try:
            body = r.json()
        except ValueError:
            raise RetryLater(f"Slack HTTP {r.status_code}")
        if not body.get("ok"):
            err = str(body.get("error", "unknown"))
            if err in SLACK_PERMANENT:
                raise PermanentError(f"Slack: {err}")
            raise RetryLater(f"Slack: {err}")
        return body


class Outbox:
    def __init__(self, lanterns, directory: Directory, email: SmtpSender | None = None,
                 slack: SlackSender | None = None, public_url: str = "http://127.0.0.1:8010",
                 content: str = "full", slack_interactive: bool = False):
        self.lanterns, self.db = lanterns, lanterns.db
        self.directory, self.email, self.slack = directory, email, slack
        self.public_url, self.content = public_url.rstrip("/"), content
        self.slack_interactive = slack_interactive      # set when a Slack signing secret is configured

    def _x(self, sql, args=()):
        return self.db.execute(sql, args)

    # ------------------------------------------------------------ availability and preferences
    def available(self) -> dict[str, bool]:
        return {"email": self.email is not None, "slack": self.slack is not None}

    def prefs(self, user_id: str) -> dict:
        rows = self._x("SELECT email, slack, approvals FROM user_delivery_prefs WHERE user_id = ?", (user_id,))
        p = rows[0] if rows else {"email": 0, "slack": 0, "approvals": 1}
        avail = self.available()
        return {
            "email": bool(p["email"]), "slack": bool(p["slack"]), "approvals": bool(p["approvals"]),
            "channels": {c: {"configured": avail[c], "address": self.directory.address(user_id, c)} for c in CHANNELS},
            "slack_buttons": self.slack_interactive,
            "schedule": self.schedule(user_id),
            "instant_lanterns": self.instant_lanterns(user_id),
        }

    # ------------------------------------------------------------ per-Lantern overrides (the recipient's choice)
    def instant_lanterns(self, user_id: str) -> list[dict]:
        rows = self._x("SELECT i.lantern_id AS id, l.name, l.owner, l.status FROM user_lantern_instant i "
                       "JOIN lanterns l ON l.id = i.lantern_id WHERE i.user_id = ? ORDER BY l.name", (user_id,))
        return [{**r, "mine": r["owner"] == user_id} for r in rows]

    def _may_override(self, user: dict, lantern_id: str) -> bool:
        """Your own Lanterns, or ones that have messaged you (directly or through one of your groups)."""
        rows = self._x("SELECT owner FROM lanterns WHERE id = ?", (lantern_id,))
        if not rows:
            return False
        if rows[0]["owner"] == user["id"]:
            return True
        principals = [user["id"], *user.get("groups", [])]
        marks = ",".join("?" * len(principals))
        return bool(self._x(f"SELECT 1 FROM lantern_messages WHERE lantern_id = ? AND recipient IN ({marks}) LIMIT 1",
                            (lantern_id, *principals)))

    def set_instant(self, user: dict, lantern_id: str, on: bool, now: float | None = None) -> list[dict]:
        """Messages from this Lantern skip this person's digest (quiet hours still apply)."""
        now = now or time.time()
        if not self._may_override(user, lantern_id):
            raise LookupError("no such Lantern")
        if on:
            self._x("INSERT INTO user_lantern_instant (user_id, lantern_id, created_at) VALUES (?,?,?) "
                    "ON CONFLICT DO NOTHING", (user["id"], lantern_id, now))
            # anything from it already waiting in the digest goes now
            self._x("UPDATE deliveries SET status = 'pending', next_attempt_at = ? WHERE recipient = ? AND status = 'held' "
                    "AND kind = 'message' AND ref_id IN (SELECT id FROM lantern_messages WHERE lantern_id = ?)",
                    (now, user["id"], lantern_id))
        else:
            self._x("DELETE FROM user_lantern_instant WHERE user_id = ? AND lantern_id = ?", (user["id"], lantern_id))
        self.lanterns.apps.audit(user["id"], None, "delivery_lantern_instant", {"lantern": lantern_id, "on": on})
        return self.instant_lanterns(user["id"])

    def _is_instant(self, user_id: str, lantern_id: str | None) -> bool:
        return bool(lantern_id) and bool(self._x("SELECT 1 FROM user_lantern_instant WHERE user_id = ? AND lantern_id = ?",
                                                  (user_id, lantern_id)))

    def schedule(self, user_id: str) -> dict:
        rows = self._x("SELECT digest, digest_at, tz, quiet_start, quiet_end FROM user_delivery_schedule WHERE user_id = ?",
                       (user_id,))
        return {**DEFAULT_SCHEDULE, **rows[0]} if rows else dict(DEFAULT_SCHEDULE)

    def set_schedule(self, user_id: str, changes: dict, now: float | None = None) -> dict:
        """Change digest and quiet-hour settings. Messages already held follow the new settings at once."""
        now = now or time.time()
        new = validate_schedule({**self.schedule(user_id), **changes})
        self._x("INSERT INTO user_delivery_schedule (user_id, digest, digest_at, tz, quiet_start, quiet_end, updated_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT (user_id) DO UPDATE SET digest = excluded.digest, "
                "digest_at = excluded.digest_at, tz = excluded.tz, quiet_start = excluded.quiet_start, "
                "quiet_end = excluded.quiet_end, updated_at = excluded.updated_at",
                (user_id, new["digest"], new["digest_at"], new["tz"], new["quiet_start"], new["quiet_end"], now))
        # Anything waiting only for quiet hours is re-checked now against the new settings.
        self._x("UPDATE deliveries SET next_attempt_at = ?, last_error = NULL WHERE recipient = ? AND status = 'pending' "
                "AND last_error = ?", (now, user_id, QUIET_NOTE))
        when = next_digest(new, now)
        if when is None:      # digests turned off: everything held goes out now (quiet hours still apply)
            self._x("UPDATE deliveries SET status = 'pending', next_attempt_at = ? WHERE recipient = ? AND status = 'held'",
                    (now, user_id))
        else:
            self._x("UPDATE deliveries SET next_attempt_at = ? WHERE recipient = ? AND status = 'held'", (when, user_id))
        self.lanterns.apps.audit(user_id, None, "delivery_schedule", new)
        return new

    def set_prefs(self, user_id: str, email: bool | None = None, slack: bool | None = None,
                  approvals: bool | None = None) -> dict:
        cur = self.prefs(user_id)
        new = {"email": cur["email"] if email is None else bool(email),
               "slack": cur["slack"] if slack is None else bool(slack),
               "approvals": cur["approvals"] if approvals is None else bool(approvals)}
        for c in CHANNELS:
            if new[c] and not cur["channels"][c]["configured"]:
                raise ValueError(f"{c} delivery is not set up on this server")
            if new[c] and not cur["channels"][c]["address"]:
                raise ValueError(f"the directory has no {c} address for you")
        self._x("INSERT INTO user_delivery_prefs (user_id, email, slack, approvals, updated_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT (user_id) DO UPDATE SET email = excluded.email, slack = excluded.slack, "
                "approvals = excluded.approvals, updated_at = excluded.updated_at",
                (user_id, int(new["email"]), int(new["slack"]), int(new["approvals"]), time.time()))
        self.lanterns.apps.audit(user_id, None, "delivery_prefs", new)
        return self.prefs(user_id)

    def _wants(self, user_id: str, channel: str, kind: str) -> bool:
        p = self.prefs(user_id)
        if not p[channel] or not p["channels"][channel]["configured"] or not p["channels"][channel]["address"]:
            return False
        return kind != "approval" or p["approvals"]

    # ------------------------------------------------------------ queueing
    def _enqueue(self, kind: str, ref_id: int, people: list[str], now: float, lantern_id: str | None = None) -> int:
        n = 0
        for person in people:
            # Messages wait for the person's digest unless they chose "right away" for this Lantern; approval
            # requests need a decision, so they never do.
            digest = kind == "message" and not self._is_instant(person, lantern_id)
            when = next_digest(self.schedule(person), now) if digest else None
            status, at = ("held", when) if when else ("pending", now)
            for channel in CHANNELS:
                if self._wants(person, channel, kind):
                    n += len(self._x(
                        "INSERT INTO deliveries (kind, ref_id, recipient, channel, status, attempts, next_attempt_at, "
                        "created_at) VALUES (?,?,?,?,?,0,?,?) ON CONFLICT DO NOTHING RETURNING id",
                        (kind, ref_id, person, channel, status, at, now)))
        return n

    def on_message(self, message_id: int, now: float | None = None) -> int:
        m = self._x("SELECT recipient, lantern_id FROM lantern_messages WHERE id = ?", (message_id,))
        return (self._enqueue("message", message_id, members(m[0]["recipient"]), now or time.time(), m[0]["lantern_id"])
                if m else 0)

    def on_approval(self, approval_id: int, now: float | None = None) -> int:
        a = self._x("SELECT a.status, l.owner FROM lantern_approvals a JOIN lanterns l ON l.id = a.lantern_id "
                    "WHERE a.id = ?", (approval_id,))
        if not a or a[0]["status"] != "pending":
            return 0
        return self._enqueue("approval", approval_id, [a[0]["owner"]], now or time.time())

    # ------------------------------------------------------------ rendering
    def _render(self, d: dict) -> dict | None:
        """What to send, or None if it should no longer go out."""
        link = f"{self.public_url}/#inbox"
        if d["kind"] == "message":
            rows = self._x("SELECT m.*, l.name AS lantern_name, l.owner FROM lantern_messages m "
                           "JOIN lanterns l ON l.id = m.lantern_id WHERE m.id = ?", (d["ref_id"],))
            if not rows or d["recipient"] not in members(rows[0]["recipient"]):
                return None
            m = rows[0]
            sender = f'{m["lantern_name"]} (a Lantern of {USERS.get(m["owner"], {}).get("name", m["owner"])})'
            body = m["body"] if self.content == "full" else "Open Daybreak to read it."
            return {"subject": f'[Daybreak] {m["title"]}', "title": m["title"], "sender": sender, "body": body,
                    "link": link, "ref": f"message-{m['id']}"}
        rows = self._x("SELECT a.*, l.name AS lantern_name FROM lantern_approvals a "
                       "JOIN lanterns l ON l.id = a.lantern_id WHERE a.id = ?", (d["ref_id"],))
        if not rows or rows[0]["status"] != "pending":
            return None                                   # decided or expired since: nothing to ask
        a = rows[0]
        params = json.loads(a["params"])
        what = {"send_message": f'send a message to {params.get("recipient")}: "{params.get("title", "")}"',
                "publish_version": f'publish v{params.get("version")} of app {params.get("app_name") or params.get("app_id")}',
                "share_app": f'share app {params.get("app_name") or params.get("app_id")} with {params.get("principal")}'}.get(a["kind"], a["kind"])
        body = (f"{a['lantern_name']} wants to {what}.\n\nWhy: {a['reason']}\n\n"
                f"Nothing happens until you approve it in Daybreak. It expires "
                f"{time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(a['expires_at']))}.")
        detail = ""
        if a["kind"] == "send_message" and self.content == "full":
            review = params.get("review") or {}
            detail = (f"\n\nThe message:\n{params.get('body', '')}\n\nReview: "
                      f"{'passed' if review.get('pass') else 'not passed'}"
                      f"{' (score ' + format(review.get('score', 0), '.2f') + ')' if review else ''}"
                      f"{' - ' + review.get('summary', '') if review.get('summary') else ''}")
        return {"subject": f"[Daybreak] Approval needed: {a['lantern_name']}", "title": "Approval needed",
                "sender": a["lantern_name"], "body": body + detail, "link": link, "ref": f"approval-{a['id']}",
                "approval_id": a["id"], "what": what,
                # approving blind is not allowed: a message's text must be visible where the button is
                "buttons": a["kind"] != "send_message" or self.content == "full"}

    def _send(self, d: dict, r: dict) -> str:
        to = self.directory.address(d["recipient"], d["channel"])
        if not to:
            raise PermanentError(f"no {d['channel']} address in the directory")
        if d["channel"] == "email":
            if not self.email:
                raise PermanentError("email is not set up")
            text = (f"{r['title']}\nSent by {r['sender']}\n\n{r['body']}\n\n-- \nOpen in Daybreak: {r['link']}\n"
                    f"You get these because you turned on email in Daybreak's notification settings.\n")
            return self.email.send(to, r["subject"], text, {"X-Daybreak-Ref": r["ref"]})
        if not self.slack:
            raise PermanentError("Slack is not set up")
        text = (f"*{slack_escape(r['title'])}*\n_Sent by {slack_escape(r['sender'])}_\n\n{slack_escape(r['body'])}"
                f"\n\n<{r['link']}|Open in Daybreak>")[:2900]
        blocks = None
        if d["kind"] == "approval" and self.slack_interactive and r.get("buttons"):
            blocks = approval_blocks(text, r["approval_id"], r["what"])
        return self.slack.send(to, text, blocks)

    def on_decided(self, approval_id: int) -> int:
        """Replace the buttons on every Slack copy of this approval request with its outcome."""
        if not self.slack:
            return 0
        rows = self._x("SELECT a.status, a.decided_by, a.result, l.name AS lantern_name FROM lantern_approvals a "
                       "JOIN lanterns l ON l.id = a.lantern_id WHERE a.id = ?", (approval_id,))
        sent = self._x("SELECT provider_ref FROM deliveries WHERE kind = 'approval' AND ref_id = ? AND channel = 'slack' "
                       "AND status = 'sent' AND provider_ref IS NOT NULL", (approval_id,))
        if not rows or not sent:
            return 0
        text = outcome_text(rows[0])
        n = 0
        for s in sent:
            try:
                self.slack.update(s["provider_ref"], text, [{"type": "section", "text": {"type": "mrkdwn", "text": text}}])
                n += 1
            except (PermanentError, RetryLater) as e:
                log.warning("could not update Slack message for approval %s: %s", approval_id, e)
        return n

    # ------------------------------------------------------------ worker
    def claim(self, now: float | None = None, limit: int = BATCH) -> list[dict]:
        now = now or time.time()
        return self._x(
            "UPDATE deliveries SET status = 'sending', attempts = attempts + 1, next_attempt_at = ? "
            "WHERE id IN (SELECT id FROM deliveries WHERE status IN ('pending', 'sending') AND next_attempt_at <= ? "
            "ORDER BY id LIMIT ?) AND next_attempt_at <= ? RETURNING *",
            (now + CLAIM_LEASE, now, limit, now))

    def deliver(self, d: dict, now: float | None = None) -> str:
        now = now or time.time()
        try:
            if not self._wants(d["recipient"], d["channel"], d["kind"]):
                return self._finish(d, "skipped", "turned off by the recipient")
            quiet = quiet_until(self.schedule(d["recipient"]), now)
            if quiet:             # not an attempt: wait for the end of quiet hours
                self._x("UPDATE deliveries SET status = 'pending', attempts = attempts - 1, next_attempt_at = ?, "
                        "last_error = ? WHERE id = ?", (quiet, QUIET_NOTE, d["id"]))
                return "deferred"
            r = self._render(d)
            if r is None:
                return self._finish(d, "skipped", "no longer relevant")
            ref = self._send(d, r)
            return self._finish(d, "sent", None, ref, now)
        except PermanentError as e:
            return self._finish(d, "failed", str(e))
        except RetryLater as e:
            if d["attempts"] >= MAX_ATTEMPTS:
                return self._finish(d, "failed", f"gave up after {d['attempts']} attempts: {e}")
            wait = e.after or BACKOFF[min(d["attempts"] - 1, len(BACKOFF) - 1)]
            self._x("UPDATE deliveries SET status = 'pending', next_attempt_at = ?, last_error = ? WHERE id = ?",
                    (now + wait, str(e)[:500], d["id"]))
            return "retry"
        except Exception as e:                            # a bug: keep the row, retry later, log it
            log.exception("delivery %s crashed", d["id"])
            self._x("UPDATE deliveries SET status = 'pending', next_attempt_at = ?, last_error = ? WHERE id = ?",
                    (now + BACKOFF[-1], f"internal error: {type(e).__name__}", d["id"]))
            return "retry"

    def _finish(self, d, status, error=None, ref=None, now=None) -> str:
        self._x("UPDATE deliveries SET status = ?, last_error = ?, provider_ref = ?, sent_at = ? WHERE id = ?",
                (status, error and error[:500], ref, (now or time.time()) if status == "sent" else None, d["id"]))
        return status

    # ------------------------------------------------------------ digests
    def claim_digests(self, now: float | None = None) -> list[list[dict]]:
        """Held messages whose digest time has come, one batch per person and channel, claimed atomically."""
        now = now or time.time()
        groups = self._x("SELECT DISTINCT recipient, channel FROM deliveries WHERE status IN ('held', 'digesting') "
                         "AND next_attempt_at <= ?", (now,))
        batches = []
        for g in groups:
            rows = self._x("UPDATE deliveries SET status = 'digesting', attempts = attempts + 1, next_attempt_at = ? "
                           "WHERE recipient = ? AND channel = ? AND status IN ('held', 'digesting') "
                           "AND next_attempt_at <= ? RETURNING *", (now + CLAIM_LEASE, g["recipient"], g["channel"], now))
            if rows:
                batches.append(sorted(rows, key=lambda r: r["id"]))
        return batches

    def _set(self, rows: list[dict], sql: str, *args) -> None:
        for r in rows:
            self._x(f"UPDATE deliveries SET {sql} WHERE id = ?", (*args, r["id"]))

    def deliver_digest(self, rows: list[dict], now: float | None = None) -> str:
        now = now or time.time()
        first = rows[0]
        person, channel = first["recipient"], first["channel"]
        try:
            if not self._wants(person, channel, "message"):
                self._set(rows, "status = 'skipped', last_error = ?", "turned off by the recipient")
                return "skipped"
            sched = self.schedule(person)
            quiet = quiet_until(sched, now)
            if quiet:
                self._set(rows, "status = 'held', attempts = attempts - 1, next_attempt_at = ?, last_error = ?",
                          quiet, QUIET_NOTE)
                return "deferred"
            items, stale = [], []
            for r in rows:
                rendered = self._render(r)
                (items if rendered else stale).append((r, rendered))
            if stale:
                self._set([r for r, _ in stale], "status = 'skipped', last_error = ?", "no longer relevant")
            if not items:
                return "skipped"
            ref = self._send_digest(person, channel, [x for _, x in items])
            self._set([r for r, _ in items], "status = 'sent', provider_ref = ?, sent_at = ?, last_error = NULL", ref, now)
            return "sent"
        except PermanentError as e:
            self._set(rows, "status = 'failed', last_error = ?", str(e)[:500])
            return "failed"
        except RetryLater as e:
            attempts = max(r["attempts"] for r in rows)
            if attempts >= MAX_ATTEMPTS:
                self._set(rows, "status = 'failed', last_error = ?", f"gave up after {attempts} attempts: {e}"[:500])
                return "failed"
            wait = e.after or BACKOFF[min(attempts - 1, len(BACKOFF) - 1)]
            self._set(rows, "status = 'held', next_attempt_at = ?, last_error = ?", now + wait, str(e)[:500])
            return "retry"

    def _send_digest(self, person: str, channel: str, items: list[dict]) -> str:
        to = self.directory.address(person, channel)
        if not to:
            raise PermanentError(f"no {channel} address in the directory")
        n = len(items)
        shown, rest = items[:DIGEST_ITEMS], n - min(n, DIGEST_ITEMS)
        link = f"{self.public_url}/#inbox"
        noun = "message" if n == 1 else "messages"
        if channel == "email":
            if not self.email:
                raise PermanentError("email is not set up")
            parts = [f"{n} new Lantern {noun} since your last digest.", ""]
            for it in shown:
                parts += [f"* {it['title']}  (sent by {it['sender']})"]
                if self.content == "full":
                    parts += ["  " + it["body"][:600].replace("\n", "\n  "), ""]
            if rest:
                parts += [f"...and {rest} more in Daybreak.", ""]
            parts += ["-- ", f"Open in Daybreak: {link}",
                      "You get a digest because you chose one in Daybreak's notification settings."]
            return self.email.send(to, f"[Daybreak] Digest: {n} new {noun}", "\n".join(parts) + "\n",
                                   {"X-Daybreak-Ref": "digest"})
        if not self.slack:
            raise PermanentError("Slack is not set up")
        lines = [f"*Daybreak digest: {n} new {noun}*"]
        for it in shown:
            lines.append(f"• *{slack_escape(it['title'])}* _({slack_escape(it['sender'])})_")
            if self.content == "full":
                lines.append("    " + slack_escape(one_line(it["body"], 280)))
        if rest:
            lines.append(f"…and {rest} more")
        lines.append(f"<{link}|Open in Daybreak>")
        return self.slack.send(to, "\n".join(lines)[:2900])

    async def send_due(self) -> dict:
        out: dict[str, int] = {}
        for d in await asyncio.to_thread(self.claim):
            s = await asyncio.to_thread(self.deliver, d)
            out[s] = out.get(s, 0) + 1
        for batch in await asyncio.to_thread(self.claim_digests):
            s = "digest_" + await asyncio.to_thread(self.deliver_digest, batch)
            out[s] = out.get(s, 0) + 1
        return out

    def recent(self, user_id: str, limit: int = 30) -> list[dict]:
        return self._x("SELECT id, kind, ref_id, channel, status, attempts, last_error, created_at, sent_at, next_attempt_at "
                       "FROM deliveries WHERE recipient = ? ORDER BY id DESC LIMIT ?", (user_id, limit))


def approval_blocks(text: str, approval_id: int, what: str) -> list:
    """Block Kit for an approval request: the (already escaped) text, then Approve (with a confirm step) and Reject."""
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": text}},
        {"type": "actions", "block_id": f"daybreak_approval_{approval_id}", "elements": [
            {"type": "button", "action_id": "daybreak_approve", "style": "primary", "value": str(approval_id),
             "text": {"type": "plain_text", "text": "Approve"},
             "confirm": {"title": {"type": "plain_text", "text": "Approve this?"},
                         "text": {"type": "plain_text", "text": f"The Lantern will {what}."[:300]},
                         "confirm": {"type": "plain_text", "text": "Approve"},
                         "deny": {"type": "plain_text", "text": "Cancel"}}},
            {"type": "button", "action_id": "daybreak_reject", "value": str(approval_id),
             "text": {"type": "plain_text", "text": "Reject"}},
        ]},
    ]


def outcome_text(a: dict) -> str:
    who = USERS.get(a.get("decided_by") or "", {}).get("name", a.get("decided_by") or "")
    status = a["status"]
    name = slack_escape(a["lantern_name"])
    if status == "done":
        return f"*Approved* by {slack_escape(who)}: {name}'s request was carried out."
    if status == "failed":
        err = json.loads(a["result"]).get("error", "") if a.get("result") else ""
        return f"*Approved* by {slack_escape(who)}, but it could not be done: {slack_escape(err)}"
    if status == "rejected":
        return f"*Rejected* by {slack_escape(who)}: {name}'s request will not go ahead."
    if status == "expired":
        return f"*Expired:* {name}'s request was not decided in time."
    return f"{name}'s request is {slack_escape(status)}."


def build_outbox(settings, lanterns) -> Outbox:
    email = slack = None
    if settings.smtp_host:
        email = SmtpSender(settings.smtp_host, settings.smtp_port, settings.smtp_from, settings.smtp_security,
                           settings.smtp_user, settings.smtp_password)
    if settings.slack_bot_token:
        slack = SlackSender(settings.slack_bot_token, settings.slack_api_url)
    return Outbox(lanterns, Directory(dict(settings.slack_users)), email, slack, settings.public_url,
                  settings.delivery_content, slack_interactive=bool(slack and settings.slack_signing_secret))
