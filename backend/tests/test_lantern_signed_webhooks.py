import dataclasses
import json
import time

import pytest
from fastapi.testclient import TestClient

from conftest import FakeJudge
from daybreak.lanterns import (INVALID, SIGNATURE_TOLERANCE, LanternError, LanternStore, WebhookRejected, sign)
from daybreak.server import Platform, create_app
from test_lanterns import FakeAgent, FakeReviewer

KEY = "test-server-key"


@pytest.fixture
def lanterns(store):
    return LanternStore(store, secret_key=KEY)


def deliver(lanterns, lid, secret, body=b'{"event": "deal_closed"}', ts=None, sig=None, now=None, **kw):
    ts = str(int(ts if ts is not None else (now or time.time())))
    return lanterns.receive_webhook(lid, None, body, "application/json", signature=sig or f"v1={sign(secret, ts, body)}",
                                    timestamp=ts, now=now, **kw)


def refused(fn) -> str:
    with pytest.raises(WebhookRejected) as e:
        fn()
    assert e.value.status == 401
    return str(e.value)


def test_a_signed_delivery_is_accepted_once(lanterns):
    lantern = lanterns.create("alice", "Signed", "x")
    secret = lanterns.issue_signing_secret(lantern["id"], "alice")
    assert secret.startswith("whsec_")
    info = lanterns.webhook_info(lantern["id"])
    assert info["mode"] == "signed" and "webhook" in lanterns.get(lantern["id"])["triggers"]
    now = time.time()
    first = deliver(lanterns, lantern["id"], secret, now=now)
    assert first["accepted"] and not first["duplicate"]
    replay = deliver(lanterns, lantern["id"], secret, ts=now, now=now + 5)         # same timestamp + body + signature
    assert replay["duplicate"] is True
    assert len(lanterns.pending_events(lantern["id"])) == 1


def test_secret_is_encrypted_at_rest(lanterns, store):
    lantern = lanterns.create("alice", "Signed", "x")
    secret = lanterns.issue_signing_secret(lantern["id"], "alice")
    rows = store.db.execute("SELECT * FROM lantern_webhook_signing")
    assert secret not in json.dumps(rows)
    # under a different server key, the stored secret is unusable: deliveries fail closed
    other = LanternStore(store, secret_key="another-key")
    assert refused(lambda: deliver(other, lantern["id"], secret)) == INVALID


def test_bad_signatures_are_refused_with_one_answer(lanterns):
    lantern = lanterns.create("alice", "Signed", "x")
    secret = lanterns.issue_signing_secret(lantern["id"], "alice")
    lid, now, body = lantern["id"], time.time(), b'{"a": 1}'
    ts = str(int(now))
    good = sign(secret, ts, body)
    answers = {
        refused(lambda: deliver(lanterns, lid, "whsec_wrong", body, now=now)),                       # wrong secret
        refused(lambda: deliver(lanterns, lid, secret, b'{"a": 2}', ts=ts, sig=f"v1={good}", now=now)),  # tampered
        refused(lambda: deliver(lanterns, lid, secret, body, ts=now - SIGNATURE_TOLERANCE - 1, now=now)),  # stale
        refused(lambda: deliver(lanterns, lid, secret, body, ts=now + SIGNATURE_TOLERANCE + 1, now=now)),  # future
        refused(lambda: lanterns.receive_webhook(lid, None, body, signature=f"v1={good}", timestamp=None)),
        refused(lambda: lanterns.receive_webhook(lid, None, body, signature=good, timestamp=ts, now=now)),  # no v1=
        refused(lambda: deliver(lanterns, "ln-does-not-exist", secret, body, now=now)),
    }
    assert answers == {INVALID}
    assert lanterns.pending_events(lid) == []


def test_signed_mode_closes_the_bearer_path_and_back(lanterns):
    lantern = lanterns.create("alice", "Signed", "x")
    token = lanterns.issue_webhook_token(lantern["id"], "alice")
    secret = lanterns.issue_signing_secret(lantern["id"], "alice")
    refused(lambda: lanterns.receive_webhook(lantern["id"], token, b"{}"))
    refused(lambda: lanterns.receive_webhook(lantern["id"], "", b"{}"))            # empty token never matches
    new_token = lanterns.issue_webhook_token(lantern["id"], "alice")               # back to bearer mode
    assert lanterns.webhook_info(lantern["id"])["mode"] == "bearer"
    refused(lambda: deliver(lanterns, lantern["id"], secret))
    assert lanterns.receive_webhook(lantern["id"], new_token, b"{}")["accepted"]


def test_rotation_keeps_the_old_secret_for_the_grace_period(lanterns):
    lantern = lanterns.create("alice", "Signed", "x")
    old = lanterns.issue_signing_secret(lantern["id"], "alice")
    now = time.time()
    new = lanterns.issue_signing_secret(lantern["id"], "alice", grace_hours=24, now=now)
    assert lanterns.webhook_info(lantern["id"])["previous_secret_valid_until"] == pytest.approx(now + 86400)
    assert deliver(lanterns, lantern["id"], old, b'{"n": 1}', now=now + 60)["accepted"]
    assert deliver(lanterns, lantern["id"], new, b'{"n": 2}', now=now + 60)["accepted"]
    # a sender mid-rotation can send both signatures
    ts = str(int(now + 120))
    both = f"v1={sign('whsec_unknown', ts, b'{}')}, v1={sign(new, ts, b'{}')}"
    assert lanterns.receive_webhook(lantern["id"], None, b"{}", signature=both, timestamp=ts, now=now + 120)["accepted"]
    later = now + 86400 + 60
    refused(lambda: deliver(lanterns, lantern["id"], old, b'{"n": 3}', now=later))
    assert deliver(lanterns, lantern["id"], new, b'{"n": 4}', now=later)["accepted"]
    # rotating with no grace drops the old secret at once
    newer = lanterns.issue_signing_secret(lantern["id"], "alice", grace_hours=0, now=later)
    refused(lambda: deliver(lanterns, lantern["id"], new, b'{"n": 5}', now=later + 1))
    assert deliver(lanterns, lantern["id"], newer, b'{"n": 6}', now=later + 1)["accepted"]


def test_without_a_server_key_signed_mode_is_unavailable(store):
    plain = LanternStore(store, secret_key=None)
    lantern = plain.create("alice", "Signed", "x")
    assert plain.webhook_info(lantern["id"])["signing_available"] is False
    with pytest.raises(LanternError, match="DAYBREAK_SECRET_KEY"):
        plain.issue_signing_secret(lantern["id"], "alice")


async def test_http_signed_delivery_end_to_end(registry_settings):
    settings = dataclasses.replace(registry_settings, secret_key=KEY)
    agent = FakeAgent()
    p = Platform(settings, judge=FakeJudge(), checkpointer=None, data_tools=[], lantern_agent_run=agent,
                 message_reviewer=FakeReviewer())
    try:
        alice, outsider = TestClient(create_app(settings, p)), TestClient(create_app(settings, p))
        alice.__enter__()
        outsider.__enter__()
        alice.post("/api/login", json={"user": "alice"})
        lantern = alice.post("/api/lanterns", json={"name": "CI", "instructions": "x"}).json()
        assert lantern["webhook"]["signing_available"] is True
        issued = alice.post(f"/api/lanterns/{lantern['id']}/webhook/secret").json()
        secret, path = issued["secret"], issued["path"]
        assert issued["lantern"]["webhook"]["mode"] == "signed"
        assert secret not in json.dumps(alice.get(f"/api/lanterns/{lantern['id']}").json())

        body = json.dumps({"build": 7, "status": "failed"}).encode()
        ts = str(int(time.time()))
        headers = {"Content-Type": "application/json", "X-Daybreak-Timestamp": ts,
                   "X-Daybreak-Signature": f"v1={sign(secret, ts, body)}", "X-Daybreak-Source": "ci"}
        r = outsider.post(path, content=body, headers=headers)
        assert r.status_code == 202 and r.json()["duplicate"] is False
        assert outsider.post(path, content=body, headers=headers).json()["duplicate"] is True    # replay
        assert outsider.post(path, content=body + b" ", headers=headers).status_code == 401      # tampered
        assert outsider.post(path, content=body, headers={"Authorization": f"Bearer {secret}"}).status_code == 401
        run = await p.lantern_runner.run_once(lantern["id"])
        assert run["trigger"] == "webhook" and '"build": 7' in agent.prompts[0]
    finally:
        p.store.db.close()
