import time

import pytest
from fastapi.testclient import TestClient

from conftest import FakeJudge
from daybreak.lanterns import LanternError, LanternRunner, LanternScheduler, LanternStore, build_prompt
from daybreak.lantern_watches import MAX_WATCHES, LanternWatches, diff_rows
from daybreak.server import Platform, create_app
from test_lanterns import FakeAgent, FakeReviewer

BIG = {"dataset": "sales_orders", "filters": {"status": "closed", "amount": {"gt": 24900}},
       "order_by": [{"column": "order_id"}], "limit": 100}
BY_REGION = {"dataset": "sales_orders", "filters": {"status": "closed"}, "group_by": ["region"],
             "metrics": [{"op": "count"}]}


def add_order(data, order_id, region="EMEA", amount=99000.0, status="closed"):
    with data._lock:
        data._db.execute("INSERT INTO sales_orders VALUES (?,?,?,?,?,?,?)",
                         (order_id, "2026-12-12", region, "Atlas", "Acme", amount, status))
        data._db.commit()


def set_status(data, order_id, status):
    with data._lock:
        data._db.execute("UPDATE sales_orders SET status = ? WHERE order_id = ?", (status, order_id))
        data._db.commit()


@pytest.fixture
def lanterns(store):
    return LanternStore(store)


@pytest.fixture
def watches(lanterns, data):
    return LanternWatches(lanterns, data)


@pytest.fixture
def agent():
    return FakeAgent()


@pytest.fixture
def runner(lanterns, agent, watches):
    return LanternRunner(lanterns, agent, timeout=5, reviewer=FakeReviewer(), watches=watches)


def later(minutes=16):
    return time.time() + minutes * 60


def test_diff_rows():
    cols = ["region", "count"]
    d = diff_rows(cols, [["AMER", 1], ["EMEA", 2]], [["EMEA", 3], ["APAC", 1]], ["region"])
    assert d["counts"] == {"added": 1, "removed": 1, "changed": 1, "rows_before": 2, "rows_after": 2}
    assert d["added"] == [["APAC", 1]] and d["removed"] == [["AMER", 1]]
    assert d["changed"] == [{"key": ["EMEA"], "before": ["EMEA", 2], "after": ["EMEA", 3]}]
    # no unique key: multiset difference
    d = diff_rows(["x"], [[1], [1]], [[1], [1], [1]], None)
    assert d["counts"]["added"] == 1 and d["changed"] == []


def test_add_validates_and_runs_as_the_owner(watches, lanterns):
    lantern = lanterns.create("bob", "Bob's watch", "x")
    with pytest.raises(LanternError, match="does not run"):
        watches.add(lantern["id"], "Tickets", {"dataset": "support_tickets"})       # bob is not in support
    with pytest.raises(LanternError, match="unknown query keys"):
        watches.add(lantern["id"], "Bad", {"dataset": "sales_orders", "sql": "DROP TABLE"})
    with pytest.raises(LanternError, match="at most every"):
        watches.add(lantern["id"], "Fast", BIG, every_minutes=1)
    w = watches.add(lantern["id"], "Big EMEA deals", BIG)
    assert w["baseline_rows"] >= 1 and w["status"] == "active"
    for i in range(MAX_WATCHES - 1):
        watches.add(lantern["id"], f"w{i}", BIG)
    with pytest.raises(LanternError, match="at most"):
        watches.add(lantern["id"], "one too many", BIG)


async def test_change_wakes_the_lantern_with_a_diff(watches, lanterns, runner, agent, data):
    lantern = lanterns.create("bob", "Deals", "Tell me about big deals")
    w = watches.add(lantern["id"], "Big deals", BIG)
    assert watches.check(w["id"], later()) == "unchanged" and lanterns.due() == []
    add_order(data, "SO-NEW-1", "EMEA")
    add_order(data, "SO-NEW-2", "APAC")                                            # bob can't see APAC
    assert watches.check(w["id"], later(32)) == "changed"
    assert lanterns.due() == [lantern["id"]]
    run = await runner.run_once(lantern["id"])
    assert run["trigger"] == "data_changed"
    prompt = agent.prompts[0]
    assert 'watch #' in prompt and "1 added, 0 removed, 0 changed" in prompt and "SO-NEW-1" in prompt
    assert "SO-NEW-2" not in prompt                                                # runs as the owner
    # after the run, that result is the new baseline
    assert watches.check(w["id"], later(48)) == "unchanged"


def test_changes_coalesce_into_one_event_and_can_revert(watches, lanterns, data):
    lantern = lanterns.create("alice", "Deals", "x")
    w = watches.add(lantern["id"], "Big deals", BIG)
    add_order(data, "SO-A")
    assert watches.check(w["id"], later(16)) == "changed"
    add_order(data, "SO-B")
    assert watches.check(w["id"], later(32)) == "changed"
    [event] = lanterns.pending_events(lantern["id"])
    assert event["payload"]["counts"]["added"] == 2                                 # one up-to-date event
    set_status(data, "SO-A", "cancelled")
    set_status(data, "SO-B", "cancelled")
    assert watches.check(w["id"], later(48)) == "reverted"
    assert lanterns.pending_events(lantern["id"]) == []


def test_rows_added_mode_ignores_other_changes(watches, lanterns, data):
    lantern = lanterns.create("alice", "New deals", "x")
    w = watches.add(lantern["id"], "Big deals", BIG, wake_on="rows_added")
    some = watches.list(lantern["id"])[0]
    first = data.query("alice", **{k: v for k, v in BIG.items() if k != "filters"}, filters=BIG["filters"])["rows"][0][0]
    set_status(data, first, "cancelled")                                            # a row disappears
    assert watches.check(w["id"], later(16)) == "ignored" and lanterns.pending_events(lantern["id"]) == []
    set_status(data, first, "closed")                                               # it is back: counts as added
    assert watches.check(w["id"], later(32)) == "changed"
    assert some["wake_on"] == "rows_added"


def test_each_check_is_claimed_once_and_paused_lanterns_are_skipped(watches, lanterns, data):
    lantern = lanterns.create("alice", "Deals", "x")
    w = watches.add(lantern["id"], "Big deals", BIG)
    t = later()
    assert watches.due(t) == [w["id"]]
    assert watches.check(w["id"], t) == "unchanged"
    assert watches.check(w["id"], t) == "skipped"                                   # a second server finds it claimed
    lanterns.update(lantern["id"], "alice", status="paused")
    assert watches.due(later(60)) == []


def test_warns_when_the_result_fills_the_limit(watches, lanterns):
    lantern = lanterns.create("alice", "Deals", "x")
    w = watches.add(lantern["id"], "All closed", {"dataset": "sales_orders", "filters": {"status": "closed"}, "limit": 50})
    assert "fills the row limit (50)" in w["warning"]
    assert "warning" not in watches.add(lantern["id"], "Grouped", BY_REGION)


def test_lost_access_marks_the_watch_broken(watches, lanterns, monkeypatch):
    from daybreak import enterprise_data
    lantern = lanterns.create("carol", "Tickets", "x")
    w = watches.add(lantern["id"], "Urgent", {"dataset": "support_tickets", "filters": {"priority": "urgent"}})
    monkeypatch.setitem(enterprise_data.USERS["carol"], "groups", ["everyone"])     # carol left support
    assert watches.check(w["id"], later()) == "error"
    [broken] = watches.list(lantern["id"])
    assert broken["status"] == "error" and broken["last_error"]


def test_removing_a_watch_drops_its_pending_event(watches, lanterns, data):
    lantern = lanterns.create("alice", "Deals", "x")
    w = watches.add(lantern["id"], "Big deals", BIG)
    add_order(data, "SO-X")
    watches.check(w["id"], later())
    watches.remove(lantern["id"], w["id"], "alice")
    assert watches.list(lantern["id"]) == [] and lanterns.pending_events(lantern["id"]) == []
    with pytest.raises(LanternError):
        watches.remove(lantern["id"], w["id"], "alice")


async def test_the_lantern_can_set_up_its_own_watches(lanterns, runner, agent, watches):
    lantern = lanterns.create("alice", "Self-starter", "Watch regional counts")
    agent.script = lambda t: [t.add_watch("By region", BY_REGION, 30), t.list_watches(),
                              t.add_watch("Too fast", BY_REGION, 1)]
    lanterns.add_event(lantern["id"], "manual", {})
    run = await runner.run_once(lantern["id"])
    assert "baseline_rows" in run["log"][0]["text"] and "at most every 5 minutes" in run["log"][0]["text"]
    [w] = watches.list(lantern["id"])
    assert w["created_by"] == "lantern" and w["every_minutes"] == 30


async def test_scheduler_checks_watches_then_runs_the_lantern(lanterns, runner, agent, watches, data):
    lantern = lanterns.create("alice", "Deals", "x")
    w = watches.add(lantern["id"], "Big deals", BIG, every_minutes=5)
    lanterns.db.execute("UPDATE lantern_watches SET next_check_at = 0 WHERE id = ?", (w["id"],))
    add_order(data, "SO-SCHED")
    sched = LanternScheduler(runner, tick=0.05)
    await sched.tick_once()
    import asyncio
    await asyncio.gather(*sched._tasks)
    assert len(agent.prompts) == 1 and "SO-SCHED" in agent.prompts[0]


# ---------------------------------------------------------------- HTTP

async def test_http_watches(registry_settings):
    agent = FakeAgent()
    p = Platform(registry_settings, judge=FakeJudge(), checkpointer=None, data_tools=[], lantern_agent_run=agent,
                 message_reviewer=FakeReviewer())
    try:
        alice, bob = TestClient(create_app(registry_settings, p)), TestClient(create_app(registry_settings, p))
        for c, u in ((alice, "alice"), (bob, "bob")):
            c.__enter__()
            c.post("/api/login", json={"user": u})
        lantern = alice.post("/api/lanterns", json={"name": "Deals", "instructions": "x"}).json()
        r = alice.post(f"/api/lanterns/{lantern['id']}/watches", json={"name": "Big", "query": BIG, "every_minutes": 10})
        assert r.status_code == 200 and r.json()["baseline_rows"] >= 1
        assert alice.post(f"/api/lanterns/{lantern['id']}/watches",
                          json={"name": "x", "query": {"dataset": "nope"}}).status_code == 400
        assert bob.get(f"/api/lanterns/{lantern['id']}/watches").status_code == 404
        assert alice.get(f"/api/lanterns/{lantern['id']}").json()["watches"] == 1
        wid = r.json()["id"]
        assert alice.post(f"/api/lanterns/{lantern['id']}/watches/{wid}/delete").json() == []
    finally:
        p.store.db.close()


async def test_a_failed_run_keeps_the_change_and_its_baseline(watches, lanterns, runner, agent, data):
    lantern = lanterns.create("alice", "Deals", "x")
    w = watches.add(lantern["id"], "Big deals", BIG)
    add_order(data, "SO-A")
    assert watches.check(w["id"], now=later()) == "changed"
    agent.fail = RuntimeError("down")
    assert (await runner.run_once(lantern["id"]))["status"] == "error"
    add_order(data, "SO-B")                                              # more happens before the retry
    assert watches.check(w["id"], now=later(40)) == "changed"
    pending = lanterns.pending_events(lantern["id"])
    assert len(pending) == 1 and pending[0]["payload"]["counts"]["added"] == 2
    agent.fail = None
    assert (await runner.run_once(lantern["id"], now=later(60)))["status"] == "ok"
    assert "SO-A" in agent.prompts[-1] and "SO-B" in agent.prompts[-1]
    assert watches.check(w["id"], now=later(80)) == "unchanged"          # success moves the baseline


async def test_a_watch_is_not_checked_while_its_change_is_being_handled(watches, lanterns, runner, agent, data):
    lantern = lanterns.create("alice", "Deals", "x")
    w = watches.add(lantern["id"], "Big deals", BIG)
    add_order(data, "SO-A")
    watches.check(w["id"], now=later())
    during = []

    def script(_tools):
        add_order(data, "SO-B")
        during.append(watches.check(w["id"], now=later(40)))
    agent.script = script
    await runner.run_once(lantern["id"])
    assert during == ["skipped"] and lanterns.pending_events(lantern["id"]) == []
    assert watches.check(w["id"], now=later(40)) == "changed"            # the later change is still reported
    assert lanterns.pending_events(lantern["id"])[0]["payload"]["counts"]["added"] == 1
