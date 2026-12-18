import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from conftest import FakeJudge, write_app
from daybreak.appstore import Blocked, NotFound
from daybreak.enterprise_data import EnterpriseData
from daybreak.lanterns import (APPROVAL_TTL, MAX_EVENT_ATTEMPTS, LanternError, LanternRunner, LanternScheduler, LanternStore,
                               build_prompt, next_run, validate_schedule)
from daybreak.server import Platform, create_app
from daybreak.staging import stage

ALICE, BOB, CAROL = (EnterpriseData.user(u) for u in ("alice", "bob", "carol"))


class FakeAgent:
    """Stands in for the model: records prompts and runs a scripted list of tool actions."""

    def __init__(self):
        self.prompts: list[str] = []
        self.script = lambda tools: None
        self.delay = 0.0
        self.fail: Exception | None = None

    async def __call__(self, lantern, run_id, prompt, tools):
        self.prompts.append(prompt)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise self.fail
        result = self.script(tools)
        if asyncio.iscoroutine(result):
            result = await result
        elif isinstance(result, list):
            result = [await r if asyncio.iscoroutine(r) else r for r in result]
        return f"run {run_id} done", [{"type": "tool_result", "name": "script", "text": str(result)}]


class FakeReviewer:
    model_name = "fake-terra"

    def __init__(self, passed=True):
        self.passed, self.calls = passed, []

    async def review(self, context, message):
        self.calls.append((context, message))
        return {"pass": self.passed, "score": 0.9 if self.passed else 0.2, "summary": "fake review",
                "issues": [] if self.passed else [{"severity": "blocker", "message": "figure not in evidence"}]}


@pytest.fixture
def agent():
    return FakeAgent()


@pytest.fixture
def lanterns(store):
    return LanternStore(store)


@pytest.fixture
def reviewer():
    return FakeReviewer()


@pytest.fixture
def runner(lanterns, agent, reviewer):
    return LanternRunner(lanterns, agent, timeout=5, reviewer=reviewer)


# ---------------------------------------------------------------- schedules

def test_schedules():
    assert next_run({"every_minutes": 30}, 1000.0) == 1000.0 + 1800
    assert next_run({"manual": True}, 1000.0) is None
    # 2026-03-08 is the US DST change: a daily 08:00 New York run stays at 08:00 local time
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    before = datetime(2026, 3, 7, 9, 0, tzinfo=ny).timestamp()
    nxt = datetime.fromtimestamp(next_run({"daily_at": "08:00", "tz": "America/New_York"}, before), ny)
    assert (nxt.day, nxt.hour, nxt.minute) == (8, 8, 0)
    same_day = datetime(2026, 3, 7, 7, 0, tzinfo=ny).timestamp()
    assert datetime.fromtimestamp(next_run({"daily_at": "08:00", "tz": "America/New_York"}, same_day), ny).day == 7
    with pytest.raises(LanternError):
        validate_schedule({"every_minutes": 1})
    with pytest.raises(LanternError):
        validate_schedule({"daily_at": "25:00"})
    with pytest.raises(LanternError):
        validate_schedule({"daily_at": "08:00", "tz": "Mars/Olympus"})
    assert validate_schedule(None) == {"manual": True}


def test_create_validates(lanterns):
    with pytest.raises(LanternError):
        lanterns.create("alice", "", "do things")
    with pytest.raises(LanternError):
        lanterns.create("alice", "X", "do things", triggers=["telepathy"])
    with pytest.raises(LanternError):
        lanterns.create("mallory", "X", "do things")
    lantern = lanterns.create("alice", "Pulse", "Watch sales", {"every_minutes": 60}, ["messages", "app_events"])
    assert lantern["status"] == "active" and lantern["next_run_at"] > time.time() + 3500
    assert [x["id"] for x in lanterns.list("alice")] == [lantern["id"]]
    assert lanterns.list("bob") == []


# ---------------------------------------------------------------- running

async def test_runs_when_due_and_moves_the_schedule(lanterns, runner, agent):
    lantern = lanterns.create("alice", "Pulse", "Watch sales", {"every_minutes": 60})
    assert await runner.run_once(lantern["id"]) is None              # not due yet
    later = lantern["next_run_at"] + 1
    assert lanterns.due(later) == [lantern["id"]]
    run = await runner.run_once(lantern["id"], now=later)
    assert run["status"] == "ok" and run["trigger"] == "schedule" and run["summary"].endswith("done")
    assert lanterns.get(lantern["id"])["next_run_at"] == later + 3600
    assert lanterns.due(later) == []
    assert "Wake-up reason: schedule" in agent.prompts[0] and "first run" in agent.prompts[0]


async def test_messages_wake_it_and_are_delivered_once(lanterns, runner, agent):
    lantern = lanterns.create("alice", "Helper", "Answer questions")      # manual schedule
    assert lanterns.due() == []
    lanterns.add_event(lantern["id"], "message", {"text": "how are EMEA sales?"})
    assert lanterns.due() == [lantern["id"]]
    run = await runner.run_once(lantern["id"])
    assert run["trigger"] == "message"
    assert "Message from your owner: how are EMEA sales?" in agent.prompts[0]
    assert lanterns.pending_events(lantern["id"]) == [] and lanterns.due() == []
    lanterns.add_event(lantern["id"], "manual", {})
    await runner.run_once(lantern["id"])
    assert "how are EMEA sales" not in agent.prompts[1]
    assert "run 1 done" in agent.prompts[1] or "done" in agent.prompts[1]     # recent runs carried forward


async def test_one_run_at_a_time_across_servers(lanterns, runner, store):
    lantern = lanterns.create("alice", "Helper", "x")
    lanterns.add_event(lantern["id"], "manual", {})
    assert store.acquire_run(f"lantern:{lantern['id']}", "another-server")
    assert await runner.run_once(lantern["id"]) is None
    assert lanterns.pending_events(lantern["id"])                          # left for whoever holds the lease
    store.release_run(f"lantern:{lantern['id']}", "another-server")
    assert (await runner.run_once(lantern["id"]))["status"] == "ok"


async def test_paused_lanterns_do_not_run_and_resume_without_backlog(lanterns, runner):
    lantern = lanterns.create("alice", "Pulse", "x", {"every_minutes": 10})
    lanterns.update(lantern["id"], "alice", status="paused")
    later = time.time() + 7200
    assert lanterns.due(later) == []
    assert await runner.run_once(lantern["id"], now=later) is None
    resumed = lanterns.update(lantern["id"], "alice", status="active")
    assert resumed["next_run_at"] > time.time() + 500                     # next slot from now, not 12 missed runs


async def test_daily_budget(lanterns, runner, agent):
    lantern = lanterns.create("alice", "Chatty", "x", max_runs_per_day=1)
    lanterns.add_event(lantern["id"], "manual", {})
    assert (await runner.run_once(lantern["id"]))["status"] == "ok"
    lanterns.add_event(lantern["id"], "message", {"text": "again"})
    assert await runner.run_once(lantern["id"]) is None
    assert "budget" in lanterns.get(lantern["id"])["notice"]
    assert len(lanterns.pending_events(lantern["id"])) == 1               # kept for later, not dropped
    assert len(agent.prompts) == 1


async def test_failures_and_timeouts_are_recorded_and_release_the_lease(lanterns, agent, store):
    lantern = lanterns.create("alice", "Fragile", "x")
    agent.fail = RuntimeError("model unavailable")
    lanterns.add_event(lantern["id"], "manual", {})
    run = await LanternRunner(lanterns, agent, timeout=5).run_once(lantern["id"])
    assert run["status"] == "error" and "model unavailable" in run["error"]
    agent.fail, agent.delay = None, 2
    lanterns.add_event(lantern["id"], "manual", {})
    run = await LanternRunner(lanterns, agent, timeout=0.2).run_once(lantern["id"])
    assert run["status"] == "error" and "timed out" in run["error"]
    assert not store.run_active(f"lantern:{lantern['id']}")


async def test_scheduler_runs_due_lanterns(lanterns, runner, agent):
    a = lanterns.create("alice", "A", "x")
    b = lanterns.create("bob", "B", "x")
    lanterns.create("carol", "C", "x")                                   # nothing to do
    lanterns.add_event(a["id"], "manual", {})
    lanterns.add_event(b["id"], "message", {"text": "hi"})
    sched = LanternScheduler(runner, tick=0.05)
    await sched.tick_once()
    await asyncio.gather(*sched._tasks)
    assert len(agent.prompts) == 2 and lanterns.due() == []


# ---------------------------------------------------------------- what a Lantern may do

async def test_notify_owner_goes_straight_to_the_owner(lanterns, runner, agent):
    lantern = lanterns.create("alice", "Pulse", "x")
    agent.script = lambda t: t.notify_owner("EMEA dipped", "Down 12% week on week")
    lanterns.add_event(lantern["id"], "manual", {})
    await runner.run_once(lantern["id"])
    assert [m["title"] for m in lanterns.inbox(ALICE)] == ["EMEA dipped"]
    assert lanterns.inbox(BOB) == []


async def test_messages_to_others_wait_for_approval(lanterns, runner, agent):
    lantern = lanterns.create("alice", "Pulse", "x")
    agent.script = lambda t: [t.send_message("sales", "Weekly pulse", "Numbers attached", "team update"),
                              t.send_message("mallory", "x", "y", "z")]
    lanterns.add_event(lantern["id"], "manual", {})
    run = await runner.run_once(lantern["id"])
    assert "waiting_for_owner_approval" in run["log"][0]["text"] and "unknown recipient" in run["log"][0]["text"]
    assert lanterns.inbox(BOB) == []                                     # nothing sent yet
    [pending] = lanterns.approvals("alice")
    assert pending["kind"] == "send_message" and pending["params"]["recipient"] == "sales"
    with pytest.raises(NotFound):
        lanterns.decide(pending["id"], BOB, True)                        # only the owner decides
    done = lanterns.decide(pending["id"], ALICE, True)
    assert done["status"] == "done"
    assert [m["title"] for m in lanterns.inbox(BOB)] == ["Weekly pulse"]  # bob is in sales
    assert lanterns.inbox(CAROL) == []
    with pytest.raises(Blocked):
        lanterns.decide(pending["id"], ALICE, True)                      # no double execution
    # the Lantern hears about the decision on its next run (without being woken by it)
    assert lanterns.due() == []
    lanterns.add_event(lantern["id"], "manual", {})
    await runner.run_once(lantern["id"])
    assert "approval_decided" in agent.prompts[-1] and '"decision": "done"' in agent.prompts[-1]


async def test_rejected_and_expired_requests_do_nothing(lanterns):
    lantern = lanterns.create("alice", "Pulse", "x")
    a = lanterns.request_approval(lantern["id"], None, "send_message", {"recipient": "bob", "title": "t", "body": "b"}, "r")
    assert lanterns.decide(a["id"], ALICE, False)["status"] == "rejected"
    old = lanterns.request_approval(lantern["id"], None, "send_message", {"recipient": "bob", "title": "t", "body": "b"},
                                    "r", now=time.time() - APPROVAL_TTL - 10)
    assert lanterns.expire_approvals() == 1
    with pytest.raises(Blocked, match="expired"):
        lanterns.decide(old["id"], ALICE, True)
    assert lanterns.inbox(BOB) == []
    assert lanterns.approvals("alice") == []


async def test_publish_and_share_through_approval(lanterns, runner, agent, store):
    app = store.create_app("alice", "Sales board")
    write_app(store, app["id"])
    await stage(store, FakeJudge(), app["id"], 1, "v1")
    other = store.create_app("bob", "Bob's app")
    lantern = lanterns.create("alice", "Steward", "x")
    agent.script = lambda t: [t.list_my_apps(), t.request_share(app["id"], "sales", "team"),
                              t.request_publish(app["id"], 1, "passed review"),
                              t.request_publish(other["id"], 1, "not mine")]
    lanterns.add_event(lantern["id"], "manual", {})
    run = await runner.run_once(lantern["id"])
    text = run["log"][0]["text"]
    assert "'name': 'Sales board'" in text and "Bob's app" not in text.split("waiting")[0]
    assert "must be published before it is shared" in text and "only propose publishing your owner's apps" in text
    [publish] = lanterns.approvals("alice")
    assert store.get_app(app["id"])["published_version"] is None
    assert lanterns.decide(publish["id"], ALICE, True)["status"] == "done"
    assert store.get_app(app["id"])["published_version"] == 1
    share = lanterns.request_approval(lantern["id"], None, "share_app",
                                      {"app_id": app["id"], "app_name": "Sales board", "principal": "sales"}, "team")
    assert lanterns.decide(share["id"], ALICE, True)["status"] == "done"
    assert store.get_app(app["id"])["shares"] == ["sales"]


async def test_failed_gate_still_blocks_an_approved_publish(lanterns, store):
    app = store.create_app("alice", "Rough")
    write_app(store, app["id"])
    await stage(store, FakeJudge(passed=False), app["id"], 1, "v1")
    lantern = lanterns.create("alice", "Steward", "x")
    a = lanterns.request_approval(lantern["id"], None, "publish_version", {"app_id": app["id"], "version": 1}, "r")
    decided = lanterns.decide(a["id"], ALICE, True)
    assert decided["status"] == "failed" and store.get_app(app["id"])["published_version"] is None


async def test_per_run_limits(lanterns, runner, agent):
    lantern = lanterns.create("alice", "Spammy", "x")
    agent.script = lambda t: [t.notify_owner(f"m{i}", "b") for i in range(7)]
    lanterns.add_event(lantern["id"], "manual", {})
    await runner.run_once(lantern["id"])
    assert len(lanterns.inbox(ALICE)) == 5


def test_prompt_lists_events_and_history():
    lantern = {"schedule": {"daily_at": "08:00", "tz": "UTC"}}
    p = build_prompt(lantern, "app_published", [{"kind": "app_published", "payload": {"app_id": "a1", "version": 3}}],
                     [{"started_at": 0, "trigger": "schedule", "status": "ok", "summary": "All quiet.", "error": None}],
                     86400)
    assert "app_published" in p and '"version": 3' in p and "All quiet." in p and "daily at 08:00" in p


# ---------------------------------------------------------------- HTTP API

@pytest.fixture
def platform(registry_settings, agent):
    p = Platform(registry_settings, judge=FakeJudge(), checkpointer=None, data_tools=[], lantern_agent_run=agent,
                 message_reviewer=FakeReviewer())
    yield p
    p.store.db.close()


@pytest.fixture
def client_for(registry_settings, platform):
    def make(user):
        c = TestClient(create_app(registry_settings, platform))
        c.__enter__()
        assert c.post("/api/login", json={"user": user}).status_code == 200
        return c
    return make


async def test_api_lifecycle(client_for, platform, agent):
    alice, bob = client_for("alice"), client_for("bob")
    r = alice.post("/api/lanterns", json={"name": "Pulse", "instructions": "Watch EMEA",
                                         "schedule": {"daily_at": "08:00", "tz": "Europe/London"},
                                         "triggers": ["messages", "app_events"]})
    assert r.status_code == 200, r.text
    lantern = r.json()
    assert lantern["schedule_text"] == "daily at 08:00 (Europe/London)"
    assert alice.post("/api/lanterns", json={"name": "x", "instructions": "y", "schedule": {"every_minutes": 1}}).status_code == 400
    assert bob.get(f"/api/lanterns/{lantern['id']}").status_code == 404         # private to the owner
    assert bob.post(f"/api/lanterns/{lantern['id']}/run").status_code == 404

    agent.script = lambda t: [t.notify_owner("Hello", "first report"), t.send_message("bob", "FYI", "numbers", "share")]
    assert alice.post(f"/api/lanterns/{lantern['id']}/message", json={"text": "status?"}).status_code == 200
    assert alice.get(f"/api/lanterns/{lantern['id']}").json()["pending_events"] == 1
    await platform.lantern_runner.run_once(lantern["id"])

    runs = alice.get(f"/api/lanterns/{lantern['id']}/runs").json()
    assert runs[0]["trigger"] == "message" and runs[0]["status"] == "ok"
    inbox = alice.get("/api/inbox").json()
    assert [m["title"] for m in inbox["messages"]] == ["Hello"] and len(inbox["approvals"]) == 1
    assert inbox["unread"] == 2
    assert alice.post(f"/api/inbox/{inbox['messages'][0]['id']}/read").status_code == 200
    assert alice.get("/api/inbox").json()["unread"] == 1
    assert bob.post(f"/api/inbox/{inbox['messages'][0]['id']}/read").status_code == 404

    approval = inbox["approvals"][0]
    assert bob.post(f"/api/approvals/{approval['id']}/decide", json={"approve": True}).status_code == 404
    assert alice.post(f"/api/approvals/{approval['id']}/decide", json={"approve": True}).json()["status"] == "done"
    assert [m["title"] for m in bob.get("/api/inbox").json()["messages"]] == ["FYI"]

    paused = alice.post(f"/api/lanterns/{lantern['id']}/update", json={"status": "paused"}).json()
    assert paused["status"] == "paused"
    assert alice.post(f"/api/lanterns/{lantern['id']}/run").status_code == 409
    assert alice.post(f"/api/lanterns/{lantern['id']}/update", json={"status": "retired"}).json() == {"retired": True}
    assert alice.get("/api/lanterns").json() == []


async def test_publishing_wakes_app_watchers(client_for, platform):
    alice = client_for("alice")
    watcher = alice.post("/api/lanterns", json={"name": "Watcher", "instructions": "x",
                                               "triggers": ["app_events"]}).json()
    quiet = alice.post("/api/lanterns", json={"name": "Quiet", "instructions": "x"}).json()
    app = alice.post("/api/apps", json={"name": "Board"}).json()
    write_app(platform.store, app["id"])
    await stage(platform.store, platform.judge, app["id"], 1, "v1")
    assert alice.post(f"/api/apps/{app['id']}/publish", json={"version": 1}).status_code == 200
    events = platform.lanterns.pending_events(watcher["id"])
    assert [e["kind"] for e in events] == ["app_published"] and events[0]["payload"]["version"] == 1
    assert platform.lanterns.pending_events(quiet["id"]) == []
    assert platform.lanterns.due() == [watcher["id"]]


# ---------------------------------------------------------------- message review

async def test_blocked_messages_never_reach_the_approvals_inbox(lanterns, agent, store):
    reviewer = FakeReviewer(passed=False)
    runner = LanternRunner(lanterns, agent, timeout=5, reviewer=reviewer)
    lantern = lanterns.create("alice", "Pulse", "x")
    agent.script = lambda t: t.send_message("bob", "EMEA week", "EMEA closed $1.2M", "update",
                                            [{"tool": "query_dataset", "output": "EMEA 900000"}])
    lanterns.add_event(lantern["id"], "manual", {})
    run = await runner.run_once(lantern["id"])
    assert "blocked_by_review" in run["log"][0]["text"] and "figure not in evidence" in run["log"][0]["text"]
    assert lanterns.approvals("alice") == []                                  # nothing to approve
    [blocked] = lanterns.approvals_for(lantern["id"])
    assert blocked["status"] == "blocked" and blocked["params"]["review"]["reviewer"] == "fake-terra"
    with pytest.raises(Blocked):
        lanterns.decide(blocked["id"], ALICE, True)                          # never actionable
    context, message = reviewer.calls[0]
    assert "EMEA 900000" in context and "visible_regions=\"EMEA\"" in context and "EMEA closed $1.2M" in message


async def test_hidden_regions_are_blocked_without_calling_the_model(lanterns, runner, agent, reviewer):
    lantern = lanterns.create("alice", "Pulse", "x")
    agent.script = lambda t: [t.send_message("bob", "Regions", "APAC is up 12%", "update", []),
                              t.send_message("sales", "Regions", "AMER is flat", "update", [])]
    lanterns.add_event(lantern["id"], "manual", {})
    run = await runner.run_once(lantern["id"])
    assert run["log"][0]["text"].count("blocked_by_review") == 2
    assert "APAC, which bob may not see" in run["log"][0]["text"]
    assert "some members of sales" in run["log"][0]["text"]                  # bob is in sales and sees EMEA only
    assert reviewer.calls == []


async def test_passed_review_is_shown_with_the_request(lanterns, runner, agent, reviewer):
    lantern = lanterns.create("alice", "Pulse", "x")
    agent.script = lambda t: t.send_message("bob", "EMEA week", "EMEA closed 12 orders", "update",
                                            [{"tool": "query_dataset", "output": "12"}])
    lanterns.add_event(lantern["id"], "manual", {})
    await runner.run_once(lantern["id"])
    [pending] = lanterns.approvals("alice")
    assert pending["params"]["review"]["pass"] is True and pending["params"]["review"]["summary"] == "fake review"


async def test_attempts_per_run_are_capped(lanterns, agent):
    reviewer = FakeReviewer(passed=False)
    runner = LanternRunner(lanterns, agent, timeout=5, reviewer=reviewer)
    lantern = lanterns.create("alice", "Retry-happy", "x")
    agent.script = lambda t: [t.send_message("bob", "t", f"try {i}", "r", []) for i in range(5)]
    lanterns.add_event(lantern["id"], "manual", {})
    run = await runner.run_once(lantern["id"])
    assert len(reviewer.calls) == 3 and "message attempts per run" in run["log"][0]["text"]


async def test_approval_rechecks_access_at_send_time(lanterns, monkeypatch):
    from daybreak import enterprise_data
    lantern = lanterns.create("alice", "Pulse", "x")
    a = lanterns.request_approval(lantern["id"], None, "send_message",
                                  {"recipient": "sales", "title": "Week", "body": "EMEA closed 12 orders",
                                   "review": {"pass": True}}, "r")
    # since the review, someone who cannot see EMEA joined sales
    monkeypatch.setitem(enterprise_data.USERS, "dave", {"name": "Dave", "title": "AMER rep", "groups": ["sales"],
                                                         "regions": ["AMER"]})
    decided = lanterns.decide(a["id"], ALICE, True)
    assert decided["status"] == "failed" and "EMEA" in decided["result"]["error"]
    assert lanterns.inbox(BOB) == []


async def test_unreviewed_requests_cannot_be_sent(lanterns):
    lantern = lanterns.create("alice", "Old", "x")
    a = lanterns.request_approval(lantern["id"], None, "send_message", {"recipient": "bob", "title": "t", "body": "b"}, "r")
    decided = lanterns.decide(a["id"], ALICE, True)
    assert decided["status"] == "failed" and "no passing review" in decided["result"]["error"]
    assert lanterns.inbox(BOB) == []


async def test_no_reviewer_means_nothing_goes_out(lanterns, agent):
    runner = LanternRunner(lanterns, agent, timeout=5, reviewer=None)
    lantern = lanterns.create("alice", "Pulse", "x")
    agent.script = lambda t: t.send_message("bob", "t", "b", "r", [])
    lanterns.add_event(lantern["id"], "manual", {})
    run = await runner.run_once(lantern["id"])
    assert "review is unavailable" in run["log"][0]["text"] and lanterns.approvals_for(lantern["id"]) == []


# ---------------------------------------------------------------- failed runs must not lose events

async def test_events_return_after_a_failed_run_and_are_handled_on_retry(lanterns, runner, agent):
    lantern = lanterns.create("alice", "Helper", "Answer")
    lanterns.add_event(lantern["id"], "message", {"text": "are we on track?"})
    agent.fail = RuntimeError("model unavailable")
    now = time.time()
    assert (await runner.run_once(lantern["id"], now=now))["status"] == "error"
    assert [e["payload"]["text"] for e in lanterns.pending_events(lantern["id"])] == ["are we on track?"]
    assert lanterns.due(now + 1) == []                                   # waits before trying again
    agent.fail = None
    assert lanterns.due(now + 3600) == [lantern["id"]]
    assert (await runner.run_once(lantern["id"], now=now + 3600))["status"] == "ok"
    assert "are we on track?" in agent.prompts[-1]
    assert lanterns.pending_events(lantern["id"]) == []


async def test_events_return_after_a_timeout(lanterns, agent):
    runner = LanternRunner(lanterns, agent, timeout=0.05)
    lantern = lanterns.create("alice", "Slow", "x")
    lanterns.add_event(lantern["id"], "message", {"text": "hi"})
    agent.delay = 5
    assert "timed out" in (await runner.run_once(lantern["id"]))["error"]
    assert len(lanterns.pending_events(lantern["id"])) == 1


async def test_an_event_that_keeps_failing_is_dropped_with_a_notice(lanterns, runner, agent):
    lantern = lanterns.create("alice", "Helper", "Answer")
    lanterns.add_event(lantern["id"], "message", {"text": "poison"})
    agent.fail = RuntimeError("boom")
    now = time.time()
    for i in range(MAX_EVENT_ATTEMPTS):
        assert (await runner.run_once(lantern["id"], now=now + i * 3600))["status"] == "error"
    assert lanterns.pending_events(lantern["id"]) == [] and lanterns.due(now + 90_000) == []
    notice = lanterns.get(lantern["id"])["notice"]
    assert "1 event" in notice and "boom" in notice


async def test_a_run_cut_short_by_shutdown_keeps_its_events(lanterns, runner, agent):
    lantern = lanterns.create("alice", "Helper", "Answer")
    lanterns.add_event(lantern["id"], "message", {"text": "hi"})
    agent.delay = 5
    task = asyncio.create_task(runner.run_once(lantern["id"]))
    while not agent.prompts:
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(lanterns.pending_events(lantern["id"])) == 1
    assert lanterns.runs(lantern["id"])[0]["status"] == "error"


async def test_events_claimed_by_a_crashed_server_are_recovered(lanterns, runner, store):
    lantern = lanterns.create("alice", "Helper", "Answer")
    lanterns.add_event(lantern["id"], "message", {"text": "hi"})
    run_id = lanterns.start_run(lantern["id"], "message")                # a server that died mid-run
    lanterns.claim_events(lantern["id"], run_id)
    assert store.acquire_run(f"lantern:{lantern['id']}", "alive")
    lanterns.recover_interrupted()
    assert lanterns.pending_events(lantern["id"]) == []                  # lease still held: the run is alive
    store.release_run(f"lantern:{lantern['id']}", "alive")
    lanterns.recover_interrupted()
    assert len(lanterns.pending_events(lantern["id"])) == 1
    assert lanterns.runs(lantern["id"])[0]["status"] == "error"


async def test_an_oversized_run_log_does_not_break_the_history(lanterns):
    lantern = lanterns.create("alice", "Chatty", "x")
    run_id = lanterns.start_run(lantern["id"], "manual")
    lanterns.finish_run(run_id, "ok", "done", None, [{"type": "tool_result", "text": "x" * 1500}] * 200)
    log = lanterns.runs(lantern["id"])[0]["log"]
    assert 100 < len(log) < 200 and "left out" in log[-1]["text"]
