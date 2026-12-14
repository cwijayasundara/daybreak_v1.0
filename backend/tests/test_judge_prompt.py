from daybreak.judge import PROMPT, render_inputs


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
