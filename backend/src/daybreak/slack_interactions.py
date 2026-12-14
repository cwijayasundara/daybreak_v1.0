"""Approve or reject Lantern requests from Slack buttons.

Slack posts each button click to POST /api/slack/interactions, signed with the app's signing secret:
X-Slack-Signature = "v0=" + HMAC-SHA256(secret, "v0:<X-Slack-Request-Timestamp>:<raw body>").
We check the signature and the timestamp (5 minutes), optionally the workspace, map the clicking Slack member to
a Daybreak user through the directory, and decide through the same path as the Daybreak UI (owner only, atomic,
re-checked against current access). Replays are harmless: a decided request cannot be decided again.

Slack wants an answer within 3 seconds, so we acknowledge at once and report the outcome by replacing the
original message (chat.update on the copy we sent, or the click's response_url as a fallback).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from urllib.parse import parse_qs, urlparse

import httpx

from daybreak.delivery import outcome_text, slack_escape

log = logging.getLogger("daybreak.slack")

TOLERANCE = 300
ACTIONS = {"daybreak_approve": True, "daybreak_reject": False}


class SlackRequestRejected(Exception):
    pass


def verify(secret: str, timestamp: str | None, body: bytes, signature: str | None, now: float | None = None) -> None:
    now = now or time.time()
    if not timestamp or not signature or not timestamp.isdigit() or abs(now - int(timestamp)) > TOLERANCE:
        raise SlackRequestRejected("bad or stale request")
    expected = "v0=" + hmac.new(secret.encode(), f"v0:{timestamp}:".encode() + body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise SlackRequestRejected("bad signature")


def parse(body: bytes) -> dict:
    form = parse_qs(body.decode("utf-8", "replace"))
    try:
        return json.loads(form["payload"][0])
    except (KeyError, IndexError, ValueError):
        raise SlackRequestRejected("no payload")


def safe_response_url(url: str | None, api_url: str) -> str | None:
    """Only ever post back to Slack itself (or, in tests, the configured Slack API host)."""
    if not url:
        return None
    u, api = urlparse(url), urlparse(api_url)
    if u.scheme == "https" and u.hostname and (u.hostname == "hooks.slack.com" or u.hostname.endswith(".slack.com")):
        return url
    if api.hostname and u.hostname == api.hostname and u.scheme == api.scheme and api.hostname != "slack.com":
        return url
    return None


class SlackInteractions:
    def __init__(self, lanterns, outbox, secret: str, team_id: str | None = None):
        self.lanterns, self.outbox, self.secret, self.team_id = lanterns, outbox, secret, team_id

    def handle(self, body: bytes, timestamp: str | None, signature: str | None, now: float | None = None) -> dict:
        """Verify and decide. Returns what happened; raises SlackRequestRejected for anything not from Slack."""
        verify(self.secret, timestamp, body, signature, now)
        payload = parse(body)
        if payload.get("type") != "block_actions":
            return {"ignored": payload.get("type")}
        if self.team_id and (payload.get("team") or {}).get("id") != self.team_id:
            raise SlackRequestRejected("wrong workspace")
        action = next((a for a in payload.get("actions", []) if a.get("action_id") in ACTIONS), None)
        if not action:
            return {"ignored": "unknown action"}
        try:
            approval_id = int(action.get("value", ""))
        except ValueError:
            return {"ignored": "bad value"}
        approve = ACTIONS[action["action_id"]]
        response_url = safe_response_url(payload.get("response_url"), self.outbox.slack.api_url if self.outbox.slack else "")
        slack_user = (payload.get("user") or {}).get("id", "")
        user_id = self.outbox.directory.user_for_slack(slack_user)
        if not user_id:
            self._reply(response_url, "Daybreak doesn't know who you are in Slack, so it can't take this decision. "
                                      "Ask an admin to add your Slack ID to the directory.", replace=False)
            return {"decided": False, "reason": "unknown Slack user"}
        from daybreak.enterprise_data import USERS
        from daybreak.appstore import Blocked, NotFound
        try:
            a = self.lanterns.decide(approval_id, {"id": user_id, **USERS[user_id]}, approve, via="slack")
        except NotFound:
            self._reply(response_url, "Only the Lantern's owner can decide this request.", replace=False)
            return {"decided": False, "reason": "not the owner"}
        except Blocked as e:
            self._reply(response_url, f"Nothing changed: {slack_escape(str(e))}.", replace=False)
            return {"decided": False, "reason": str(e)}
        # on_decided (called by decide) replaces the buttons with the outcome when we know the message; else:
        if not self._sent_copies(approval_id):
            self._reply(response_url, outcome_text({**a, "decided_by": user_id, "result": json.dumps(a.get("result"))
                                                    if a.get("result") is not None else None}), replace=True)
        return {"decided": True, "status": a["status"], "user": user_id}

    def _sent_copies(self, approval_id: int) -> bool:
        return bool(self.lanterns._x("SELECT 1 FROM deliveries WHERE kind = 'approval' AND ref_id = ? AND channel = 'slack' "
                                     "AND status = 'sent' AND provider_ref IS NOT NULL", (approval_id,)))

    def _reply(self, response_url: str | None, text: str, replace: bool) -> None:
        if not response_url:
            return
        try:
            httpx.post(response_url, timeout=10, json={"text": text, "replace_original": replace,
                                                        "response_type": "ephemeral"})
        except httpx.HTTPError as e:
            log.warning("Slack response_url failed: %s", type(e).__name__)
