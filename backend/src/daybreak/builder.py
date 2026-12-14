"""The builder: a Deep Agents agent that writes one app's workspace and stages it."""
import json
import os
import sys
from pathlib import Path

from deepagents import FilesystemPermission, create_deep_agent
from deepagents.backends import CompositeBackend, FilesystemBackend, StoreBackend
from langchain_core.tools import tool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore

from daybreak.appstore import AppStore
from daybreak.browser_check import BrowserChecker
from daybreak.config import Settings
from daybreak.judge import Judge
from daybreak.models import make_model
from daybreak.persistence import memory_namespace
from daybreak.staging import stage

SYSTEM_PROMPT = """You are the builder on an internal app platform. You turn a colleague's request into a small,
working web app on company data, and you get it through review.

The app's files are the filesystem root you can see (/). Skills live under /skills/ (read-only):
read /skills/daybreak-app/SKILL.md and /skills/data-access/SKILL.md before you write any app code.

Every time:
1. Find the data: use list_datasets, describe_dataset and query_dataset. You act as the app's owner,
   {owner_name}, and see only what they may see. Viewers will see only their own rows.
2. Write /spec.md first: purpose, audience, the datasets and queries used, and 3-6 acceptance checks.
   If the request is too vague to write acceptance checks, ask one short question instead of building.
3. Build index.html, app.js and styles.css as the skill describes.
4. Call stage_preview. It snapshots the files, runs platform checks and an independent review.
5. If checks fail or the review does not pass, fix what it says and stage again (at most 3 rounds).
6. Reply briefly: what the app does, the preview link, and the review result. Never claim it passed if it did not.
   Publishing and sharing are the owner's decisions in the UI; you cannot do either.

Memory: /memories/ persists across all of {owner_name}'s apps (nobody else can read it). Keep
/memories/AGENTS.md short: lasting preferences they state (style, number formats, definitions such as
"pipeline means pending orders"), one line each. Update it when they say something that should apply to
future apps. Never store data rows, query results, credentials or anything about other people.
"""


async def data_tools(owner: str, settings: Settings) -> list:
    """Enterprise data tools over MCP, acting as the app owner."""
    client = MultiServerMCPClient({
        "enterprise": {
            "transport": "stdio",
            "command": sys.executable,
            "args": ["-m", "daybreak.mcp_server"],
            "env": {"DAYBREAK_ACTING_USER": owner, "DAYBREAK_DATA_DIR": str(settings.data_dir),
                    "PATH": os.environ.get("PATH", "")},
        }
    })
    return await client.get_tools()


async def make_builder(app: dict, owner_name: str, store: AppStore, judge: Judge | None, settings: Settings,
                       checkpointer: BaseCheckpointSaver, tools_from_data: list,
                       browser: BrowserChecker | None = None, memory_store: BaseStore | None = None,
                       workspace: Path | None = None):
    """workspace: the scratch folder holding this run's checkout of the app draft (see AppStore.checkout)."""
    app_id = app["id"]

    @tool
    async def stage_preview(note: str, slot: int = 1) -> str:
        """Snapshot the app as a new version, run platform checks, open it in a headless browser (as the owner,
        then with data access denied), run the independent review, and load it into a staging slot (1-11) with
        its own preview URL. Returns JSON with checks (including what the browser saw) and the review verdict."""
        if workspace is None or judge is None:
            return json.dumps({"error": "staging is not available in this session"})
        store.commit_workspace(app_id, workspace)  # save the draft first, so it survives whatever happens next
        result = await stage(store, judge, app_id, slot, note, browser, workspace)
        return json.dumps(result)

    routes = {"/skills/": FilesystemBackend(root_dir=settings.skills_dir, virtual_mode=True)}
    if memory_store is not None:
        ns = memory_namespace(app["owner"])
        routes["/memories/"] = StoreBackend(namespace=lambda _rt: ns, store=memory_store)
    backend = CompositeBackend(
        default=FilesystemBackend(root_dir=workspace or store.scratch / "empty", virtual_mode=True),
        routes=routes,
    )
    return create_deep_agent(
        model=make_model(settings.main_model, settings),
        tools=[stage_preview, *tools_from_data],
        system_prompt=SYSTEM_PROMPT.format(owner_name=owner_name),
        skills=["/skills/"],
        memory=["/memories/AGENTS.md"] if memory_store is not None else None,
        backend=backend,
        store=memory_store,
        permissions=[FilesystemPermission(operations=["write"], paths=["/skills/**"], mode="deny")],
        checkpointer=checkpointer,
        name="daybreak-builder",
    )
