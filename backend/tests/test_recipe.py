import dataclasses

import pytest

from daybreak.recipe import (LEGACY_TEMPLATE, Recipe, RecipeError, from_template, legacy_recipe, normalize,
                             runtime_allows, stale_parts)


def test_template_recipe_adds_locked_and_data_access(cat, settings):
    r = normalize(cat, from_template(cat, "dashboard").to_json(), settings)
    assert "daybreak-app" in r.skills and "data-access" in r.skills and r.prompt == "exec-brief"


def test_blank_has_only_daybreak_app(cat, settings):
    r = normalize(cat, from_template(cat, "blank").to_json(), settings)
    assert r.servers == {} and r.skills == ("daybreak-app",)


def test_removing_enterprise_data_drops_data_access(cat, settings):
    raw = from_template(cat, "dashboard").to_json()
    raw["servers"] = {}
    assert "data-access" not in normalize(cat, raw, settings).skills


def test_unknown_tool_and_unavailable_server_rejected(cat, settings):
    raw = from_template(cat, "blank").to_json()
    with pytest.raises(RecipeError, match="send_mail"):
        normalize(cat, {**raw, "servers": {"enterprise-data": ["send_mail"]}}, settings)
    with pytest.raises(RecipeError, match="not connected"):
        normalize(cat, {**raw, "servers": {"slack-read": ["list_my_channels"]}},
                  dataclasses.replace(settings, slack_bot_token=None))


def test_unknown_server_skill_and_prompt_rejected(cat, settings):
    raw = from_template(cat, "blank").to_json()
    with pytest.raises(RecipeError, match="nope"):
        normalize(cat, {**raw, "servers": {"nope": []}}, settings)
    with pytest.raises(RecipeError, match="nope"):
        normalize(cat, {**raw, "skills": ["nope"]}, settings)
    with pytest.raises(RecipeError, match="prompt"):
        normalize(cat, {**raw, "prompt": ""}, settings)
    with pytest.raises(RecipeError, match="nope"):
        normalize(cat, {**raw, "prompt": "nope"}, settings)


def test_runtime_allows_only_recipe_tools(cat, settings):
    r = normalize(cat, {**from_template(cat, "blank").to_json(), "servers": {"people-directory": ["list_people"]}}, settings)
    assert runtime_allows(cat, r, "people-directory", "list_people") is None
    assert "not in this app's recipe" in runtime_allows(cat, r, "people-directory", "get_person")
    assert "not in this app's recipe" in runtime_allows(cat, r, "enterprise-data", "query_dataset")


def test_runtime_refuses_recipe_tool_unknown_to_catalogue(cat):
    r = Recipe("x", {"enterprise-data": ("ghost",)}, ("daybreak-app",), "plain", {})
    reason = runtime_allows(cat, r, "enterprise-data", "ghost")
    assert "not available to running apps" in reason and "not in this app's recipe" not in reason


def test_stale_after_token_removed(cat, settings):
    s = dataclasses.replace(settings, slack_bot_token="x")
    r = normalize(cat, {**from_template(cat, "blank").to_json(), "servers": {"slack-read": ["channel_history"]}}, s)
    gone = dataclasses.replace(s, slack_bot_token=None)
    assert stale_parts(cat, r, gone) == ["server:slack-read"]
    with pytest.raises(RecipeError):
        normalize(cat, r.to_json(), gone)
    kept = normalize(cat, r.to_json(), gone, allow_stale=frozenset({"server:slack-read"}))
    assert kept.servers == r.servers and kept.hashes == r.hashes


def test_stale_missing_parts_listed_and_kept(cat, settings):
    r = Recipe("x", {"enterprise-data": ("gone_tool",)}, ("daybreak-app", "ghost"), "ghost-prompt", {})
    assert stale_parts(cat, r, settings) == ["tool:enterprise-data.gone_tool", "skill:ghost", "prompt:ghost-prompt"]
    kept = normalize(cat, r.to_json(), settings, allow_stale=frozenset(stale_parts(cat, r, settings)))
    assert "ghost" in kept.skills and kept.prompt == "ghost-prompt"


def test_hashes_follow_catalogue(cat, settings):
    r = normalize(cat, from_template(cat, "dashboard").to_json(), settings)
    assert r.hashes["skill:daybreak-app"] == cat.skills["daybreak-app"].hash
    assert r.hashes["prompt:exec-brief"] == cat.prompts["exec-brief"].hash
    assert r.hashes["server:enterprise-data"] == cat.servers["enterprise-data"].hash


def test_legacy_recipe(cat, settings):
    r = legacy_recipe(cat)
    assert r.template == LEGACY_TEMPLATE and r.prompt == "plain" and r.skills == ("daybreak-app", "data-access")
    assert r.servers == {"enterprise-data": tuple(t.name for t in cat.servers["enterprise-data"].tools)}
    assert stale_parts(cat, r, settings) == []


def test_json_round_trip(cat, settings):
    r = normalize(cat, from_template(cat, "weekly-report").to_json(), settings)
    assert Recipe.from_json(r.to_json()) == r
