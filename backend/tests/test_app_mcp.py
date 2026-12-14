from dataclasses import replace

from fastapi.testclient import TestClient
from mcp.shared.memory import create_connected_server_and_client_session

from conftest import GOOD_APP, FakeJudge
from daybreak.app_mcp import create_mcp
from daybreak.server import Platform, create_app


async def test_external_client_stages_an_app_for_the_web_publish_flow(registry_settings):
    settings = replace(registry_settings, browser_check="off")
    judge = FakeJudge()
    platform = Platform(settings, judge=judge)
    store = platform.store
    try:
        store.create_app("bob", "Bob's private app")
        mcp = create_mcp(platform, "alice")
        async with create_connected_server_and_client_session(mcp._mcp_server) as session:
            guide = await session.read_resource("daybreak://skills/daybreak-app")
            assert "stage_preview(app_id, files, slot, note)" in guide.contents[0].text
            created = await session.call_tool("create_app", {"name": "Orders"})
            assert not created.isError
            app_id = created.structuredContent["id"]
            listed = await session.call_tool("list_owned_apps", {})
            assert [app["id"] for app in listed.structuredContent["result"]] == [app_id]
            staged = await session.call_tool("stage_preview", {"app_id": app_id, "files": GOOD_APP, "slot": 2})
            assert not staged.isError
            result = staged.structuredContent
            assert result["checks"]["passed"] and result["verdict"]["pass"]
            assert judge.calls == 1
        with TestClient(create_app(settings, platform)) as web:
            web.post("/api/login", json={"user": "alice"})
            assert web.get(result["preview_url"]).status_code == 200
            assert web.post(f"/api/apps/{app_id}/publish", json={"version": result["version"]}).status_code == 200
    finally:
        store.db.close()


async def test_staging_enforces_ownership_paths_and_build_lease(settings):
    settings = replace(settings, browser_check="off")
    judge = FakeJudge()
    platform = Platform(settings, judge=judge)
    store = platform.store
    try:
        owned = store.create_app("alice", "Owned")["id"]
        private = store.create_app("bob", "Private")["id"]
        assert store.acquire_run(owned, "web-builder")
        mcp = create_mcp(platform, "alice")
        async with create_connected_server_and_client_session(mcp._mcp_server) as session:
            for app_id, files, slot, expected in [
                (private, GOOD_APP, 1, "no such owned app"),
                (owned, {"../outside": "data"}, 1, "file paths must be relative"),
                (owned, {"index.html": "first", "Index.html": "second"}, 1, "source paths conflict"),
                (owned, GOOD_APP, 0, "slot must be between"),
                (owned, GOOD_APP, 1, "a build is already running"),
            ]:
                result = await session.call_tool("stage_preview", {"app_id": app_id, "files": files, "slot": slot})
                assert result.isError and expected in result.content[0].text
            assert store.versions(private) == store.versions(owned) == []
            store.release_run(owned, "web-builder")
            result = await session.call_tool("stage_preview", {"app_id": owned, "files": {"spec.md": "# Spec"}})
            assert not result.isError
            assert result.structuredContent["checks"]["passed"] is False
            assert result.structuredContent["verdict"]["pass"] is False
            assert judge.calls == 0
            assert not store.run_active(owned)
    finally:
        store.db.close()
