import pytest
from fastapi.testclient import TestClient

from conftest import FakeJudge, write_app
from daybreak.server import Platform, create_app
from daybreak.staging import stage


@pytest.fixture
def platform(registry_settings):
    p = Platform(registry_settings, judge=FakeJudge(), checkpointer=None, data_tools=[])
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


def test_signed_out_requests_are_refused(registry_settings, platform):
    with TestClient(create_app(registry_settings, platform)) as c:
        assert c.get("/api/apps").status_code == 401
        assert c.post("/api/data/query", json={"dataset": "sales_orders"}).status_code == 401


def test_data_api_runs_as_the_viewer(client_for):
    bob, carol = client_for("bob"), client_for("carol")
    r = bob.post("/api/data/query", json={"dataset": "sales_orders", "groupBy": ["region"], "metrics": [{"op": "count"}]})
    assert r.status_code == 200 and [row[0] for row in r.json()["rows"]] == ["EMEA"]
    assert carol.post("/api/data/query", json={"dataset": "sales_orders"}).status_code == 403


async def test_publish_share_and_live_access(client_for, platform):
    alice, bob, carol = client_for("alice"), client_for("bob"), client_for("carol")
    app = alice.post("/api/apps", json={"name": "Regional sales"}).json()
    write_app(platform.store, app["id"])
    await stage(platform.store, platform.judge, app["id"], 1, "v1")

    assert alice.get(f"/apps/{app['id']}/slot/1/").status_code == 200
    assert bob.get(f"/apps/{app['id']}/slot/1/").status_code == 403       # staging is owner-only
    assert bob.post(f"/api/apps/{app['id']}/publish", json={"version": 1}).status_code == 403

    assert alice.post(f"/api/apps/{app['id']}/share", json={"principal": "sales"}).status_code == 409  # not live yet
    assert alice.post(f"/api/apps/{app['id']}/publish", json={"version": 1}).status_code == 200
    assert alice.post(f"/api/apps/{app['id']}/share", json={"principal": "sales"}).status_code == 200

    live = bob.get(f"/apps/{app['id']}/live/")
    assert live.status_code == 200 and "<iframe" in live.text              # isolation: see test_app_isolation.py
    assert carol.get(f"/apps/{app['id']}/live/").status_code == 404        # not shared with support
    assert [a["id"] for a in bob.get("/api/apps").json()] == [app["id"]]
    assert carol.get("/api/apps").json() == []
    for attempt in (f"/apps/{app['id']}/live/%2e%2e/%2e%2e/%2e%2e/platform.db",
                    f"/apps/{app['id']}/live/..%2f..%2f..%2fplatform.db"):
        r = bob.get(attempt)
        assert not r.content.startswith(b"SQLite format"), attempt


def test_unknown_share_principal(client_for, platform):
    alice = client_for("alice")
    app = alice.post("/api/apps", json={"name": "X"}).json()
    assert alice.post(f"/api/apps/{app['id']}/share", json={"principal": "nobody"}).status_code == 400


async def test_screenshots_are_owner_only(client_for, platform):
    alice, bob = client_for("alice"), client_for("bob")
    app = alice.post("/api/apps", json={"name": "Shots"}).json()
    write_app(platform.store, app["id"])
    await stage(platform.store, platform.judge, app["id"], 1, "v1", platform.browser)
    r = alice.get(f"/api/apps/{app['id']}/versions/1/screenshots/owner.png")
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert bob.get(f"/api/apps/{app['id']}/versions/1/screenshots/owner.png").status_code == 403
    assert alice.get(f"/api/apps/{app['id']}/versions/1/screenshots/restricted.png").status_code == 200
    leak = alice.get(f"/api/apps/{app['id']}/versions/1/screenshots/..%2f..%2f..%2f..%2fplatform.db")
    assert not leak.content.startswith(b"SQLite format")


def test_chat_refuses_while_another_server_holds_the_run(client_for, platform):
    alice = client_for("alice")
    app = alice.post("/api/apps", json={"name": "Busy"}).json()
    assert platform.store.acquire_run(app["id"], "some-other-server")
    r = alice.post(f"/api/apps/{app['id']}/chat", json={"message": "hi"})
    assert r.status_code == 409
    assert alice.get(f"/api/apps/{app['id']}").json()["building"] is True
    platform.store.release_run(app["id"], "some-other-server")
    assert alice.get(f"/api/apps/{app['id']}").json()["building"] is False
