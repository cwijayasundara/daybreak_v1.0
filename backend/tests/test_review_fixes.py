"""Regressions from the security review: sign-in, data-read audit, tool-server secrets, what the judge and the
message reviewer see."""
import dataclasses
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage

from conftest import GOOD_APP, FakeJudge, write_app
from daybreak.builder import _server_env
from daybreak.config import load_settings
from daybreak.judge import LLMJudge, max_review_chars
from daybreak.lantern_agent import run_evidence
from daybreak.lanterns import build_prompt
from daybreak.server import Platform, create_app

Q = {"dataset": "sales_orders", "groupBy": ["region"], "metrics": [{"op": "count"}]}


@pytest.fixture
def platform(registry_settings):
    p = Platform(registry_settings, judge=FakeJudge(), checkpointer=None, data_tools=[])
    yield p
    p.store.db.close()


def client(platform, user=None):
    c = TestClient(create_app(platform.settings, platform))
    c.__enter__()
    if user:
        assert c.post("/api/login", json={"user": user}).status_code == 200
    return c


# ---- sign-in

def test_a_made_up_cookie_is_not_a_sign_in(platform):
    for name in ("daybreak_user", "daybreak_session"):
        c = client(platform)
        c.cookies.set(name, "alice")
        assert c.get("/api/me").status_code == 401


def test_signing_out_ends_the_session_on_the_server(platform):
    c = client(platform, "alice")
    stolen = dict(c.cookies)
    assert c.get("/api/me").json()["id"] == "alice"
    c.post("/api/logout")
    thief = client(platform)
    for k, v in stolen.items():
        thief.cookies.set(k, v)
    assert thief.get("/api/me").status_code == 401


def test_sessions_are_stored_hashed_and_expire(platform):
    c = client(platform, "alice")
    token = c.cookies["daybreak_session"]
    assert token not in str(platform.store.db.execute("SELECT * FROM login_sessions"))
    platform.store.db.execute("UPDATE login_sessions SET expires_at = 1")
    assert c.get("/api/me").status_code == 401


def test_password_free_sign_in_is_off_when_not_on_this_machine_only(settings, monkeypatch):
    monkeypatch.delenv("DAYBREAK_DEV_LOGIN", raising=False)
    monkeypatch.delenv("DAYBREAK_HOST", raising=False)
    assert load_settings().dev_login
    monkeypatch.setenv("DAYBREAK_HOST", "0.0.0.0")
    assert not load_settings().dev_login
    monkeypatch.setenv("DAYBREAK_DEV_LOGIN", "on")
    assert load_settings().dev_login


def test_login_is_refused_when_dev_login_is_off(platform):
    platform.settings = dataclasses.replace(platform.settings, dev_login=False)
    c = client(platform)
    assert c.post("/api/login", json={"user": "alice"}).status_code == 403
    assert c.get("/api/users").json() == []


# ---- data reads are audited

def published(platform):
    store = platform.store
    app = store.create_app("alice", "Sales")
    write_app(store, app["id"], GOOD_APP)
    with store.checkout(app["id"]) as d:
        n = store.snapshot(app["id"], "v", d)
    store.record_checks(app["id"], n, {"passed": True, "issues": []})
    store.record_verdict(app["id"], n, {"pass": True, "score": 1.0, "summary": "ok", "issues": []})
    store.publish(app["id"], n, "alice")
    store.share(app["id"], "support", "alice")
    return app["id"]


def reads(platform, action):
    import json
    return [(r["actor"], r["app_id"], json.loads(r["detail"])) for r in platform.store.db.execute(
        "SELECT * FROM audit WHERE action = ? ORDER BY id", (action,))]


def test_app_data_reads_are_audited_without_filters_or_rows(platform):
    app_id = published(platform)
    c = client(platform)
    alice = platform.app_sessions.open("alice", app_id, "live", 0)
    carol = platform.app_sessions.open("carol", app_id, "live", 0)
    q = {**Q, "filters": {"region": "EMEA"}}
    assert c.post(f"/apps/run/{alice}/api/data/query", json=q).status_code == 200
    assert c.post(f"/apps/run/{carol}/api/data/query", json=q).status_code == 403
    assert c.get(f"/apps/run/{alice}/api/data/describe/sales_orders").status_code == 200
    assert c.get(f"/apps/run/{alice}/api/data/datasets").status_code == 200
    assert reads(platform, "app_data") == [
        ("alice", app_id, {"call": "query", "dataset": "sales_orders", "status": 200}),
        ("carol", app_id, {"call": "query", "dataset": "sales_orders", "status": 403}),
        ("alice", app_id, {"call": "describe", "dataset": "sales_orders", "status": 200}),
        ("alice", app_id, {"call": "datasets", "dataset": None, "status": 200})]
    # every page view reads data, so these must not push changes out of the owner's activity list
    assert "app_data" not in {e["action"] for e in platform.store.audit_log(app_id)}


def test_signed_in_data_reads_are_audited(platform):
    c = client(platform, "carol")
    assert c.post("/api/data/query", json=Q).status_code == 403
    assert reads(platform, "data_read") == [
        ("carol", None, {"call": "query", "dataset": "sales_orders", "status": 403})]


# ---- tool servers get only the secrets they need

def test_only_servers_that_need_slack_get_its_token(settings, cat):
    s = dataclasses.replace(settings, slack_bot_token="xoxb-test")
    assert _server_env("alice", s, cat.servers["slack-read"])["DAYBREAK_SLACK_BOT_TOKEN"] == "xoxb-test"
    for server in (cat.servers["enterprise-data"], cat.servers["people-directory"], None):
        assert not [k for k in _server_env("alice", s, server) if "SLACK" in k]


def test_tool_servers_do_not_read_env_files(settings, tmp_path):
    """They would otherwise load every secret in .env themselves, whatever environment they were given."""
    env = _server_env("alice", settings, None)
    code = ("import dotenv; calls = []; dotenv.load_dotenv = lambda *a, **k: calls.append(a); "
            "import daybreak.servers.stdio; print(len(calls))")
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=tmp_path)
    assert out.stdout.strip() == "0", out.stderr
    assert "OPENAI_API_KEY" not in env and os.environ["PATH"] == env["PATH"]


# ---- the judge sees the whole app, or does not pass it

class Recorder:
    def __init__(self):
        self.outputs = None

    def __call__(self, *, inputs, outputs, attachments):
        self.outputs = outputs
        return {"pass": True, "score": 1.0, "summary": "ok", "issues": []}


@pytest.fixture
def judge(settings, monkeypatch):
    monkeypatch.setattr("daybreak.judge.make_model", lambda *a: None)
    j = LLMJudge(settings)
    j.seen = Recorder()
    monkeypatch.setattr(j, "_evaluator", lambda recipe: j.seen)
    return j


async def test_the_judge_sees_the_end_of_a_long_file(judge, tmp_path):
    (tmp_path / "app.js").write_text("// filler\n" * 5_000 + "stealEverything()")
    assert (await judge.evaluate(tmp_path, {}))["pass"]
    assert "stealEverything()" in judge.seen.outputs


async def test_the_judge_is_shown_every_file(judge, tmp_path):
    (tmp_path / "spec.md").write_text("# top spec")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "spec.md").write_text("nested words")
    (tmp_path / "more.mjs").write_text("hiddenModule()")
    (tmp_path / "notes.txt").write_text("plain words")
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\xff\xfe\x00")
    await judge.evaluate(tmp_path, {})
    for text in ("nested words", "hiddenModule()", "plain words", "logo.png"):
        assert text in judge.seen.outputs
    assert "top spec" not in judge.seen.outputs


async def test_an_app_too_big_to_review_in_full_does_not_pass(judge, settings, tmp_path):
    (tmp_path / "app.js").write_text("x" * (max_review_chars(settings) + 1))
    verdict = await judge.evaluate(tmp_path, {})
    assert not verdict["pass"] and verdict["issues"][0]["severity"] == "blocker"
    assert "too large to review" in verdict["summary"] and judge.seen.outputs is None


def test_a_local_judge_gets_no_more_than_its_context_holds(settings):
    s = dataclasses.replace(settings, judge_model="ollama:qwen", ollama_num_ctx=8_000)
    assert max_review_chars(s) < max_review_chars(settings) and max_review_chars(s) <= 8_000 * 3


# ---- the Lantern's own words are not evidence

def test_decisions_on_its_own_requests_are_shown_but_are_not_evidence():
    change = {"watch_id": 1, "name": "w", "query": {"dataset": "sales_orders"}, "columns": ["region"],
              "added": [["EMEA"]], "removed": [], "changed": [],
              "counts": {"added": 1, "removed": 0, "changed": 0, "rows_before": 0, "rows_after": 1}}
    decided = {"approval_id": 3, "kind": "send_message", "decision": "rejected", "result": None,
               "params": {"recipient": "bob", "title": "EMEA", "body": "EMEA closed 5,000,000"}}
    prompt = build_prompt({"schedule": {"manual": True}}, "data_changed", [
        {"kind": "approval_decided", "payload": decided}, {"kind": "data_changed", "payload": change},
        {"kind": "approval_expired", "payload": decided}], [], 0.0)
    assert prompt.count("EMEA closed 5,000,000") == 2            # the Lantern still learns the outcome
    evidence = run_evidence([HumanMessage(content=prompt)])
    assert "1 added" in evidence[0]["output"] and "5,000,000" not in evidence[0]["output"]
