import dataclasses

import pytest

from daybreak import judge
from daybreak.judge import PASS_SCORE, PROMPT, LLMJudge, render_inputs, render_prompt

DATA = {"template": "dashboard", "servers": {"enterprise-data": ["query_dataset"]}, "skills": [], "prompt": "plain"}
PEOPLE = {"template": "lookup", "servers": {"people-directory": ["list_people"]}, "skills": [], "prompt": "plain"}
BOTH = {**DATA, "servers": {**DATA["servers"], **PEOPLE["servers"]}}
STATIC = {"template": "blank", "servers": {}, "skills": [], "prompt": "plain"}


def test_prompt_template_only_has_the_expected_placeholders():
    # Literal braces (e.g. SDK signatures) must be escaped or the judge fails closed on every call.
    before, _, after = PROMPT.partition("{attachments}")
    rendered = before.format(inputs="SPEC", outputs="FILES") + after.format()
    assert "SPEC" in rendered and "FILES" in rendered
    assert "{id, name, title, groups, regions}" in rendered


def test_judge_prompt_mentions_call_and_recipe(tmp_path):
    (tmp_path / "spec.md").write_text("# s")
    recipe = {"template": "lookup", "servers": {"people-directory": ["list_people"]},
              "skills": ["daybreak-app"], "prompt": "analyst", "hashes": {}}
    text = render_inputs(tmp_path, {"passed": True, "issues": []}, recipe)
    assert "<recipe>" in text and "people-directory" in text and "list_people" in text and "analyst" in text
    assert "<recipe>\nlegacy" in render_inputs(tmp_path, {"passed": True, "issues": []}, None)
    assert "daybreak.call" in PROMPT


def _formatted(template: str) -> str:
    before, _, after = template.partition("{attachments}")
    return before.format(inputs="SPEC", outputs="FILES") + after.format()


def test_legacy_prompt_keeps_todays_text():
    assert render_prompt(None) == PROMPT
    assert "daybreak.query(dataset" in PROMPT and "daybreak.call(server" in PROMPT


@pytest.mark.parametrize("recipe", [None, DATA, PEOPLE, BOTH, STATIC])
def test_every_variant_formats(recipe):
    text = _formatted(render_prompt(recipe))
    assert "SPEC" in text and "FILES" in text and "{id, name, title, groups, regions}" in text


def test_prompt_describes_only_the_sdk_calls_the_recipe_allows():
    data = render_prompt(DATA)
    assert "daybreak.query(dataset" in data and "daybreak.datasets()" in data and "daybreak.call(" not in data
    people = render_prompt(PEOPLE)
    assert "daybreak.call(server" in people and "daybreak.query(dataset" not in people
    assert "daybreak.datasets(), daybreak.describe(dataset)" not in people
    assert "reads data only through daybreak.call" in people
    both = render_prompt(BOTH)
    assert "daybreak.query(dataset" in both and "daybreak.call(server" in both
    static = render_prompt(STATIC)
    assert "a static app with no data" in static
    assert "daybreak.query(dataset" not in static and "daybreak.call(server" not in static
    assert "(daybreak.query throws)" not in static


@pytest.fixture
def stub_evaluator(settings, monkeypatch):
    seen = {"prompts": [], "result": {"pass": True, "score": 0.9, "summary": "ok", "issues": []}}

    def fake_create(*, prompt, judge, output_schema, feedback_key):
        seen["prompts"].append(prompt)

        def run(**kw):
            if isinstance(seen["result"], Exception):
                raise seen["result"]
            return dict(seen["result"])
        return run

    monkeypatch.setattr(judge, "create_llm_as_judge", fake_create)
    monkeypatch.setattr(judge, "make_model", lambda name, s: object())
    seen["judge"] = LLMJudge(dataclasses.replace(settings, judge_model="stub"))
    return seen


async def test_llm_judge_uses_the_recipe_prompt(stub_evaluator, tmp_path):
    (tmp_path / "spec.md").write_text("# s")
    j = stub_evaluator["judge"]
    assert (await j.evaluate(tmp_path, {"passed": True, "issues": []}, recipe=STATIC))["pass"] is True
    await j.evaluate(tmp_path, {"passed": True, "issues": []}, recipe=None)
    assert stub_evaluator["prompts"][-2:] == [render_prompt(STATIC), PROMPT]


async def test_llm_judge_still_fails_closed_and_needs_the_pass_score(stub_evaluator, tmp_path):
    (tmp_path / "spec.md").write_text("# s")
    j = stub_evaluator["judge"]
    stub_evaluator["result"] = {"pass": True, "score": PASS_SCORE - 0.01, "summary": "meh", "issues": []}
    assert (await j.evaluate(tmp_path, {}, recipe=PEOPLE))["pass"] is False
    stub_evaluator["result"] = RuntimeError("model down")
    verdict = await j.evaluate(tmp_path, {}, recipe=PEOPLE)
    assert verdict["pass"] is False and "Review could not run" in verdict["summary"]
