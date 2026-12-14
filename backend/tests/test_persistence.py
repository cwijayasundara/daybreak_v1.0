import dataclasses
import os
import sqlite3
import uuid
from typing import TypedDict

import psycopg
import pytest
from deepagents.backends import StoreBackend
import httpx
from langgraph.graph import END, START, StateGraph

from daybreak.persistence import memory_namespace, open_persistence

PG_URL = os.environ.get("DAYBREAK_TEST_DATABASE_URL")


def _pg_up() -> bool:
    if not PG_URL:
        return False
    try:
        psycopg.connect(PG_URL, connect_timeout=2).close()
        return True
    except Exception:
        return False


needs_pg = pytest.mark.skipif(not _pg_up(), reason="DAYBREAK_TEST_DATABASE_URL not set or Postgres not reachable")


class Counter(TypedDict):
    n: int


def counter_graph(checkpointer):
    g = StateGraph(Counter)
    g.add_node("inc", lambda s: {"n": s.get("n", 0) + 1})
    g.add_edge(START, "inc")
    g.add_edge("inc", END)
    return g.compile(checkpointer=checkpointer)


async def run_twice_across_restarts(settings) -> list[int]:
    cfg = {"configurable": {"thread_id": f"t-{uuid.uuid4().hex}"}}
    seen = []
    for _ in range(2):  # a fresh pool each time, like a server restart
        async with open_persistence(settings) as (saver, _store):
            graph = counter_graph(saver)
            state = await graph.aget_state(cfg)
            out = await graph.ainvoke({"n": state.values.get("n", 0)}, cfg)
            seen.append(out["n"])
    return seen


async def test_sqlite_fallback_persists(settings):
    assert settings.database_url is None
    assert await run_twice_across_restarts(settings) == [1, 2]


@needs_pg
async def test_postgres_checkpointer_survives_restart(settings):
    pg = dataclasses.replace(settings, database_url=PG_URL)
    assert await run_twice_across_restarts(pg) == [1, 2]


@needs_pg
async def test_postgres_memory_is_per_owner(settings):
    pg = dataclasses.replace(settings, database_url=PG_URL)
    alice, bob = f"alice-{uuid.uuid4().hex[:6]}", f"bob-{uuid.uuid4().hex[:6]}"
    async with open_persistence(pg) as (_saver, store):
        a = StoreBackend(namespace=lambda _rt: memory_namespace(alice), store=store)
        b = StoreBackend(namespace=lambda _rt: memory_namespace(bob), store=store)
        await a.awrite("/AGENTS.md", "- Show amounts in thousands with a k suffix\n")
        assert "thousands" in str(await a.aread("/AGENTS.md"))
        assert await store.asearch(memory_namespace(bob)) == []
        assert "thousands" not in str(await b.als("/"))
    async with open_persistence(pg) as (_saver, store):  # survives a restart
        items = await store.asearch(memory_namespace(alice))
        assert len(items) == 1 and "thousands" in str(items[0].value["content"])


@needs_pg
async def test_memory_endpoints(settings, monkeypatch):
    from daybreak.server import Platform, create_app
    from conftest import FakeJudge

    pg = dataclasses.replace(settings, database_url=PG_URL)
    async with open_persistence(pg) as (saver, store):
        for owner in ("alice", "bob"):
            for it in await store.asearch(memory_namespace(owner), limit=1000):
                await store.adelete(memory_namespace(owner), it.key)
        await StoreBackend(namespace=lambda _rt: memory_namespace("alice"), store=store).awrite(
            "/AGENTS.md", "- Prefers dark charts\n")
        platform = Platform(pg, judge=FakeJudge(), checkpointer=saver, data_tools=[], store=store)
        api = create_app(pg, platform)
        api.state.platform = platform
        # In-loop client: the store's connection pool belongs to this event loop.
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://t") as c:
            await c.post("/api/login", json={"user": "alice"})
            mem = (await c.get("/api/me/memory")).json()
            assert mem[0]["path"] == "/memories/AGENTS.md" and "dark charts" in mem[0]["content"]
            await c.post("/api/login", json={"user": "bob"})
            assert (await c.get("/api/me/memory")).json() == []
            await c.post("/api/login", json={"user": "alice"})
            assert (await c.post("/api/me/memory/clear")).json() == {"cleared": 1}
            assert (await c.get("/api/me/memory")).json() == []


@needs_pg
async def test_migration_copies_sqlite_threads(settings, monkeypatch):
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from daybreak import migrate

    thread = f"app:migrate-{uuid.uuid4().hex[:6]}"
    cfg = {"configurable": {"thread_id": thread}}
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(settings.data_dir / "threads.db")) as saver:
        graph = counter_graph(saver)
        await graph.ainvoke({"n": 0}, cfg)
        await graph.ainvoke({"n": 1}, cfg)
    monkeypatch.setenv("DAYBREAK_DATABASE_URL", PG_URL)
    schema = f"t_{uuid.uuid4().hex[:12]}"
    monkeypatch.setenv("DAYBREAK_REGISTRY_SCHEMA", schema)
    request_cleanup = lambda: psycopg.connect(PG_URL, autocommit=True).execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
    await migrate.migrate()
    request_cleanup()
    pg = dataclasses.replace(settings, database_url=PG_URL)
    async with open_persistence(pg) as (saver, _):
        assert (await counter_graph(saver).aget_state(cfg)).values["n"] == 2
        history = [t async for t in saver.alist(cfg)]
        with sqlite3.connect(settings.data_dir / "threads.db") as db:
            n_src = db.execute("SELECT COUNT(*) FROM checkpoints WHERE thread_id = ?", (thread,)).fetchone()[0]
        assert len(history) == n_src
    await migrate.migrate()  # re-running skips existing threads instead of duplicating
    async with open_persistence(pg) as (saver, _):
        assert len([t async for t in saver.alist(cfg)]) == n_src


@needs_pg
async def test_messages_endpoint_rebuilds_history_from_postgres(settings):
    from langchain_core.messages import AIMessage, HumanMessage
    from conftest import FakeJudge
    from daybreak.builder import make_builder
    from daybreak.server import Platform, create_app

    # an Ollama model object needs no API key or network to construct
    pg = dataclasses.replace(settings, database_url=PG_URL, main_model="ollama:qwen4:35b-a3b")
    async with open_persistence(pg) as (saver, store):
        platform = Platform(pg, judge=FakeJudge(), checkpointer=saver, data_tools=[], store=store)
        app = platform.store.create_app("alice", "History")
        agent = await make_builder(app, "Alice", platform.store, None, pg, saver, [], None, store)
        cfg = {"configurable": {"thread_id": f"app:{app['id']}"}}
        await agent.aupdate_state(cfg, {"messages": [HumanMessage("make me a chart"), AIMessage("Done: v1 staged.")]})
        api = create_app(pg, platform)
        api.state.platform = platform
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://t") as c:
            await c.post("/api/login", json={"user": "alice"})
            msgs = (await c.get(f"/api/apps/{app['id']}/messages")).json()
        assert [(m["role"], m["text"]) for m in msgs] == [("user", "make me a chart"), ("assistant", "Done: v1 staged.")]


@needs_pg
async def test_migration_copies_the_registry(settings, monkeypatch):
    from conftest import write_app
    from daybreak import migrate
    from daybreak.appstore import AppStore
    from daybreak.db import PostgresDatabase

    src = AppStore(settings.data_dir)  # SQLite registry
    recipe = {"template": "blank", "servers": {"people-directory": ["list_people"]}, "skills": ["daybreak-app"],
              "prompt": "plain", "hashes": {}}
    app = src.create_app("alice", "Migrated app", recipe=recipe)
    write_app(src, app["id"])
    with src.checkout(app["id"]) as ws:
        n = src.snapshot(app["id"], "v1", ws, recipe=recipe)
    suggestion = src.add_suggestion(app["id"], "skill", "charts", [], "draw it")
    src.record_checks(app["id"], n, {"passed": True, "issues": []})
    src.record_verdict(app["id"], n, {"pass": True, "score": 0.9, "summary": "ok", "issues": []})
    src.set_slot(app["id"], 3, n)
    src.publish(app["id"], n, "alice")
    src.share(app["id"], "sales", "alice")
    audit_src = src.audit_log(app["id"])

    schema = f"t_{uuid.uuid4().hex[:12]}"
    monkeypatch.setenv("DAYBREAK_DATABASE_URL", PG_URL)
    monkeypatch.setenv("DAYBREAK_REGISTRY_SCHEMA", schema)
    try:
        await migrate.migrate()
        await migrate.migrate()  # idempotent
        dst = AppStore(settings.data_dir, db=PostgresDatabase(PG_URL, schema))
        got = dst.get_app(app["id"])
        assert got["published_version"] == n and got["shares"] == ["sales"]
        assert dst.slots_of(app["id"]) == {3: n}
        assert dst.version(app["id"], n)["verdict"]["pass"] is True
        assert got["recipe"] == recipe and dst.version_recipe(app["id"], n) == recipe
        assert dst.suggestions(app["id"]) == [suggestion]
        later = dst.add_suggestion(app["id"], "prompt", "analyst", [], "r")  # the id sequence moved past copied ids
        assert later["id"] > suggestion["id"]
        assert [a["id"] for a in dst.audit_log(app["id"])] == [a["id"] for a in audit_src]
        dst.audit("alice", app["id"], "after_migration", {})  # the id sequence moved past copied ids
        assert dst.audit_log(app["id"])[0]["id"] > audit_src[0]["id"]
        dst.db.close()
    finally:
        with psycopg.connect(PG_URL, autocommit=True) as c:
            c.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")


async def test_migration_uploads_app_files(settings, monkeypatch):
    from conftest import S3_UP, drop_s3_prefix, s3_settings
    from daybreak import migrate
    from daybreak.objects import open_object_store

    if not S3_UP:
        pytest.skip("S3 not reachable")
    legacy = settings.data_dir / "apps" / "old-app-123456"
    (legacy / "workspace").mkdir(parents=True)
    (legacy / "workspace" / "index.html").write_text("<html>draft</html>")
    (legacy / "versions" / "1").mkdir(parents=True)
    (legacy / "versions" / "1" / "index.html").write_text("<html>v1</html>")
    (legacy / "checks" / "1").mkdir(parents=True)
    (legacy / "checks" / "1" / "owner.png").write_bytes(b"\x89PNG fake")
    s = s3_settings(settings, f"tests/mig-{uuid.uuid4().hex[:10]}")
    for k, v in {"DAYBREAK_S3_BUCKET": s.s3_bucket, "DAYBREAK_S3_PREFIX": s.s3_prefix}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("DAYBREAK_DATABASE_URL", raising=False)
    try:
        await migrate.migrate()
        await migrate.migrate()  # idempotent
        objects = open_object_store(s)
        assert objects.list("apps/old-app-123456/") == [
            "apps/old-app-123456/checks/1/owner.png",
            "apps/old-app-123456/versions/1/index.html",
            "apps/old-app-123456/workspace/index.html",
        ]
        assert objects.get("apps/old-app-123456/versions/1/index.html") == b"<html>v1</html>"
    finally:
        drop_s3_prefix(s)
