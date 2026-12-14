import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from conftest import FakeJudge
from daybreak.delivery import Directory, Outbox
from daybreak.lanterns import LanternStore
from daybreak.server import Platform, create_app
from daybreak.slack_interactions import SlackInteractions, SlackRequestRejected, safe_response_url, verify
from test_delivery import FakeSlack, drain
from test_lanterns import FakeAgent, FakeReviewer

SECRET = "slack-signing-secret"


def signed(payload: dict, ts: int | None = None, secret: str = SECRET):
    body = urlencode({"payload": json.dumps(payload)}).encode()
    ts = str(ts or int(time.time()))
    sig = "v0=" + hmac.new(secret.encode(), f"v0:{ts}:".encode() + body, hashlib.sha256).hexdigest()
    return body, ts, sig


def click(approval_id, slack_user="U_ALICE", action="daybreak_approve", team="T1"):
    return {"type": "block_actions", "team": {"id": team}, "user": {"id": slack_user},
            "response_url": "https://hooks.slack.com/actions/T1/1/abc",
            "actions": [{"action_id": action, "value": str(approval_id)}]}


@pytest.fixture
def env(store, monkeypatch):
    lanterns = LanternStore(store)
    slack = FakeSlack()
    outbox = Outbox(lanterns, Directory({"alice": "U_ALICE", "bob": "U_BOB"}), None, slack, slack_interactive=True)
    lanterns.outbox = outbox
    replies = []
    monkeypatch.setattr("daybreak.slack_interactions.httpx.post", lambda url, **kw: replies.append((url, kw["json"])))
    outbox.set_prefs("alice", slack=True)
    lantern = lanterns.create("alice", "Steward", "x")
    return lanterns, outbox, slack, replies, lantern, SlackInteractions(lanterns, outbox, SECRET, team_id="T1")


def share_request(lanterns, lantern, app_id="app-missing"):
    return lanterns.request_approval(lantern["id"], None, "share_app", {"app_id": app_id, "principal": "sales"}, "asked")


def test_approval_messages_carry_buttons_with_a_confirm_step(env):
    lanterns, outbox, slack, _, lantern, _ = env
    a = share_request(lanterns, lantern)
    drain(outbox)
    blocks = slack.sent[0]["blocks"]
    actions = blocks[1]["elements"]
    assert [b["action_id"] for b in actions] == ["daybreak_approve", "daybreak_reject"]
    assert actions[0]["value"] == str(a["id"]) and "confirm" in actions[0]
    assert "share app app-missing with sales" in actions[0]["confirm"]["text"]["text"]
    lanterns.post_message(lantern["id"], "alice", "note", "plain")
    drain(outbox)
    assert slack.sent[1]["blocks"] is None                       # ordinary messages: no buttons


def test_message_approvals_show_the_text_and_never_get_blind_buttons(env):
    lanterns, outbox, slack, _, lantern, _ = env
    lanterns.request_approval(lantern["id"], None, "send_message",
                              {"recipient": "sales", "title": "Week", "body": "EMEA closed $3.9M",
                               "review": {"pass": True, "score": 0.97, "summary": "accurate"}}, "weekly")
    drain(outbox)
    assert "EMEA closed $3.9M" in slack.sent[0]["text"] and "score 0.97" in slack.sent[0]["text"]
    assert slack.sent[0]["blocks"] is not None
    outbox.content = "link"
    lanterns.request_approval(lantern["id"], None, "send_message", {"recipient": "sales", "title": "W", "body": "x"}, "r")
    drain(outbox)
    assert slack.sent[1]["blocks"] is None and "x" not in slack.sent[1]["text"].split("\n")[3:4]


def test_owner_rejects_from_slack_and_the_message_is_updated(env):
    lanterns, outbox, slack, replies, lantern, handler = env
    a = share_request(lanterns, lantern)
    drain(outbox)
    out = handler.handle(*signed(click(a["id"], action="daybreak_reject")))
    assert out == {"decided": True, "status": "rejected", "user": "alice"}
    assert lanterns.approvals("alice", status=None)[0]["decided_by"] == "alice"
    assert slack.updates[0]["ref"] == "D_U_ALICE|1.0" and "*Rejected* by Alice Chen" in slack.updates[0]["text"]
    audit = lanterns._x("SELECT detail FROM audit WHERE action = 'lantern_approval_rejected'")
    assert json.loads(audit[-1]["detail"])["via"] == "slack"
    again = handler.handle(*signed(click(a["id"])))              # replay or a late second click
    assert again["decided"] is False and "already rejected" in again["reason"]
    assert "Nothing changed" in replies[-1][1]["text"]


def test_approving_runs_the_action_and_reports_failures(env):
    lanterns, outbox, slack, _, lantern, handler = env
    a = share_request(lanterns, lantern, app_id="app-missing")
    drain(outbox)
    out = handler.handle(*signed(click(a["id"])))
    assert out["status"] == "failed"                             # the app does not exist: re-checked at decision time
    assert "could not be done" in slack.updates[-1]["text"]


def test_only_the_owner_known_to_the_directory_can_decide(env):
    lanterns, outbox, _, replies, lantern, handler = env
    a = share_request(lanterns, lantern)
    drain(outbox)
    assert handler.handle(*signed(click(a["id"], slack_user="U_BOB")))["reason"] == "not the owner"
    assert handler.handle(*signed(click(a["id"], slack_user="U_STRANGER")))["reason"] == "unknown Slack user"
    assert lanterns.approvals("alice")[0]["status"] == "pending"
    assert all(r[1]["replace_original"] is False for r in replies)


def test_forged_stale_and_foreign_requests_are_refused(env):
    lanterns, outbox, _, _, lantern, handler = env
    a = share_request(lanterns, lantern)
    for args in (signed(click(a["id"]), secret="wrong"),
                 signed(click(a["id"]), ts=int(time.time()) - 301)):
        with pytest.raises(SlackRequestRejected):
            handler.handle(*args)
    body, ts, sig = signed(click(a["id"]))
    with pytest.raises(SlackRequestRejected):
        handler.handle(body + b"&x=1", ts, sig)                  # tampered body
    with pytest.raises(SlackRequestRejected, match="workspace"):
        handler.handle(*signed(click(a["id"], team="T_OTHER")))
    assert lanterns.approvals("alice")[0]["status"] == "pending"


def test_decisions_in_daybreak_and_expiry_also_update_slack(env):
    lanterns, outbox, slack, _, lantern, _ = env
    a = share_request(lanterns, lantern)
    b = share_request(lanterns, lantern)
    drain(outbox)
    lanterns.decide(a["id"], {"id": "alice"}, False)
    assert "*Rejected*" in slack.updates[-1]["text"]
    lanterns.expire_approvals(now=time.time() + 4 * 86400)
    assert "*Expired:*" in slack.updates[-1]["text"] and len(slack.updates) == 2
    assert b["id"] != a["id"]


def test_response_urls_must_point_at_slack():
    api = "https://slack.com/api"
    assert safe_response_url("https://hooks.slack.com/actions/x", api)
    for bad in ("http://hooks.slack.com/x", "https://evil.example/x", "https://slack.com.evil.example/x", None):
        assert safe_response_url(bad, api) is None
    assert safe_response_url("http://127.0.0.1:8999/resp", "http://127.0.0.1:8999/api")   # local Slack stand-in


def test_http_endpoint(registry_settings, monkeypatch):
    import dataclasses
    settings = dataclasses.replace(registry_settings, slack_bot_token="xoxb-test", slack_signing_secret=SECRET,
                                   slack_users=(("alice", "U_ALICE"),))
    p = Platform(settings, judge=FakeJudge(), checkpointer=None, data_tools=[], lantern_agent_run=FakeAgent(),
                 message_reviewer=FakeReviewer())
    p.outbox.slack = FakeSlack()
    monkeypatch.setattr("daybreak.slack_interactions.httpx.post", lambda url, **kw: None)
    try:
        c = TestClient(create_app(settings, p))
        c.__enter__()
        lantern = p.lanterns.create("alice", "S", "x")
        a = share_request(p.lanterns, lantern)
        body, ts, sig = signed(click(a["id"], action="daybreak_reject", team="T1"))
        bad = c.post("/api/slack/interactions", content=body, headers={"X-Slack-Request-Timestamp": ts,
                     "X-Slack-Signature": "v0=00", "Content-Type": "application/x-www-form-urlencoded"})
        assert bad.status_code == 401
        ok = c.post("/api/slack/interactions", content=body, headers={"X-Slack-Request-Timestamp": ts,
                    "X-Slack-Signature": sig, "Content-Type": "application/x-www-form-urlencoded"})
        assert ok.status_code == 200
        assert p.lanterns.approvals("alice", status=None)[0]["status"] == "rejected"
    finally:
        p.store.db.close()


def test_endpoint_is_off_without_a_signing_secret(registry_settings):
    p = Platform(registry_settings, judge=FakeJudge(), checkpointer=None, data_tools=[], lantern_agent_run=FakeAgent(),
                 message_reviewer=FakeReviewer())
    try:
        c = TestClient(create_app(registry_settings, p))
        c.__enter__()
        assert c.post("/api/slack/interactions", content=b"payload=%7B%7D").status_code == 404
    finally:
        p.store.db.close()
