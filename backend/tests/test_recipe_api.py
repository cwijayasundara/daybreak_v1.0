import pytest
from fastapi.testclient import TestClient

from conftest import FakeJudge, write_app
from daybreak.server import Platform, create_app
from daybreak.staging import stage

PEOPLE = {"template": "blank", "servers": {"people-directory": ["list_people"]}, "skills": [], "prompt": "plain"}
BLANK = {"template": "blank", "servers": {}, "skills": [], "prompt": "plain"}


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


def frozen_version(platform, app_id, slot=1):
    """A passed, reviewed version carrying the draft's recipe, in a slot (stage() freezes recipes from Task 7 on)."""
    store = platform.store
    write_app(store, app_id)
    with store.checkout(app_id) as d:
        n = store.snapshot(app_id, "v", d, recipe=store.draft_recipe(app_id))
    store.record_checks(app_id, n, {"passed": True, "issues": []})
    store.record_verdict(app_id, n, {"pass": True, "score": 1.0, "summary": "ok", "issues": []})
    store.set_slot(app_id, slot, n)
    return n


def live_app(alice, platform, recipe, share_with="sales"):
    app = alice.post("/api/apps", json={"name": "Live", "recipe": recipe}).json()
    n = frozen_version(platform, app["id"])
    assert alice.post(f"/api/apps/{app['id']}/publish", json={"version": n}).status_code == 200
    if share_with:
        assert alice.post(f"/api/apps/{app['id']}/share", json={"principal": share_with}).status_code == 200
    return app


def test_catalogue_endpoint(client_for, registry_settings, platform):
    with TestClient(create_app(registry_settings, platform)) as anon:
        assert anon.get("/api/catalogue").status_code == 401
    r = client_for("alice").get("/api/catalogue")
    assert r.status_code == 200
    body = r.json()
    assert len(body["templates"]) == 4
    slack = next(s for s in body["servers"] if s["id"] == "slack-read")
    assert slack["available"] is False and "not connected" in slack["reason"]


def test_create_with_template_saves_recipe(client_for, platform):
    alice = client_for("alice")
    app = alice.post("/api/apps", json={"name": "Dash", "template": "dashboard"}).json()
    assert app["template"] == "dashboard" and app["stale"] is False
    r = alice.get(f"/api/apps/{app['id']}/recipe")
    assert r.status_code == 200
    body = r.json()
    assert "charts" in body["recipe"]["skills"] and "data-access" in body["recipe"]["skills"]
    assert body["stale"] == [] and body["suggestions"] == []
    cat = platform.catalogue.public(platform.settings)
    tokens = {f"{kind}:{e['id']}": e["tokens"] for kind in ("servers", "skills", "prompts") for e in cat[kind]}
    rec = body["recipe"]
    expected = (sum(tokens[f"servers:{s}"] for s in rec["servers"]) + sum(tokens[f"skills:{k}"] for k in rec["skills"])
                + tokens[f"prompts:{rec['prompt']}"])
    assert body["tokens"] == expected > 0
    assert client_for("bob").get(f"/api/apps/{app['id']}/recipe").status_code == 403


def test_create_without_template_stays_legacy(client_for, platform):
    alice = client_for("alice")
    app = alice.post("/api/apps", json={"name": "Old style"}).json()
    assert app["template"] == "legacy" and app["stale"] is False
    assert platform.store.draft_recipe(app["id"]) is None
    body = alice.get(f"/api/apps/{app['id']}/recipe").json()
    assert body["recipe"]["template"] == "legacy" and "enterprise-data" in body["recipe"]["servers"]


def test_create_rejects_unavailable_part(client_for, platform):
    alice = client_for("alice")
    bad = {"template": "blank", "servers": {"slack-read": ["list_my_channels"]}, "skills": [], "prompt": "plain"}
    r = alice.post("/api/apps", json={"name": "Chat", "recipe": bad})
    assert r.status_code == 400 and "not connected" in r.json()["detail"]
    assert alice.post("/api/apps", json={"name": "X", "template": "nope"}).status_code == 400
    assert platform.store.list_apps() == []


def test_put_recipe_keeps_existing_stale_part(client_for, platform, monkeypatch):
    alice = client_for("alice")
    app = alice.post("/api/apps", json={"name": "Dash", "template": "dashboard"}).json()
    monkeypatch.delitem(platform.catalogue.skills, "charts")  # removed from the catalogue after the app was made
    body = alice.get(f"/api/apps/{app['id']}/recipe").json()
    assert body["stale"] == ["skill:charts"]
    assert alice.get(f"/api/apps/{app['id']}").json()["stale"] is True

    rec = {**body["recipe"], "prompt": "analyst"}
    r = alice.put(f"/api/apps/{app['id']}/recipe", json=rec)
    assert r.status_code == 200
    saved = platform.store.draft_recipe(app["id"])
    assert "charts" in saved["skills"] and saved["prompt"] == "analyst"

    r = alice.put(f"/api/apps/{app['id']}/recipe", json={**rec, "skills": rec["skills"] + ["ghost"]})
    assert r.status_code == 400 and "ghost" in r.json()["detail"]
    assert client_for("bob").put(f"/api/apps/{app['id']}/recipe", json=rec).status_code == 403


def test_put_recipe_refused_while_the_builder_runs(client_for, platform):
    alice = client_for("alice")
    app = alice.post("/api/apps", json={"name": "Busy", "recipe": BLANK}).json()
    assert platform.store.acquire_run(app["id"], "builder")
    r = alice.put(f"/api/apps/{app['id']}/recipe", json=PEOPLE)
    assert r.status_code == 409 and r.json()["detail"] == "the builder is working on this app"
    assert platform.store.draft_recipe(app["id"])["servers"] == {}
    platform.store.release_run(app["id"], "builder")
    assert alice.put(f"/api/apps/{app['id']}/recipe", json=PEOPLE).status_code == 200


def test_accept_suggestion_merges_into_draft(client_for, platform):
    alice = client_for("alice")
    app = alice.post("/api/apps", json={"name": "Blank", "template": "blank"}).json()
    store = platform.store
    people = store.add_suggestion(app["id"], "server", "people-directory", [], "who is on the team")
    skill = store.add_suggestion(app["id"], "skill", "charts", [], "draw it")
    prompt = store.add_suggestion(app["id"], "prompt", "analyst", [], "voice")
    slack = store.add_suggestion(app["id"], "server", "slack-read", ["list_my_channels"], "chat")
    assert len(alice.get(f"/api/apps/{app['id']}/recipe").json()["suggestions"]) == 4

    url = f"/api/apps/{app['id']}/suggestions"
    assert alice.post(f"{url}/{people['id']}", json={"accept": True}).status_code == 200
    assert alice.post(f"{url}/{prompt['id']}", json={"accept": True}).status_code == 200
    assert alice.post(f"{url}/{skill['id']}", json={"accept": False}).status_code == 200
    r = alice.post(f"{url}/{slack['id']}", json={"accept": True})
    assert r.status_code == 400 and "not connected" in r.json()["detail"]

    draft = store.draft_recipe(app["id"])
    assert draft["servers"] == {"people-directory": ["list_people", "get_person"]}
    assert draft["prompt"] == "analyst" and "charts" not in draft["skills"]
    assert [s["id"] for s in store.suggestions(app["id"])] == [slack["id"]]  # the failed accept stays pending
    assert {s["id"] for s in store.suggestions(app["id"], "accepted")} == {people["id"], prompt["id"]}
    assert [s["id"] for s in store.suggestions(app["id"], "dismissed")] == [skill["id"]]
    assert alice.post(f"{url}/{skill['id']}", json={"accept": True}).status_code == 404  # already resolved
    assert client_for("bob").post(f"{url}/{slack['id']}", json={"accept": False}).status_code == 403


def test_accept_server_suggestion_merges_tools(client_for, platform):
    alice = client_for("alice")
    app = alice.post("/api/apps", json={"name": "People", "recipe": PEOPLE}).json()
    s = platform.store.add_suggestion(app["id"], "server", "people-directory", ["get_person"], "look one up")
    assert alice.post(f"/api/apps/{app['id']}/suggestions/{s['id']}", json={"accept": True}).status_code == 200
    assert platform.store.draft_recipe(app["id"])["servers"] == {"people-directory": ["list_people", "get_person"]}


def test_accept_suggestion_on_legacy_app_starts_from_legacy_recipe(client_for, platform):
    alice = client_for("alice")
    app = alice.post("/api/apps", json={"name": "Old"}).json()
    s = platform.store.add_suggestion(app["id"], "skill", "charts", [], "draw it")
    assert alice.post(f"/api/apps/{app['id']}/suggestions/{s['id']}", json={"accept": True}).status_code == 200
    draft = platform.store.draft_recipe(app["id"])
    assert "charts" in draft["skills"] and "enterprise-data" in draft["servers"]


async def test_call_route_runs_as_viewer_and_respects_recipe(client_for, platform):
    alice, bob = client_for("alice"), client_for("bob")
    app = live_app(alice, platform, PEOPLE)
    call = f"/api/apps/{app['id']}/call"
    r = bob.post(call, json={"where": "live", "n": 999, "server": "people-directory", "tool": "list_people", "args": {}})
    assert r.status_code == 200 and r.json() and all("email" not in p for p in r.json())
    r = bob.post(call, json={"where": "live", "n": 1, "server": "people-directory", "tool": "get_person",
                             "args": {"id": "alice"}})
    assert r.status_code == 403 and "not in this app's recipe" in r.json()["detail"]
    audit = [e for e in platform.store.audit_log(app["id"]) if e["action"] == "app_call"]
    assert [(e["actor"], e["detail"]) for e in reversed(audit)] == [
        ("bob", {"server": "people-directory", "tool": "list_people", "status": 200}),
        ("bob", {"server": "people-directory", "tool": "get_person", "status": 403})]


async def test_call_route_tools_act_as_the_viewer(client_for, platform):
    rec = {"template": "blank", "servers": {"enterprise-data": ["whoami"]}, "skills": [], "prompt": "plain"}
    alice, bob = client_for("alice"), client_for("bob")
    app = live_app(alice, platform, rec)
    body = {"where": "live", "n": 0, "server": "enterprise-data", "tool": "whoami", "args": {}}
    assert bob.post(f"/api/apps/{app['id']}/call", json=body).json()["id"] == "bob"
    assert alice.post(f"/api/apps/{app['id']}/call", json=body).json()["id"] == "alice"


async def test_call_route_access_and_bad_args(client_for, platform):
    alice, bob, carol = client_for("alice"), client_for("bob"), client_for("carol")
    app = live_app(alice, platform, PEOPLE)
    call = f"/api/apps/{app['id']}/call"
    ok = {"server": "people-directory", "tool": "list_people", "args": {}}
    r = carol.post(call, json={"where": "live", "n": 1, **ok})
    assert r.status_code == 404 and r.json()["detail"] == "no such app"
    for where in ("slot", "v"):
        r = bob.post(call, json={"where": where, "n": 1, **ok})
        assert r.status_code == 404 and r.json()["detail"] == "no such app"
        assert alice.post(call, json={"where": where, "n": 1, **ok}).status_code == 200
    assert alice.post(call, json={"where": "slot", "n": 7, **ok}).status_code == 404
    assert alice.post(call, json={"where": "v", "n": 99, **ok}).status_code == 404
    assert bob.post("/api/apps/missing-app/call", json={"where": "live", "n": 1, **ok}).status_code == 404
    r = bob.post(call, json={"where": "live", "n": 1, **ok, "args": {"group": 5, "x": 1}})
    assert r.status_code == 400

    private = alice.post("/api/apps", json={"name": "Unpublished", "recipe": PEOPLE}).json()
    frozen_version(platform, private["id"])
    r = alice.post(f"/api/apps/{private['id']}/call", json={"where": "live", "n": 1, **ok})
    assert r.status_code == 404  # nothing live yet, even for the owner


async def test_data_route_gated_by_recipe(client_for, platform):
    alice, bob = client_for("alice"), client_for("bob")
    app = live_app(alice, platform, BLANK)
    q = {"dataset": "sales_orders", "groupBy": ["region"], "metrics": [{"op": "count"}]}
    hdr = {"X-Daybreak-App": f"{app['id']}:live:0"}
    r = bob.post("/api/data/query", json=q, headers=hdr)
    assert r.status_code == 403 and "not in this app's recipe" in r.json()["detail"]
    assert bob.get("/api/data/datasets", headers=hdr).status_code == 403
    assert bob.get("/api/data/describe/sales_orders", headers=hdr).status_code == 403
    assert alice.post("/api/data/query", json=q, headers={"X-Daybreak-App": f"{app['id']}:slot:1"}).status_code == 403
    assert bob.post("/api/data/query", json=q).status_code == 200
    # a header that does not resolve for this viewer behaves as today
    assert bob.post("/api/data/query", json=q, headers={"X-Daybreak-App": f"{app['id']}:slot:1"}).status_code == 200
    assert bob.post("/api/data/query", json=q, headers={"X-Daybreak-App": "garbage"}).status_code == 200

    rec = {"template": "blank", "servers": {"enterprise-data": ["list_datasets"]}, "skills": [], "prompt": "plain"}
    partial = live_app(alice, platform, rec)
    hdr = {"X-Daybreak-App": f"{partial['id']}:live:0"}
    assert bob.get("/api/data/datasets", headers=hdr).status_code == 200
    assert bob.post("/api/data/query", json=q, headers=hdr).status_code == 403


async def test_legacy_app_data_calls_are_not_gated(client_for, platform):
    alice, bob = client_for("alice"), client_for("bob")
    app = alice.post("/api/apps", json={"name": "Regional sales"}).json()
    write_app(platform.store, app["id"])
    await stage(platform.store, platform.judge, app["id"], 1, "v1")
    assert platform.store.version_recipe(app["id"], 1) is None
    assert alice.post(f"/api/apps/{app['id']}/publish", json={"version": 1}).status_code == 200
    assert alice.post(f"/api/apps/{app['id']}/share", json={"principal": "sales"}).status_code == 200
    hdr = {"X-Daybreak-App": f"{app['id']}:live:0"}
    q = {"dataset": "sales_orders", "groupBy": ["region"], "metrics": [{"op": "count"}]}
    r = bob.post("/api/data/query", json=q, headers=hdr)
    assert r.status_code == 200 and [row[0] for row in r.json()["rows"]] == ["EMEA"]
    assert bob.get("/api/data/datasets", headers=hdr).status_code == 200
    assert bob.get("/api/data/describe/sales_orders", headers=hdr).status_code == 200
    # the legacy recipe applies to runtime calls
    body = {"where": "live", "n": 0, "server": "enterprise-data", "tool": "whoami", "args": {}}
    assert bob.post(f"/api/apps/{app['id']}/call", json=body).json()["id"] == "bob"


def test_publish_stale_version_warns(client_for, platform, monkeypatch):
    alice = client_for("alice")
    app = alice.post("/api/apps", json={"name": "People", "recipe": PEOPLE}).json()
    n = frozen_version(platform, app["id"])
    r = alice.post(f"/api/apps/{app['id']}/publish", json={"version": n})
    assert r.status_code == 200 and "warning" not in r.json()
    monkeypatch.delitem(platform.catalogue.servers, "people-directory")
    r = alice.post(f"/api/apps/{app['id']}/publish", json={"version": n})
    assert r.status_code == 200 and r.json()["warning"] == "stale parts: server:people-directory"
    r = alice.post(f"/api/apps/{app['id']}/rollback", json={"version": n})
    assert r.status_code == 200 and r.json()["warning"] == "stale parts: server:people-directory"


def test_chat_blocked_when_stale(client_for, platform, monkeypatch):
    alice = client_for("alice")
    app = alice.post("/api/apps", json={"name": "Dash", "template": "dashboard"}).json()
    monkeypatch.delitem(platform.catalogue.skills, "charts")
    r = alice.post(f"/api/apps/{app['id']}/chat", json={"message": "hi"})
    assert r.status_code == 409 and r.json()["detail"] == "replace stale parts first: skill:charts"
    assert platform.store.run_active(app["id"]) is False


def test_viewers_do_not_see_the_draft_recipe(client_for, platform):
    alice, bob = client_for("alice"), client_for("bob")
    app = live_app(alice, platform, PEOPLE)
    assert "recipe" in alice.get(f"/api/apps/{app['id']}").json()
    assert "recipe" not in bob.get(f"/api/apps/{app['id']}").json()
