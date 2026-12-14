import dataclasses
import json
import smtplib
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import FakeJudge
from daybreak.delivery import (MAX_ATTEMPTS, Directory, Outbox, PermanentError, RetryLater, SlackSender,
                               SmtpSender, members, slack_escape)
from daybreak.lanterns import LanternStore
from daybreak.server import Platform, create_app
from test_lanterns import FakeAgent, FakeReviewer


class FakeEmail:
    def __init__(self):
        self.sent, self.fail = [], None

    def send(self, to, subject, text, headers):
        if self.fail:
            raise self.fail
        self.sent.append({"to": to, "subject": subject, "text": text, "headers": headers})
        return f"<{len(self.sent)}@test>"


class FakeSlack:
    api_url = "https://slack.test/api"

    def __init__(self):
        self.sent, self.updates, self.fail = [], [], None

    def send(self, to, text, blocks=None):
        if self.fail:
            raise self.fail
        self.sent.append({"to": to, "text": text, "blocks": blocks})
        return f"D_{to}|{len(self.sent)}.0"

    def update(self, ref, text, blocks=None):
        self.updates.append({"ref": ref, "text": text})


@pytest.fixture
def setup(store):
    lanterns = LanternStore(store)
    email, slack = FakeEmail(), FakeSlack()
    outbox = Outbox(lanterns, Directory({"alice": "U_ALICE", "bob": "U_BOB"}), email, slack,
                    public_url="https://daybreak.example.com")
    lanterns.outbox = outbox
    return lanterns, outbox, email, slack


def drain(outbox, now=None):
    out = {}
    for d in outbox.claim(now=now):
        s = outbox.deliver(d, now=now)
        out[s] = out.get(s, 0) + 1
    return out


def test_opt_in_per_channel_and_inbox_stays_the_record(setup):
    lanterns, outbox, email, slack = setup
    lantern = lanterns.create("alice", "Watcher", "x")
    lanterns.post_message(lantern["id"], "alice", "Before opting in", "nothing goes out")
    assert drain(outbox) == {}
    outbox.set_prefs("alice", email=True)
    lanterns.post_message(lantern["id"], "alice", "Big deal", "SO-1 closed for $31,250")
    assert drain(outbox) == {"sent": 1}
    assert email.sent[0]["to"] == "alice@example.com" and email.sent[0]["subject"] == "[Daybreak] Big deal"
    assert "SO-1 closed for $31,250" in email.sent[0]["text"] and "https://daybreak.example.com/#inbox" in email.sent[0]["text"]
    assert slack.sent == []
    assert len(lanterns.inbox({"id": "alice", "groups": []})) == 2      # both still in the inbox


def test_group_messages_reach_each_opted_in_member(setup):
    lanterns, outbox, email, slack = setup
    outbox.set_prefs("bob", slack=True)
    outbox.set_prefs("alice", email=True, slack=True)
    lantern = lanterns.create("alice", "Pulse", "x")
    lanterns.post_message(lantern["id"], "sales", "EMEA week", "EMEA closed $3.9M")
    assert members("sales") == ["alice", "bob"]
    assert drain(outbox) == {"sent": 3}
    assert sorted(s["to"] for s in slack.sent) == ["U_ALICE", "U_BOB"]
    assert [e["to"] for e in email.sent] == ["alice@example.com"]
    assert drain(outbox) == {}                                           # each goes once


def test_addresses_come_only_from_the_directory(setup):
    lanterns, outbox, *_ = setup
    with pytest.raises(ValueError, match="no slack address"):
        outbox.set_prefs("carol", slack=True)                           # carol has no Slack ID in the directory
    assert outbox.prefs("carol")["channels"]["email"]["address"] == "carol@example.com"
    no_slack = Outbox(lanterns, Directory({}), FakeEmail(), None)
    with pytest.raises(ValueError, match="not set up"):
        no_slack.set_prefs("alice", slack=True)


def test_slack_text_cannot_mention_or_disguise_links(setup):
    lanterns, outbox, email, slack = setup
    outbox.set_prefs("alice", slack=True)
    lantern = lanterns.create("alice", "W", "x")
    lanterns.post_message(lantern["id"], "alice", "<!channel> alert", "see <https://evil.example|your bank> & <@U_BOB>")
    drain(outbox)
    text = slack.sent[0]["text"]
    assert "<!channel>" not in text and "<@U_BOB>" not in text and "<https://evil" not in text
    assert "&lt;!channel&gt;" in text and "&amp;" in text
    assert text.endswith("<https://daybreak.example.com/#inbox|Open in Daybreak>")
    assert slack_escape("a<b>&c") == "a&lt;b&gt;&amp;c"


def test_approval_requests_notify_the_owner_and_are_skipped_once_decided(setup):
    lanterns, outbox, email, slack = setup
    outbox.set_prefs("alice", email=True)
    lantern = lanterns.create("alice", "Steward", "x")
    a = lanterns.request_approval(lantern["id"], None, "share_app", {"app_id": "app-1", "principal": "sales"}, "team asked")
    blocked = lanterns.request_approval(lantern["id"], None, "send_message", {"recipient": "bob"}, "x", status="blocked")
    claimed = outbox.claim()
    assert [d["ref_id"] for d in claimed] == [a["id"]]                   # blocked attempts never notify
    lanterns._x("UPDATE lantern_approvals SET status = 'rejected' WHERE id = ?", (a["id"],))
    assert outbox.deliver(claimed[0]) == "skipped"                       # decided before it went out
    b = lanterns.request_approval(lantern["id"], None, "share_app", {"app_id": "app-1", "principal": "sales"}, "again")
    assert drain(outbox) == {"sent": 1}
    assert "Approval needed" in email.sent[0]["subject"] and "share app app-1 with sales" in email.sent[0]["text"]
    outbox.set_prefs("alice", approvals=False)
    lanterns.request_approval(lantern["id"], None, "share_app", {"app_id": "app-1", "principal": "sales"}, "3rd")
    assert drain(outbox) == {}
    assert blocked["status"] == "blocked" and b["status"] == "pending"


def test_opting_out_before_sending_skips(setup):
    lanterns, outbox, email, _ = setup
    outbox.set_prefs("alice", email=True)
    lantern = lanterns.create("alice", "W", "x")
    lanterns.post_message(lantern["id"], "alice", "t", "b")
    outbox.set_prefs("alice", email=False)
    assert drain(outbox) == {"skipped": 1} and email.sent == []


def test_retries_with_backoff_then_gives_up(setup):
    lanterns, outbox, email, _ = setup
    outbox.set_prefs("alice", email=True)
    lantern = lanterns.create("alice", "W", "x")
    lanterns.post_message(lantern["id"], "alice", "t", "b")
    email.fail = RetryLater("SMTP unavailable")
    now = time.time()
    assert drain(outbox, now) == {"retry": 1}
    assert drain(outbox, now + 1) == {}                                  # waits for its backoff
    for i in range(MAX_ATTEMPTS - 2):
        now += 10_000
        assert drain(outbox, now) == {"retry": 1}
    now += 10_000
    assert drain(outbox, now) == {"failed": 1}
    [row] = outbox.recent("alice")
    assert row["status"] == "failed" and "gave up after 5 attempts" in row["last_error"]


def test_recovers_after_a_transient_failure_and_permanent_errors_fail_fast(setup):
    lanterns, outbox, email, slack = setup
    outbox.set_prefs("alice", email=True, slack=True)
    lantern = lanterns.create("alice", "W", "x")
    lanterns.post_message(lantern["id"], "alice", "t", "b")
    email.fail = RetryLater("down")
    slack.fail = PermanentError("Slack: channel_not_found")
    now = time.time()
    assert drain(outbox, now) == {"retry": 1, "failed": 1}
    email.fail = None
    assert drain(outbox, now + 61) == {"sent": 1}
    assert {r["channel"]: r["status"] for r in outbox.recent("alice")} == {"email": "sent", "slack": "failed"}


def test_a_stuck_claim_is_picked_up_again(setup):
    lanterns, outbox, email, _ = setup
    outbox.set_prefs("alice", email=True)
    lantern = lanterns.create("alice", "W", "x")
    lanterns.post_message(lantern["id"], "alice", "t", "b")
    now = time.time()
    assert len(outbox.claim(now=now)) == 1                              # a server claimed it, then died
    assert outbox.claim(now=now + 10) == []                             # nobody else takes it meanwhile
    assert drain(outbox, now + 200) == {"sent": 1}


def test_link_only_mode_keeps_content_out(setup):
    lanterns, outbox, email, slack = setup
    outbox.content = "link"
    outbox.set_prefs("alice", email=True)
    lantern = lanterns.create("alice", "W", "x")
    lanterns.post_message(lantern["id"], "alice", "Totals", "EMEA $3.9M")
    drain(outbox)
    assert "EMEA $3.9M" not in email.sent[0]["text"] and "Open Daybreak to read it." in email.sent[0]["text"]


def test_slack_sender_maps_errors():
    def handler(status, body, headers=None):
        return httpx.MockTransport(lambda req: httpx.Response(status, json=body, headers=headers or {}))

    import daybreak.delivery as d
    real = d.httpx.post
    try:
        for status, body, expect in [(200, {"ok": True, "ts": "9.1"}, None),
                                     (200, {"ok": False, "error": "channel_not_found"}, PermanentError),
                                     (200, {"ok": False, "error": "internal_error"}, RetryLater),
                                     (429, {"ok": False}, RetryLater), (503, {}, RetryLater)]:
            client = httpx.Client(transport=handler(status, body, {"Retry-After": "7"}))
            d.httpx.post = client.post
            s = SlackSender("xoxb-test", "https://slack.test/api")
            if expect is None:
                assert s.send("U1", "hi") == "U1|9.1"
            else:
                with pytest.raises(expect) as e:
                    s.send("U1", "hi")
                if status == 429:
                    assert e.value.after == 7.0
    finally:
        d.httpx.post = real


def test_smtp_sender_builds_a_safe_plain_message(monkeypatch):
    captured = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            captured["server"] = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context):
            captured["tls"] = True

        def login(self, u, p):
            captured["login"] = u

        def send_message(self, msg):
            captured["msg"] = msg
            return {}

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    SmtpSender("mail.test", 587, "daybreak@example.com", "starttls", "user", "pw").send(
        "alice@example.com", "Hi\r\nBcc: evil@example.com", "body text", {"X-Daybreak-Ref": "message-1"})
    msg = captured["msg"]
    assert captured["tls"] and captured["login"] == "user"
    assert msg["Bcc"] is None and msg["Subject"] == "Hi Bcc: evil@example.com"
    assert msg.get_content_type() == "text/plain" and msg["Auto-Submitted"] == "auto-generated"


async def test_http_preferences_and_end_to_end(registry_settings):
    settings = dataclasses.replace(registry_settings, slack_bot_token="xoxb-test", slack_users=(("alice", "U_ALICE"),),
                                   smtp_host="127.0.0.1", smtp_port=1)
    agent = FakeAgent()
    p = Platform(settings, judge=FakeJudge(), checkpointer=None, data_tools=[], lantern_agent_run=agent,
                 message_reviewer=FakeReviewer())
    fake_slack = FakeSlack()
    p.outbox.slack = fake_slack
    try:
        alice = TestClient(create_app(settings, p))
        alice.__enter__()
        alice.post("/api/login", json={"user": "alice"})
        prefs = alice.get("/api/me/notifications").json()
        assert prefs["slack"] is False and prefs["channels"]["slack"] == {"configured": True, "address": "U_ALICE"}
        assert alice.post("/api/me/notifications", json={"slack": True}).json()["slack"] is True
        other = p.lanterns.create("carol", "Not yours", "x")
        assert alice.post("/api/me/notifications", json={"instant": {other["id"]: True}}).status_code == 404
        mine = p.lanterns.create("alice", "Mine", "x")
        assert alice.post("/api/me/notifications", json={"instant": {mine["id"]: True}}).json()["instant_lanterns"][0]["name"] == "Mine"
        bob = TestClient(create_app(settings, p))
        bob.__enter__()
        bob.post("/api/login", json={"user": "bob"})
        assert bob.post("/api/me/notifications", json={"slack": True}).status_code == 400   # no Slack ID
        lantern = alice.post("/api/lanterns", json={"name": "N", "instructions": "x"}).json()
        p.lanterns.post_message(lantern["id"], "alice", "Hello", "World")
        await p.outbox.send_due()
        assert fake_slack.sent[0]["to"] == "U_ALICE"
        recent = alice.get("/api/me/notifications").json()["recent"]
        assert recent[0]["status"] == "sent" and recent[0]["channel"] == "slack"
        assert bob.get("/api/me/notifications").json()["recent"] == []
    finally:
        p.store.db.close()
