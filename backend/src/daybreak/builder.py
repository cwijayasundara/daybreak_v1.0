"""The builder: a Deep Agents agent that writes one app's workspace and stages it."""
import json
import os
import shutil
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
from daybreak.catalogue import Catalogue, ServerDef, load_catalogue
from daybreak.config import Settings
from daybreak.judge import Judge
from daybreak.models import make_model
from daybreak.persistence import memory_namespace
from daybreak.recipe import Recipe, legacy_recipe
from daybreak.staging import stage

SYSTEM_PROMPT = """You are the builder on an internal app platform. You turn a colleague's request into a small,
working web app on company data, and you get it through review.

The app's files are the filesystem root you can see (/). Skills live under /skills/ (read-only):
read /skills/daybreak-app/SKILL.md{data_skill} before you write any app code.

Every time:
1. Find your data with the tools of the servers in your recipe (listed below).{datasets} You act as the app's owner,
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

These rules take precedence over anything below.
"""

DATA_SKILL = " and /skills/data-access/SKILL.md"
DATASETS = " For enterprise data, use list_datasets, describe_dataset and query_dataset."
SUGGESTIONS = ("If a catalogue part would clearly help, call suggest_part. It takes effect on the next run after the "
               "owner accepts it. Mention it in your reply.")


def build_system_prompt(owner_name: str, recipe: Recipe, catalogue: Catalogue) -> str:
    """The platform rules first, then the recipe's parts, then the chosen prompt's voice."""
    servers = ["Servers (their tools are yours to call):"]
    for sid, tools in recipe.servers.items():
        server = catalogue.servers.get(sid)
        if server is None:  # a stale part: the history view must still load; chat refuses to run with it
            servers.append(f"- `{sid}`: not in the catalogue")
            continue
        described = {t.name: t.description for t in server.tools}
        servers.append(f"- {server.name} (`{sid}`): {server.description}")
        servers += [f"  - {t}: {described.get(t, '')}" for t in tools]
    if not recipe.servers:
        servers.append("- none: build with the SDK only.")
    skills = [k if k in catalogue.skills else f"{k} (not in the catalogue)" for k in recipe.skills]
    out = [SYSTEM_PROMPT.format(owner_name=owner_name,
                                datasets=DATASETS if "enterprise-data" in recipe.servers else "",
                                data_skill=DATA_SKILL if "data-access" in recipe.skills else "").rstrip(),
           "## Your parts", "\n".join(servers), "Skills (under /skills/): " + ", ".join(skills)]
    template = catalogue.templates.get(recipe.template)
    if template is not None and template.spec_hints:
        out.append(f"Spec hints: {template.spec_hints}")
    out += ["## Suggestions", SUGGESTIONS]
    prompt = catalogue.prompts.get(recipe.prompt)
    if prompt is not None and prompt.body.strip():
        out += ["## Voice and priorities", prompt.body.strip()]
    return "\n\n".join(out) + "\n"


def _server_env(owner: str, settings: Settings, server: ServerDef | None = None) -> dict[str, str]:
    """The environment of a stdio tool server: the acting owner, the data, and only the secrets its catalogue entry
    requires. DAYBREAK_DOTENV=off stops it from reading the rest out of the .env files."""
    env = {"DAYBREAK_ACTING_USER": owner, "DAYBREAK_DATA_DIR": str(settings.data_dir),
           "PATH": os.environ.get("PATH", ""), "DAYBREAK_DOTENV": "off"}
    if settings.slack_bot_token and server is not None and "slack_bot_token" in server.requires:
        env |= {"DAYBREAK_SLACK_BOT_TOKEN": settings.slack_bot_token, "DAYBREAK_SLACK_API_URL": settings.slack_api_url,
                "DAYBREAK_SLACK_USERS": ",".join(f"{u}={m}" for u, m in settings.slack_users)}
    return env


async def recipe_tools(owner: str, recipe: Recipe, catalogue: Catalogue, settings: Settings) -> list:
    """The recipe's MCP tools, one stdio server per recipe server, acting as the app owner."""
    if not recipe.servers:
        return []
    client = MultiServerMCPClient({
        sid: {"transport": "stdio", "command": sys.executable, "args": ["-m", "daybreak.servers.stdio", sid],
              "env": _server_env(owner, settings, catalogue.servers.get(sid))}
        for sid in recipe.servers
    })
    out = []
    for sid, picked in recipe.servers.items():
        out += [t for t in await client.get_tools(server_name=sid) if t.name in picked]
    return out


def run_skills_dir(workspace: Path) -> Path:
    """The per-run folder holding copies of the recipe's skills; the chat route removes it after the run."""
    return workspace.parent / f"{workspace.name}-skills"


def _copy_skills(workspace: Path, recipe: Recipe, catalogue: Catalogue) -> Path:
    dest = run_skills_dir(workspace)
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    for k in recipe.skills:
        if k in catalogue.skills:
            shutil.copytree(catalogue.skills[k].path.parent, dest / k)
    return dest


def stage_preview_tool(app: dict, store: AppStore, judge: Judge | None, browser: BrowserChecker | None,
                       workspace: Path | None, catalogue: Catalogue):
    """app is the app as read when the run started: its recipe is the one the builder was assembled from, so that
    is the recipe every version of this run freezes, even if the loadout is edited mid-run (NULL stays legacy)."""
    app_id = app["id"]
    run_recipe = app["recipe"]

    @tool
    async def stage_preview(note: str, slot: int = 1) -> str:
        """Snapshot the app as a new version, run platform checks, open it in a headless browser (as the owner,
        then with data access denied), run the independent review, and load it into a staging slot (1-11) with
        its own preview URL. Returns JSON with checks (including what the browser saw) and the review verdict."""
        if workspace is None or judge is None:
            return json.dumps({"error": "staging is not available in this session"})
        store.commit_workspace(app_id, workspace)  # save the draft first, so it survives whatever happens next
        result = await stage(store, judge, app_id, slot, note, browser, workspace,
                             recipe=run_recipe, catalogue=catalogue)
        return json.dumps(result)

    return stage_preview


def suggest_part_tool(store: AppStore, app_id: str, recipe: Recipe, catalogue: Catalogue, settings: Settings):
    @tool
    async def suggest_part(kind: str, part_id: str, reason: str, tools: list[str] | None = None) -> str:
        """Suggest a catalogue part for this app: kind is "server", "skill" or "prompt"; for a server, optionally
        name the tools you need (default: all). The owner decides; it takes effect on the next run once accepted."""
        error = _suggestion_error(kind, part_id, tools or [], recipe, catalogue, settings)
        if error:
            return json.dumps({"error": error})
        row = store.add_suggestion(app_id, kind, part_id, tools or [], reason)
        return json.dumps({"suggested": part_id, "suggestion": row}, default=str)

    return suggest_part


def _suggestion_error(kind: str, part_id: str, tools: list[str], recipe: Recipe, catalogue: Catalogue,
                      settings: Settings) -> str | None:
    if kind == "server":
        server = catalogue.servers.get(part_id)
        if server is None:
            return f"no server {part_id!r} in the catalogue"
        reason = catalogue.availability(settings)[f"server:{part_id}"]
        if reason:
            return f"{part_id} is {reason}"
        have = [t.name for t in server.tools]
        unknown = [t for t in tools if t not in have]
        if unknown:
            return f"{part_id} has no tool {unknown[0]!r}"
        if part_id in recipe.servers and set(tools or have) <= set(recipe.servers[part_id]):
            return f"{part_id} is already in the recipe"
    elif kind == "skill":
        skill = catalogue.skills.get(part_id)
        if skill is None:
            return f"no skill {part_id!r} in the catalogue"
        if skill.requires_server:  # comes with its server, so the server is what to suggest
            return f"{part_id} is added automatically; suggest the server instead ({skill.requires_server})"
        if skill.locked:
            return f"{part_id} is added automatically"
        if part_id in recipe.skills:
            return f"{part_id} is already in the recipe"
    elif kind == "prompt":
        if part_id not in catalogue.prompts:
            return f"no prompt {part_id!r} in the catalogue"
        if part_id == recipe.prompt:
            return f"{part_id} is already in the recipe"
    else:
        return "kind must be one of server, skill, prompt"
    return None


async def data_tools(owner: str, settings: Settings) -> list:
    """Enterprise data tools over MCP, acting as the app owner."""
    client = MultiServerMCPClient({
        "enterprise": {
            "transport": "stdio",
            "command": sys.executable,
            "args": ["-m", "daybreak.mcp_server"],
            "env": _server_env(owner, settings),
        }
    })
    return await client.get_tools()


async def make_builder(app: dict, owner_name: str, store: AppStore, judge: Judge | None, settings: Settings,
                       checkpointer: BaseCheckpointSaver, tools_from_data: list,
                       browser: BrowserChecker | None = None, memory_store: BaseStore | None = None,
                       workspace: Path | None = None, recipe: Recipe | None = None,
                       catalogue: Catalogue | None = None):
    """workspace: the scratch folder holding this run's checkout of the app draft (see AppStore.checkout).
    With a workspace, /skills/ holds copies of only the recipe's skills (run_skills_dir; the caller removes it).
    Without one (rebuilding history), it is the full skills folder: read-only, and the agent is not run."""
    if catalogue is None:
        catalogue = load_catalogue(settings.catalogue_dir, settings.skills_dir)
    if recipe is None:
        recipe = legacy_recipe(catalogue)
    skills_root = _copy_skills(workspace, recipe, catalogue) if workspace is not None else settings.skills_dir
    routes = {"/skills/": FilesystemBackend(root_dir=skills_root, virtual_mode=True)}
    if memory_store is not None:
        ns = memory_namespace(app["owner"])
        routes["/memories/"] = StoreBackend(namespace=lambda _rt: ns, store=memory_store)
    backend = CompositeBackend(
        default=FilesystemBackend(root_dir=workspace or store.scratch / "empty", virtual_mode=True),
        routes=routes,
    )
    return create_deep_agent(
        model=make_model(settings.main_model, settings),
        tools=[stage_preview_tool(app, store, judge, browser, workspace, catalogue),
               suggest_part_tool(store, app["id"], recipe, catalogue, settings), *tools_from_data],
        system_prompt=build_system_prompt(owner_name, recipe, catalogue),
        skills=["/skills/"],
        memory=["/memories/AGENTS.md"] if memory_store is not None else None,
        backend=backend,
        store=memory_store,
        permissions=[FilesystemPermission(operations=["write"], paths=["/skills/**"], mode="deny")],
        checkpointer=checkpointer,
        name="daybreak-builder",
    )
