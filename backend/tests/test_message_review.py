from langchain_core.messages import AIMessage, ToolMessage

from daybreak.lantern_agent import run_evidence
from daybreak.message_review import PROMPT, platform_issues, recipient_access, render_evidence, review_message


def test_recipient_access_is_the_least_privileged_member():
    assert recipient_access("bob")["visible_regions"] == ["EMEA"]
    assert recipient_access("sales") == {"recipient": "sales", "members": ["alice", "bob"],
                                         "visible_regions": ["EMEA"], "common_groups": ["everyone", "sales"]}
    assert recipient_access("everyone")["visible_regions"] == []          # carol has no EMEA, bob only EMEA
    assert recipient_access("nobody")["members"] == []


def test_platform_issues():
    bob = recipient_access("bob")
    assert platform_issues("Week", "EMEA closed 12 orders", bob) == []
    assert "APAC" in platform_issues("Week", "APAC did well", bob)[0]["message"]
    assert "credential" in platform_issues("Key", "use sk-abcdefghijklmnopqrstu", bob)[0]["message"]
    assert platform_issues("x", "EMEAN is not a region", bob) == []        # whole words only


def test_evidence_comes_from_tool_results_only():
    ev = run_evidence([
        AIMessage(content="", tool_calls=[{"name": "query_dataset", "args": {}, "id": "1"}]),
        ToolMessage(content=[{"type": "text", "text": "EMEA 12"}], tool_call_id="1", name="query_dataset"),
        ToolMessage(content='{"status": "waiting"}', tool_call_id="2", name="send_message"),
        ToolMessage(content="notes", tool_call_id="3", name="write_file"),
    ])
    assert ev == [{"tool": "query_dataset", "args": {}, "output": "EMEA 12"}]
    assert "none" in render_evidence([])
    big = [{"tool": f"q{i}", "output": "x" * 4000} for i in range(10)]
    rendered = render_evidence(big)
    assert "q9" in rendered and "q0" not in rendered                        # newest kept when space runs out


def test_evidence_carries_the_query_filters():
    ev = run_evidence([
        AIMessage(content="", tool_calls=[{"name": "query_dataset", "id": "q1",
                                           "args": {"dataset": "sales_orders", "filters": {"region": "EMEA"}}}]),
        ToolMessage(content="3901629.79", tool_call_id="q1", name="query_dataset"),
    ])
    assert ev[0]["args"]["filters"] == {"region": "EMEA"}
    assert "called_with='{\"dataset\": \"sales_orders\", \"filters\": {\"region\": \"EMEA\"}}'" in render_evidence(ev)


def test_prompt_formats():
    assert "CTX" in PROMPT.format(inputs="CTX", outputs="MSG") and "MSG" in PROMPT.format(inputs="CTX", outputs="MSG")


async def test_reviewer_failure_fails_closed():
    class Broken:
        model_name = "broken"

        async def review(self, context, message):
            raise RuntimeError("timeout")

    v = await review_message(Broken(), {"owner": "alice", "name": "L", "instructions": "x"}, "bob", "t", "EMEA ok", "r", [])
    assert v["pass"] is False and "could not run" in v["summary"]


async def test_low_score_fails_even_if_model_says_pass():
    class Lenient:
        model_name = "lenient"

        async def review(self, context, message):
            return {"pass": True, "score": 0.5, "summary": "meh", "issues": []}

    v = await review_message(Lenient(), {"owner": "alice", "name": "L", "instructions": "x"}, "bob", "t", "EMEA ok", "r", [])
    assert v["pass"] is False and v["reviewer"] == "lenient"
