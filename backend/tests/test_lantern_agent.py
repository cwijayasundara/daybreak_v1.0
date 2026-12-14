from langchain_core.messages import AIMessage, ToolMessage

from daybreak.lantern_agent import SYSTEM_PROMPT, run_log


def test_run_log_unwraps_mcp_content_blocks():
    log = run_log([
        AIMessage(content="", tool_calls=[{"name": "query_dataset", "args": {"dataset": "x"}, "id": "1"}]),
        ToolMessage(content=[{"type": "text", "text": '{"rows": 3}'}], tool_call_id="1", name="query_dataset"),
        ToolMessage(content='[{"type": "text", "text": "plain"}]', tool_call_id="2", name="whoami"),
        ToolMessage(content='{"status": "ok"}', tool_call_id="3", name="notify_owner"),
    ])
    assert [e["type"] for e in log] == ["tool_call", "tool_result", "tool_result", "tool_result"]
    assert [e.get("text") for e in log[1:]] == ['{"rows": 3}', "plain", '{"status": "ok"}']


def test_system_prompt_formats():
    text = SYSTEM_PROMPT.format(name="N", owner_name="Alice", owner_title="Lead", schedule="manual",
                                instructions="watch {things}", people="bob (Bob)", groups="sales")
    assert "watch {things}" in text and "approval" in text
