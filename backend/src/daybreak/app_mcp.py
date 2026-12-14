"""Local stdio tools for building Daybreak apps from an external MCP client."""
import asyncio
import os
import tempfile
import unicodedata
import uuid
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from daybreak.appstore import Blocked, NotFound
from daybreak.checks import MAX_BYTES, MAX_FILES
from daybreak.config import load_settings
from daybreak.enterprise_data import AccessDenied, EnterpriseData
from daybreak.server import Platform
from daybreak.staging import stage


def create_mcp(platform: Platform, acting_user: str) -> FastMCP:
    user = EnterpriseData.user(acting_user)["id"]
    store = platform.store
    mcp = FastMCP("daybreak-apps", instructions=(
        "Build a static Daybreak app. Read daybreak://skills/daybreak-app before writing source, "
        "use the enterprise-data MCP server to explore available data, and submit the complete source "
        "to stage_preview. Fix any failed checks or review findings and have the app owner open "
        "the preview and publish from Daybreak."
    ))

    @mcp.resource("daybreak://skills/daybreak-app", mime_type="text/markdown")
    def app_skill() -> str:
        guide = (platform.settings.skills_dir / "daybreak-app" / "SKILL.md").read_text(encoding="utf-8")
        return guide + ("\n## External MCP clients\n"
                        "Use `stage_preview(app_id, files, slot, note)`. Send the full set of UTF-8 source files. "
                        "Changes appear as a version in Daybreak. Read its checks and verdict before asking the "
                        "owner to publish from the web UI.\n")

    @mcp.tool()
    def list_owned_apps() -> list[dict[str, Any]]:
        """List your apps, their published versions, and their staging slots."""
        return [{**app, "slots": store.slots_of(app["id"])} for app in store.list_apps() if app["owner"] == user]

    @mcp.tool()
    def create_app(name: str, description: str = "") -> dict[str, Any]:
        """Create a private app owned by the local acting user."""
        return store.create_app(user, name, description)

    @mcp.tool()
    async def stage_preview(app_id: str, files: dict[str, str], slot: int = 1, note: str = "") -> dict[str, Any]:
        """Stage a complete set of UTF-8 app files, keyed by relative path. Return checks and review."""
        try:
            app = store.get_app(app_id)
        except NotFound:
            raise Blocked("no such owned app") from None
        if app["owner"] != user:
            raise Blocked("no such owned app")
        if not 1 <= slot <= store.slots:
            raise Blocked(f"slot must be between 1 and {store.slots}")
        source = _app_files(files)

        holder = f"mcp:{uuid.uuid4().hex}"
        if not store.acquire_run(app_id, holder):
            raise Blocked("a build is already running for this app")
        recipe = store.draft_recipe(app_id)  # frozen when the run starts; NULL stays legacy

        async def renew_lease() -> None:
            while True:
                await asyncio.sleep(store.LEASE_SECONDS / 4)
                await asyncio.to_thread(store.renew_run, app_id, holder)

        renewer = asyncio.create_task(renew_lease())
        try:
            with tempfile.TemporaryDirectory(dir=store.scratch) as tmp:
                workspace = Path(tmp)
                for name, data in source.items():
                    target = workspace / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                result = await stage(store, platform.judge, app_id, slot, note, platform.browser, workspace,
                                     recipe=recipe, catalogue=platform.catalogue)
            store.audit(user, app_id, "mcp_stage", {"slot": slot, "version": result["version"]})
            return result
        finally:
            renewer.cancel()
            try:
                await asyncio.gather(renewer, return_exceptions=True)
            finally:
                store.release_run(app_id, holder)

    return mcp


def _app_files(files: dict[str, str]) -> dict[str, bytes]:
    if len(files) > MAX_FILES:
        raise Blocked(f"at most {MAX_FILES} source files are allowed")
    source = {}
    paths: dict[str, tuple[str, bool]] = {}
    total = 0
    for name, text in files.items():
        parts = name.split("/")
        if "\\" in name or any(ord(char) < 32 for char in name) or any(
            not part or part.startswith(".") or part == "__pycache__" for part in parts
        ):
            raise Blocked("file paths must be relative and contain only visible path components")
        for end in range(1, len(parts) + 1):
            path = "/".join(parts[:end])
            key = unicodedata.normalize("NFC", path).casefold()
            is_file = end == len(parts)
            previous = paths.setdefault(key, (path, is_file))
            if previous != (path, is_file):
                raise Blocked("source paths conflict on a case-insensitive filesystem or use a file as a directory")
        data = text.encode("utf-8")
        total += len(data)
        if total > MAX_BYTES:
            raise Blocked(f"source files must total at most {MAX_BYTES} bytes")
        source[name] = data
    return source


def main() -> None:
    actor = os.environ.get("DAYBREAK_ACTING_USER", "")
    try:
        EnterpriseData.user(actor)
    except AccessDenied:
        raise SystemExit("Set DAYBREAK_ACTING_USER to a Daybreak demo user before starting this local server.") from None
    platform = Platform(load_settings())
    try:
        create_mcp(platform, actor).run(transport="stdio")
    finally:
        platform.store.db.close()


if __name__ == "__main__":
    main()
