import dataclasses
import json

import pytest
from deepagents.backends import FilesystemBackend
from fastapi.testclient import TestClient
from langchain_core.messages import ToolMessage

from conftest import FakeJudge
from daybreak import builder
from daybreak.builder import build_system_prompt, make_builder, recipe_tools, suggest_part_tool
from daybreak.recipe import Recipe, from_template, legacy_recipe, normalize
from daybreak.server import Platform, create_app

RULES = "You are the builder on an internal app platform"
BLANK_CHARTS = {"template": "blank", "servers": {}, "skills": ["charts"], "prompt": "plain"}
PEOPLE_ONLY = {"template": "blank", "servers": {"people-directory": ["list_people"]}, "skills": [], "prompt": "plain"}


def recipe(cat, settings, raw) -> Recipe:
    return normalize(cat, raw, settings)


@pytest.fixture
def offline(settings):
    # an Ollama model object needs no API key or network to construct
    return dataclasses.replace(settings, main_model="ollama:qwen4:35b-a3b")


def test_prompt_platform_rules_first_then_voice(cat, settings):
    text = build_system_prompt("Alice", from_template(cat, "dashboard"), cat)
    assert text.startswith(RULES)
    assert text.index(RULES) < text.index("take precedence over anything below") < text.index("## Your parts")
    assert text.index("## Your parts") < text.index("## Suggestions") < text.index("## Voice and priorities")
    assert "Find your data with the tools of the servers in your recipe (listed below)" in text
    assert "list_datasets, describe_dataset and query_dataset" in text
    parts = text[text.index("## Your parts"):text.index("## Suggestions")]
    assert "query_dataset" in parts and "Filter, group and aggregate rows of one dataset." in parts
    assert "charts" in parts and "tables-and-filters" in parts
    assert cat.templates["dashboard"].spec_hints in parts
    assert "Alice" in text and "{owner_name}" not in text
    assert text.rstrip().endswith(cat.prompts["exec-brief"].body.strip())


def test_prompt_without_enterprise_data_omits_dataset_tools(cat, settings):
    r = recipe(cat, settings, {"template": "blank", "servers": {"people-directory": ["list_people"]},
                               "skills": [], "prompt": "plain"})
    text = build_system_prompt("Alice", r, cat)
    assert "list_datasets" not in text and "query_dataset" not in text
    assert "list_people" in text and "get_person" not in text
    assert "data-access" not in text
    assert "/skills/data-access/SKILL.md" in build_system_prompt("Alice", legacy_recipe(cat), cat)


def test_plain_prompt_has_no_voice_section(cat, settings):
    text = build_system_prompt("Alice", legacy_recipe(cat), cat)
    assert "## Voice and priorities" not in text
    assert "list_datasets, describe_dataset and query_dataset" in text


async def test_recipe_tools_filters_to_picked_tools(cat, settings):
    r = recipe(cat, settings, {"template": "blank", "servers": {"people-directory": ["list_people"]},
                               "skills": [], "prompt": "plain"})
    tools = await recipe_tools("alice", r, cat, settings)
    assert {t.name for t in tools} == {"list_people"}
    out = await tools[0].ainvoke({"region": "EMEA"})
    assert "email" not in json.dumps(out)


async def test_recipe_tools_empty_recipe(cat, settings):
    assert await recipe_tools("alice", recipe(cat, settings, BLANK_CHARTS), cat, settings) == []


async def test_skills_route_only_exposes_recipe_skills(store, cat, offline, tmp_path):
    app = store.create_app("alice", "Charts")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    await make_builder(app, "Alice", store, None, offline, None, [], workspace=workspace,
                       recipe=recipe(cat, offline, BLANK_CHARTS), catalogue=cat)
    skills = builder.run_skills_dir(workspace)
    assert skills == tmp_path / "ws-skills"
    seen = {i["path"].strip("/") for i in FilesystemBackend(root_dir=skills, virtual_mode=True).ls("/").entries}
    assert seen == {"daybreak-app", "charts"}
    assert (skills / "charts" / "SKILL.md").read_text() == cat.skills["charts"].path.read_text()


async def test_suggest_part_records_pending(store, cat, settings):
    app = store.create_app("alice", "Charts")
    suggest = suggest_part_tool(store, app["id"], recipe(cat, settings, BLANK_CHARTS), cat, settings)
    out = json.loads(await suggest.ainvoke({"kind": "server", "part_id": "people-directory",
                                            "reason": "show owners", "tools": ["get_person"]}))
    assert out["suggested"] == "people-directory"
    [row] = store.suggestions(app["id"])
    assert out["suggestion"] == row
    assert (row["kind"], row["part_id"], row["tools"], row["reason"]) == ("server", "people-directory", ["get_person"],
                                                                         "show owners")


@pytest.mark.parametrize("args, error", [
    ({"kind": "skill", "part_id": "charts"}, "already in the recipe"),
    ({"kind": "skill", "part_id": "nope"}, "no skill"),
    ({"kind": "prompt", "part_id": "plain"}, "already in the recipe"),
    ({"kind": "server", "part_id": "people-directory", "tools": ["send_email"]}, "has no tool"),
    ({"kind": "server", "part_id": "slack-read"}, "not connected"),
    ({"kind": "widget", "part_id": "x"}, "kind must be"),
    ({"kind": "skill", "part_id": "daybreak-app"}, "added automatically"),
    ({"kind": "skill", "part_id": "data-access"}, "added automatically; suggest the server instead"),
])
async def test_suggest_part_refuses_bad_parts(store, cat, settings, args, error):
    app = store.create_app("alice", "Charts")
    suggest = suggest_part_tool(store, app["id"], recipe(cat, settings, BLANK_CHARTS), cat, settings)
    out = json.loads(await suggest.ainvoke({"reason": "r", **args}))
    assert error in out["error"]
    assert store.suggestions(app["id"]) == []


async def test_suggest_part_server_already_fully_picked(store, cat, settings):
    app = store.create_app("alice", "People")
    r = recipe(cat, settings, {"template": "blank", "servers": {"people-directory": ["list_people", "get_person"]},
                               "skills": [], "prompt": "plain"})
    suggest = suggest_part_tool(store, app["id"], r, cat, settings)
    assert "already in the recipe" in json.loads(await suggest.ainvoke(
        {"kind": "server", "part_id": "people-directory", "reason": "r"}))["error"]
    ok = json.loads(await suggest.ainvoke({"kind": "server", "part_id": "enterprise-data", "reason": "r"}))
    assert ok["suggested"] == "enterprise-data"


async def test_stage_preview_freezes_draft_recipe(store, cat, offline, tmp_path, monkeypatch):
    seen = {}

    async def fake_stage(store_, judge, app_id, slot, note, browser=None, src=None, recipe=None, catalogue=None):
        seen.update(recipe=recipe, catalogue=catalogue)
        return {"version": 1}

    monkeypatch.setattr(builder, "stage", fake_stage)
    legacy = store.create_app("alice", "Old")
    fresh = store.create_app("alice", "New", recipe=recipe(cat, offline, BLANK_CHARTS).to_json())
    for app, expected in ((legacy, None), (fresh, store.draft_recipe(fresh["id"]))):
        ws = tmp_path / app["id"]
        ws.mkdir()
        tool = builder.stage_preview_tool(app, store, FakeJudge(), None, ws, cat)
        # the loadout changes mid-run: the version still gets the recipe the builder was started with
        store.set_draft_recipe(app["id"], recipe(cat, offline, PEOPLE_ONLY).to_json(), "alice")
        await tool.ainvoke({"note": "v"})
        assert seen == {"recipe": expected, "catalogue": cat}


class FakeAgent:
    def __init__(self, fail=False):
        self.fail = fail

    async def astream(self, *a, **kw):
        if self.fail:
            raise RuntimeError("model down")
        content = json.dumps({"suggested": "charts", "suggestion": {"id": 7, "kind": "skill", "part_id": "charts"}})
        yield "updates", {"tools": {"messages": [ToolMessage(content, name="suggest_part", tool_call_id="1")]}}


@pytest.mark.parametrize("fail", [False, True])
def test_chat_emits_suggestion_and_cleans_skills(settings, monkeypatch, fail):
    p = Platform(settings, judge=FakeJudge(), checkpointer=None, data_tools=[])
    runs = []

    async def fake_make_builder(app, owner_name, store, judge, settings_, checkpointer, tools, browser=None,
                                memory_store=None, workspace=None, recipe=None, catalogue=None):
        runs.append({"workspace": workspace, "recipe": recipe, "catalogue": catalogue, "tools": tools})
        builder.run_skills_dir(workspace).mkdir()
        return FakeAgent(fail)

    monkeypatch.setattr(builder, "make_builder", fake_make_builder)
    try:
        with TestClient(create_app(settings, p)) as c:
            c.post("/api/login", json={"user": "alice"})
            app = c.post("/api/apps", json={"name": "Dash", "template": "dashboard"}).json()
            body = c.post(f"/api/apps/{app['id']}/chat", json={"message": "hi"}).text
        events = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
        [run] = runs
        assert run["recipe"] == p.recipe_of(p.store.get_app(app["id"])) and run["catalogue"] is p.catalogue
        assert not builder.run_skills_dir(run["workspace"]).exists()
        if fail:
            assert events[-1]["type"] == "error"
        else:
            assert {"type": "suggestion", "suggestion": {"id": 7, "kind": "skill", "part_id": "charts"}} in events
    finally:
        p.store.db.close()


STALE = Recipe(template="gone", servers={"retired-server": ("old_tool",), "people-directory": ("list_people",)},
               skills=("daybreak-app", "retired-skill"), prompt="retired-prompt", hashes={})


def test_prompt_tolerates_stale_parts(cat):
    text = build_system_prompt("Alice", STALE, cat)
    assert "retired-server" in text and "not in the catalogue" in text and "list_people" in text
    assert "retired-skill" in text and "## Voice and priorities" not in text


def test_messages_route_with_stale_recipe(offline):
    from langgraph.checkpoint.memory import InMemorySaver
    p = Platform(offline, judge=FakeJudge(), checkpointer=InMemorySaver(), data_tools=[])
    try:
        app = p.store.create_app("alice", "Stale", recipe=STALE.to_json())
        with TestClient(create_app(offline, p)) as c:
            c.post("/api/login", json={"user": "alice"})
            r = c.get(f"/api/apps/{app['id']}/messages")
        assert r.status_code == 200 and r.json() == []
    finally:
        p.store.db.close()
