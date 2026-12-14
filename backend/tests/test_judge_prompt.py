from daybreak.judge import PROMPT


def test_prompt_template_only_has_the_expected_placeholders():
    # Literal braces (e.g. SDK signatures) must be escaped or the judge fails closed on every call.
    before, _, after = PROMPT.partition("{attachments}")
    rendered = before.format(inputs="SPEC", outputs="FILES") + after.format()
    assert "SPEC" in rendered and "FILES" in rendered
    assert "{id, name, title, groups, regions}" in rendered
