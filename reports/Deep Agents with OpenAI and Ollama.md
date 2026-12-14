# Build Vibe on Deep Agents, judged by Terra

**Yes: you can build a Vibe-style internal app platform with persistent agents on LangChain Deep Agents, using gpt-6-luna as the worker and gpt-6.1-terra as the judge. And yes, the "Building persistent agents" post is a Deep Agents design.** The December 8, 2026 post splits a persistent agent into a *harness* (Deep Agents), a *runtime* (LangSmith Agent Server), an *environment* (sandboxes, connections, filesystems) and a *bundle* that packages all three (LangSmith Managed Agents) ([LangChain blog](https://www.langchain.com/blog/building-persistent-agents)). Its reference build, langchain-samples/Persistent-Agent, already ships the heartbeat, dreaming, per-user memory and MCP-tool modules a Vibe platform needs ([Persistent-Agent repo](https://github.com/langchain-samples/Persistent-Agent)). Both OpenAI model IDs are real API models. **gpt-6-luna** costs $0.10 input / $0.50 output per million tokens ([OpenAI model page](https://developers.openai.com/api/docs/models/gpt-6-luna)) and **gpt-6.1-terra** costs $1 / $5 ([OpenAI model page](https://developers.openai.com/api/docs/models/gpt-6.1-terra)). Both have a 1.05M-token context, and both drop straight into `create_deep_agent` and `RubricMiddleware`. **qwen4:35b-a3b is an official Ollama tag that lists tool calling, and it can run as a subagent through `ChatOllama` with an explicit `num_ctx`** ([Ollama library](https://ollama.com/library/qwen4)). Treat it as a private or offline worker, though, not the multi-tenant orchestrator. It is nine days old, has no Deep Agents eval score, and scores 21.2 on Terminal-Bench 4.1 ([HF model card](https://huggingface.co/Qwen/Qwen4-35B-A3B)). Three judge risks need managing. Luna and Terra come from the same GPT-6 family. LangChain's own quickstart and openevals use **gpt-6.1-sol**, not Terra, as the judge. And openevals moved off Luna after it gave wrong verdicts ([openevals PR #284](https://github.com/langchain-ai/openevals/pull/284)). So run a calibration bake-off (Terra vs Sol vs a cross-vendor judge vs human labels) before any gate blocks a publish. The recommended path: prototype on `langgraph dev` with the Persistent-Agent pattern, run production on Agent Server, and build the platform glue yourself (platform MCP server, inbox, outbox, judge service, UI).

## The December 8 post is a Deep Agents blueprint, and Persistent-Agent is its reference build

Your reading of the post is correct. LangChain calls persistent agents a new category with four traits: goal-oriented, always-on, improving over time, and multiplayer/multi-surface. It explains the stack with a hospital analogy. **Deep Agents is "the doctor"** that manages context, Agent Server runs "hospital operations" (APIs, schedules, queues, durable execution, streaming), and sandboxes and connections are the equipment ([LangChain blog](https://www.langchain.com/blog/building-persistent-agents)). The harness features the post lists are Deep Agents features: summarization near the context limit, offloading large tool results to the filesystem, skills with tool search, middleware for deterministic guardrails, async subagents, file-based memory scoped to user, agent and org, and a tool that lets the agent schedule its own runs ([LangChain blog](https://www.langchain.com/blog/building-persistent-agents)). The runtime half covers background runs, a cron API, run priority, the double-texting strategies (reject, enqueue, interrupt, rollback, steer), interrupts that hold no compute while paused, rejoinable streams, and a kill switch ([LangChain blog](https://www.langchain.com/blog/building-persistent-agents)). One small inconsistency: the double-texting docs list only four strategies, and "steer" appears only in the blog and a late-November changelog entry, so verify it on your runtime version ([Double texting docs](https://docs.langchain.com/langsmith/double-texting)).

**Persistent-Agent is the template to copy.** It is an MIT-licensed Slack assistant on Managed Deep Agents. Its modules include `agent.py`, `heartbeat.py` (hourly goal checks), `dreaming.py` (nightly memory consolidation), `memory.py`, `identity.py`, `channels/slack.py` and `tools/mcp.py`, which loads LangSmith Tool Gateway kits from `TOOLS_MCP_URL`. Playbooks are skills whose description starts with "Playbook:" ([Persistent-Agent repo](https://github.com/langchain-samples/Persistent-Agent)). One deployment serves everyone, but memory, schedules, goals and connections are kept per person, and personal memory does not load in shared channels ([Persistent-Agent repo](https://github.com/langchain-samples/Persistent-Agent)). Its `AGENT_MODEL` options are `anthropic:claude-opus-5-5` (the default), `openai:gpt-6.1-sol` or the LLM Gateway, so your swap is `AGENT_MODEL=openai:gpt-6-luna`. It requires a LangSmith Plus or Enterprise plan ([Persistent-Agent repo](https://github.com/langchain-samples/Persistent-Agent)). Its safety rules are worth inheriting as-is: bookings, purchases, sends and deletes need explicit confirmation, notes and tool results are treated as data rather than instructions, and secrets never go in memory.

What the template does not give you is the Vibe half. Uber's Vibe is a single platform MCP server that is "the web server, the MCP router, the skill host, the test harness." It runs a Spec → Build → Check → Browser → Publish → Share pipeline with 11 staging slots per app and versioned rollback. **"A Vibe app holds no credential for company data"**: every call carries the viewer's identity through an MCP gateway ([Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)). The table below maps each Vibe layer to the LangChain component that covers it and to what you still build.

| Vibe platform layer | LangChain component | What you still build |
|---|---|---|
| Enterprise data via MCP | `langchain.mcp.MCPAdapter` (bare/Agent Server) or Tool Gateway kits (Managed Agents) | MCP gateway with tools disabled by default, per-user OAuth, audit |
| Agent skills | `skills=[...]` directories (Agent Skills standard), skill-gated tools | Your skill library: spec, schema, frontend, access, verify, publish |
| Build sandbox and staging | Sandbox backends (LangSmith, E2B, Modal, Daytona and others) | App hosting, staging slots, versioning, rollback |
| Always-on agents | Agent Server crons, background runs, async subagents; template's heartbeat/dreaming | Inbox/outbox tables, idempotent side-effect tools |
| Memory | `CompositeBackend` + `StoreBackend` namespaces, `memory=[AGENTS.md]` | Memory-review gate, retention policy |
| Evaluation | `RubricMiddleware`, openevals/agentevals, LangSmith datasets | Judge service, calibration set, gate policy |
| UI | `useStream` (@langchain/react 2.0) | Builder, agent card, inbox, feed, console screens |

## gpt-6-luna builds and gpt-6.1-terra judges, with three API constraints

The model notes conflict on provenance, so it is worth being explicit. The Deep Agents research note had gpt-6-luna and gpt-6.1-terra details only from OpenRouter, eesel and an OpenAI X post, and it reported a Sep 22 vs Sep 23 release-date conflict ([OpenRouter](https://openrouter.ai/openai/gpt-6-luna); [eesel](https://www.eesel.ai/blog/gpt-6-luna)). The OpenAI-models note cites **OpenAI's own model pages, pricing page and developer-forum announcement**, so this report uses those figures. Luna was announced September 22, 2026 alongside GPT-6 Sol ([OpenAI Developer Community](https://community.openai.com/t/announcing-gpt-6-sol-and-gpt-6-luna/1399925)). Terra followed on October 26, 2026 ([OpenAI Developer Community](https://community.openai.com/t/gpt-6-1-terra-delivering-fast-and-capable-computer-use-at-a-lower-price/1409900)). The later Google Cloud date of November most likely reflects that partner's rollout, not OpenAI's launch.

| | gpt-6-luna (worker/builder) | gpt-6.1-terra (judge) |
|---|---|---|
| Positioning | Cheapest GPT-6 tier, "focused, high-volume tasks" | Fast mid-tier for computer use, vision, writing |
| Price per 1M (in / cached / out) | $0.10 / $0.01 / $0.50 | $1 / $0.05 / $5 |
| Context / max output | 1.05M (922K input) / 128K | 1.05M (922K input) / 128K |
| Long-context surcharge (>272K input) | 2x input, 1.5x output | $2 / $0.10 / $7.50 |
| Tool-calling constraint | On Chat Completions, only at `reasoning_effort="none"` | **Requires the Responses API** |
| Default rate limit, Build tier | 5,000 RPM / 2M TPM | 5,000 RPM / 1M TPM |

Sources: [gpt-6-luna page](https://developers.openai.com/api/docs/models/gpt-6-luna), [gpt-6.1-terra page](https://developers.openai.com/api/docs/models/gpt-6.1-terra), [OpenAI pricing](https://developers.openai.com/api/docs/pricing).

The tool-calling rows are the most important wiring detail. Deep Agents resolves `openai:` strings with a built-in profile that sets `use_responses_api=True` ([Deep Agents models](https://docs.langchain.com/oss/python/deepagents/models)). **langchain-openai ≥1.6.3 routes GPT-6 models to the Responses API whenever tools are bound**, and ≥1.8.8 fixes strict-mode handling that otherwise yields invented values for optional parameters ([ChatOpenAI docs](https://docs.langchain.com/oss/python/integrations/chat/openai)). So stay on the Responses API. Pin `langchain-openai>=1.8.8`, and avoid putting a Chat-Completions-only gateway (LiteLLM or vLLM-style proxies) in front of OpenAI unless you set `use_responses_api=False` and accept Luna's no-reasoning tool calls ([deepagents #3973](https://github.com/langchain-ai/deepagents/issues/3973)). Two smaller gaps remain. LangChain's docs list only low/medium/high for `reasoning_effort`, while OpenAI also offers none, xhigh and max, so test whether the extra values pass through. And a third-party report found empty LangChain model profiles for a GPT-6 model, which matters because summarization triggers off the profile's `max_input_tokens` ([Towards AI](https://pub.towardsai.net/gpt-6-1-sol-shipped-most-ai-frameworks-still-dont-know-it-3079630cbe57?gi=377d6e2069e7)).

There is a capability caveat on the builder choice too. Luna is the smallest tier. The Deep Agents Code CLI did switch its OpenAI Auto pick to gpt-6-luna ([deepagents PR #6821](https://github.com/langchain-ai/deepagents/pull/6821)). But no GPT-6 model appears in the Deep Agents eval table, which still lists gpt-5.5 at 80% and calls passing "necessary but not sufficient" ([Deep Agents models](https://docs.langchain.com/oss/python/deepagents/models)). Keep the runtime model-switch middleware wired in (`@wrap_model_call` plus `request.override(model=...)`) so hard builds can escalate to a larger tier if Luna's first-pass publish rate disappoints. Data handling is a separate issue. The Responses API keeps application state for 30 days by default, so ZDR tenants need `store=False` plus `include=["reasoning.encrypted_content"]` ([Deep Agents models](https://docs.langchain.com/oss/python/deepagents/models)). **Batch, Files and OpenAI's hosted Evals are not ZDR-eligible** ([OpenAI: Your data](https://developers.openai.com/api/docs/guides/your-data)). Finally, Deep Agents adds automatic prompt-caching middleware only for Anthropic and Bedrock models ([Overview](https://docs.langchain.com/oss/python/deepagents/overview)). Luna's cached input is a tenth of its normal price, so keep the system prompt, skills index and tool list byte-stable at the front of each request.

The main agent below combines documented APIs. It uses Luna as the model, Postgres for thread checkpoints and long-term store, per-user memory, org-scoped read-only skills, opt-in planning and human approval on publish and send. It has not been tested.

```python
# UNTESTED sketch: deepagents>=0.7.49,<0.8; langchain-openai>=1.8.8; Python>=3.11
from dataclasses import dataclass
from langchain.chat_models import init_chat_model
from langchain.agents.middleware import TodoListMiddleware       # planning is opt-in since v0.7
from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend, StateBackend, StoreBackend  # import path: verify
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.store.postgres import PostgresStore

@dataclass
class Ctx:
    user_id: str
    org_id: str

luna = init_chat_model("openai:gpt-6-luna", use_responses_api=True, reasoning_effort="medium")

def build_agent(tools, checkpointer=None, store=None):
    return create_deep_agent(
        model=luna,
        tools=tools,
        system_prompt=open("instructions.md").read(),
        middleware=[TodoListMiddleware()],
        skills=["/skills/"],                       # a directory OF skill dirs
        memory=["/memories/AGENTS.md"],            # always injected; agent edits via edit_file
        backend=CompositeBackend(
            default=StateBackend(),                # thread-scoped scratch files
            routes={
                "/memories/": StoreBackend(namespace=lambda rt: ("user", rt.context.user_id)),
                "/skills/":   StoreBackend(namespace=lambda rt: ("org", rt.context.org_id)),
            },
        ),
        # also add FilesystemPermission(operations=["write"], paths=["/skills/**"], mode="deny")
        interrupt_on={"publish_app": True, "send_message": {"allowed_decisions": ["approve", "edit", "reject"]}},
        context_schema=Ctx,
        checkpointer=checkpointer, store=store,   # omit both on Agent Server: it injects them
    )

DB = "postgresql://..."
with PostgresSaver.from_conn_string(DB) as cp, PostgresStore.from_conn_string(DB) as store:
    cp.setup(); store.setup()
    agent = build_agent(tools=[], checkpointer=cp, store=store)
    agent.invoke({"messages": [{"role": "user", "content": "Build a dashboard of open P1 incidents"}]},
                 config={"configurable": {"thread_id": "app-123:builder"}},
                 context=Ctx(user_id="u42", org_id="acme"))
```

Several details in that sketch are load-bearing. On Agent Server, the namespace should come from the authenticated caller, `(rt.server_info.assistant_id, rt.server_info.user.identity)`, which is what the production docs recommend. `rt.server_info.user` is populated only under Agent Server auth, so a bare FastAPI deployment has to namespace by `rt.context.user_id` instead ([Backends](https://docs.langchain.com/oss/python/deepagents/backends); [Going to production](https://docs.langchain.com/oss/python/deepagents/going-to-production)). `interrupt_on` requires a checkpointer, and approval resumes with `Command(resume={"decisions": [...]})` on the same `thread_id` ([HITL](https://docs.langchain.com/oss/python/deepagents/human-in-the-loop)). Checkpoints have no built-in pruning, so schedule your own cleanup ([LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence)). The `PostgresStore` pairing with deepagents comes from community guides rather than official deepagents docs ([gist](https://gist.github.com/donbr/780c6c342a14b151011af8e83b8f48a6)).

Enterprise data arrives as ordinary LangChain tools. **As of langchain 1.4.0, `langchain.mcp.MCPAdapter` (beta) supersedes the separate `langchain-mcp-adapters` package.** It accepts a streamable-HTTP URL, a stdio script, or an `{"mcpServers": {...}}` config for several servers ([LangChain MCP](https://docs.langchain.com/oss/python/langchain/mcp)).

```python
# UNTESTED sketch: pip install "langchain[mcp]>=1.4.0"
from langchain.mcp import MCPAdapter

MCP = {"mcpServers": {
    "enterprise": {"url": "https://mcp-gateway.internal/mcp"},   # your gateway: user-identity passthrough
    "vibe":       {"url": "https://vibe-platform.internal/mcp"}, # create_app, stage, publish, rollback, set_trigger...
}}

async def make_agent():
    async with MCPAdapter(MCP) as adapter:
        tools = await adapter.list_tools()
        return build_agent(tools)   # for big catalogs: skill-gated tools or defer_loading + ProviderToolSearchMiddleware
```

Keep Uber's rule that apps and agents hold no data credentials. The sandbox docs say "never put secrets inside a sandbox" and recommend host-side tools or an auth proxy instead ([Sandboxes](https://docs.langchain.com/oss/python/deepagents/sandboxes)). Per-user OAuth belongs in your gateway or in Tool Gateway. LangChain's MCP auth subpage was not reviewed for this report, so check how headers and tokens flow before relying on adapter-level OAuth.

## qwen4:35b-a3b works, but as a private subagent rather than the platform's brain

**The short answer is yes, with limits.** `qwen4:35b-a3b` is an official Ollama tag, and `qwen4:latest` points to the same model. It is Apache 2.0 and lists vision, tools and thinking as capabilities ([Ollama library](https://ollama.com/library/qwen4)). It is a sparse MoE with 35B parameters, about 3B active per token, and a native 1,048,576-token context ([HF model card](https://huggingface.co/Qwen/Qwen4-35B-A3B)). Here the notes conflict again. The Deep Agents note saw the Ollama page only in search results and could not confirm tool support. The Ollama-focused note fetched the library page and found "tools" listed, so the fetched source wins. The pull reportedly needs **Ollama 0.40.21 or later** and `zstd` installed ([ComputingForGeeks](https://computingforgeeks.com/run-qwen4-35b-a3b-locally/)). Sources also disagree on its thinking levels. The Ollama page and model card list four (xhigh, high, low, off), while one blog lists six, so stick to the four from the primary sources ([HF model card](https://huggingface.co/Qwen/Qwen4-35B-A3B); [Atomic Agent](https://atomicagent.io/blog/qwen-4-35b-a3b-ollama/)).

The evidence argues against making it the orchestrator. Artificial Analysis gives it an Intelligence Index of 25, first among small open-weight models. But it also measured **about 205K output tokens per task against an 88.4K median, and 28.5 seconds to the first answer token** ([Artificial Analysis](https://artificialanalysis.ai/models/qwen4-35b-a3b)). The official Terminal-Bench 4.1 score is 21.2 ([HF model card](https://huggingface.co/Qwen/Qwen4-35B-A3B)). Tool-calling results are respectable, about 0.86–0.87 on BFCL v3 AST even at 4-bit, but those numbers are vendor-run ([Unsloth](https://unsloth.ai/docs/models/qwen4)). Deep Agents has a history of local-model failures. A Gemma 4 model on Ollama lost its reasoning output when a large base prompt was combined with the `write_todos` schema, and that issue was closed without a fix ([deepagents #2445](https://github.com/langchain-ai/deepagents/issues/2445)). Earlier Qwen MoEs on Ollama produced malformed tool calls ([zeroclaw #3079](https://github.com/zeroclaw-labs/zeroclaw/issues/3079)). There are no public reports yet of qwen4 under Deep Agents. So give it bounded, well-specified work: querying sensitive enterprise data that must not leave your network, summarizing, extraction, and acting as an offline fallback. Keep Luna on long-horizon builds.

Context length is the first trap. Ollama's default context depends on VRAM (4K below 24 GiB, 32K at 24–48 GiB), and the docs say agents need "at least 64000 tokens" ([Ollama context length](https://docs.ollama.com/context-length)). On a 24 GB RTX 4090, the default settings split the model across CPU and GPU at about 21 tok/s. **Setting 32K context with MTP draft 0 keeps it fully on the GPU at about 138–146 tok/s** ([ComputingForGeeks](https://computingforgeeks.com/run-qwen4-35b-a3b-locally/)). In practice, 64K or more needs a 32 GB+ GPU or a Mac with 48–64 GB. The second trap is summarization. Deep Agents compacts at 85% of the model profile's `max_input_tokens`, and falls back to a 170K-token trigger when the profile lacks one ([Context engineering](https://docs.langchain.com/oss/python/deepagents/context-engineering)). Neither number fits a local `num_ctx` of 32–64K, and `ChatOllama` reports no token usage ([ChatOllama docs](https://docs.langchain.com/oss/python/integrations/chat/ollama)). So set the trigger explicitly below `num_ctx`. Use `ChatOllama` against the native `/api/chat`, not `ChatOpenAI(base_url=...)` against Ollama's OpenAI-compatible endpoint. One user reported that endpoint silently ignoring `num_ctx` and `think` ([TradingAgents #169](https://github.com/ralphgrewe/TradingAgents/issues/169)).

```python
# UNTESTED sketch: langchain-ollama>=1.2.0, Ollama>=0.40.21 on a reachable GPU host
from langchain_ollama import ChatOllama
from langchain.agents.middleware import SummarizationMiddleware, LLMToolSelectorMiddleware

qwen = ChatOllama(
    model="qwen4:35b-a3b",              # or pin "qwen4:35b-a3b-q4_K_M"
    base_url="http://gpu-01.internal:11434",
    num_ctx=65536,                      # never rely on Ollama's VRAM-based default
    reasoning=True,                     # reasoning returned in additional_kwargs["reasoning_content"]
    temperature=1.0, top_p=0.95, top_k=20,   # model-card thinking-mode sampling
    keep_alive="30m",
)

private_data_analyst = {
    "name": "private-data-analyst",
    "description": "Queries HR/finance MCP tools that must stay on-prem and returns a short factual summary.",
    "system_prompt": "Use only the provided tools. Validate argument types. Return <=300 words.",
    "tools": hr_finance_tools,          # a narrow tool subset: fewer schemas per call
    "model": qwen,
    "middleware": [                     # verify these compose with the built-in subagent stack
        SummarizationMiddleware(model=qwen, trigger=("tokens", 48_000), keep=("messages", 20)),
        LLMToolSelectorMiddleware(max_tools=8),
    ],
}
agent = create_deep_agent(model=luna, subagents=[private_data_analyst], ...)
```

Each subagent accepts its own `model` and defaults to the parent's ([Subagents](https://docs.langchain.com/oss/python/deepagents/subagents)). The docs warn that `ChatOllama` can return tool arguments with the wrong type, such as `'123'` for an int, so validate inside your tools ([ChatOllama docs](https://docs.langchain.com/oss/python/integrations/chat/ollama)). `ModelFallbackMiddleware` fires only on exceptions such as timeouts or connection errors, not on poor answers ([Built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)). It suits outage fallback (Luna to Qwen, or the reverse), but quality-based escalation has to come from your judge or a custom router. Whether it accepts a model instance rather than a string is unconfirmed. For production concurrency, Ollama is a developer and single-tenant runtime. The model card names SGLang, vLLM and TokenSpeed as supported servers, and vLLM has `qwen4` tool-call and reasoning parsers ([HF model card](https://huggingface.co/Qwen/Qwen4-35B-A3B); [ComputingForGeeks](https://computingforgeeks.com/run-qwen4-35b-a3b-locally/)). The hosted `qwen4-35b-a3b` on Alibaba Model Studio costs $0.06 / $0.36 per million tokens ([Alibaba Cloud](https://www.alibabacloud.com/help/en/model-studio/qwen4-35b-a3b)). If you choose Managed Agents, the Ollama endpoint must be reachable from LangSmith's runtime, and a laptop Ollama is not.

## Five evaluation gates move onto RubricMiddleware, openevals and LangSmith

**gpt-6.1-terra replaces Fable 5.2 as the evaluator at roughly one-eighth the price.** A publish-gate call with 20K input and 1K output tokens costs about $0.025 on Terra, against about $0.20 at Fable's $8 / $40 list price ([OpenAI pricing](https://developers.openai.com/api/docs/pricing); [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing)). That is our arithmetic, and reasoning tokens bill as output, so high-effort judging costs more. At 1,000 gated publishes a day, that is about $25 a day before reasoning tokens, and the same calls on gpt-6.1-sol would be about $50. Terra also suits browser-evidence grading, because OpenAI positions it for visual reasoning and computer use ([OpenAI Developer Community](https://community.openai.com/t/gpt-6-1-terra-delivering-fast-and-capable-computer-use-at-a-lower-price/1409900)). Two operational limits apply. Terra's default Build-tier limit is only 1M TPM, so a busy judge service needs a higher usage tier. And OpenAI shut down its hosted Evals graders on November 30, 2026, so judging has to live in openevals and LangSmith, not OpenAI's platform ([OpenAI graders guide](https://developers.openai.com/api/docs/guides/graders)).

The key design distinction is **in-loop revision versus independent gate**. `RubricMiddleware` (out of beta since 0.7.33) runs a separate grader model against a `rubric` string passed in the invoke input. On `needs_revision` it injects feedback as a human message and reruns the agent, up to `max_iterations` (default 3). It can be given evidence-gathering `tools`, and it emits `rubric_evaluation_start/end` stream events ([Grading rubrics](https://docs.langchain.com/oss/python/deepagents/rubric); [CHANGELOG](https://github.com/langchain-ai/deepagents/blob/main/libs/deepagents/CHANGELOG.md)). That makes it a quality loop *inside* the builder. It is not an independent gate, because its feedback flows back into the builder's context. Publish, outbox and memory gates should therefore be separate graphs or services that see only an evidence packet, never the builder's reasoning. Note also that the rubric docs suggest a grader smaller or cheaper than the worker. Your setup inverts that: Terra costs ten times Luna. For in-loop use, that argues for running cheap deterministic checks first and calling Terra only on substantive iterations.

| Gate (from the earlier design) | Mechanism | Terra's role | Blocking? |
|---|---|---|---|
| Spec gate | openevals `create_llm_as_judge` on `spec.md` + user prompt, `output_schema` verdict | Completeness, ambiguity, inaccessible data sources, unowned write capabilities | Advisory until calibrated |
| Build self-check | `RubricMiddleware(model=terra)` inside the builder, rubric = spec checklist | Revise-before-return, with a browser-check tool for evidence | No (in-loop) |
| Pre-publish gate | Separate `publish_gate` graph on Agent Server, called by the platform MCP `publish_app` tool | Grades screenshots, console logs, diff and ACL config against `spec.md` | Yes for shared (3+), write-capable, or graduated apps |
| Run and outbox grading | LangSmith online evaluators (sampled runs); inline judge before external or broad sends | Goal progress, tool appropriateness, "should it have stayed quiet" | Inline only for external or broad messages |
| Memory-dreaming review | Dreaming cron writes `/memories_next/`; judge diffs it against `/memories/` before the swap | Lost facts, contradictions, secrets, instruction-shaped text | Yes |
| Regression evals | LangSmith datasets from production failures + `client.evaluate`; trajectory judge | Replayed on every model, skill or prompt change | Yes for upgrades |

The memory row needs extra work. Deep Agents memory is plain files with **last-write-wins concurrency**, and the docs flag shared writable memory as a prompt-injection vector ([Memory](https://docs.langchain.com/oss/python/deepagents/long-term-memory)). Nothing in the harness gives you a write-to-new-store-then-swap step, so build it. The dreaming agent writes to a staging path, Terra reviews the diff, and only an approved diff is promoted.

```python
# UNTESTED sketch: in-loop rubric + independent publish gate on gpt-6.1-terra
from typing_extensions import TypedDict
from deepagents import RubricMiddleware
from openevals.llm import create_llm_as_judge

terra = init_chat_model("openai:gpt-6.1-terra", use_responses_api=True,  # tool calling needs Responses
                        reasoning_effort="medium")

builder = create_deep_agent(
    model=luna, tools=vibe_tools,
    middleware=[TodoListMiddleware(),
                RubricMiddleware(model=terra, max_iterations=3, tools=[run_browser_check])],
)
builder.invoke({"messages": [...], "rubric": spec_checklist_md},
               config={"configurable": {"thread_id": "app-123:builder"}})

class Verdict(TypedDict):
    decision: str              # "pass" | "fail" | "needs_human"
    criteria: list[dict]       # [{"criterion", "met": bool, "evidence_quote"}]

PUBLISH_PROMPT = """You grade an internal app before publish. You see ONLY evidence, never the builder's reasoning.
<spec>{inputs}</spec>
<evidence>{outputs}</evidence>
For each spec criterion, quote the evidence that proves or disproves it."""

publish_judge = create_llm_as_judge(prompt=PUBLISH_PROMPT, judge=terra,
                                    output_schema=Verdict, feedback_key="publish_gate")
verdict = publish_judge(inputs=spec_md, outputs=evidence_packet)  # screenshots, console logs, diff, ACLs
```

Regression and trajectory grading use the same judge. LangSmith's quickstart pattern is `client.evaluate(target, data=..., evaluators=[...], max_concurrency=2)` ([LangSmith evaluation quickstart](https://docs.langchain.com/langsmith/evaluation-quickstart)), and openevals documents `create_trajectory_llm_as_judge` with `TRAJECTORY_ACCURACY_PROMPT` for grading agent message trajectories ([openevals README](https://raw.githubusercontent.com/langchain-ai/openevals/main/README.md)). Pass the judge as a configured instance (`judge=terra`) rather than the string `"openai:gpt-6.1-terra"`. That pins the Responses API and the reasoning effort instead of relying on the default resolution outside Deep Agents.

### The judge choice needs a bake-off, not faith

Three findings argue for caution. First, **LangChain's own evidence points to Sol, not Terra**. The LangSmith quickstart pairs gpt-6-luna as the app with `openai:gpt-6.1-sol` as the judge ([LangSmith evaluation quickstart](https://docs.langchain.com/langsmith/evaluation-quickstart)). openevals moved its judge-dependent tests from Luna to gpt-6.1-sol after Luna rated harmless text as toxic and missed a visible research step, and Terra was never tested ([openevals PR #284](https://github.com/langchain-ai/openevals/pull/284)). Second, **Luna and Terra are the same GPT-6 family**. Self-preference has been measured in GPT-4 and linked to judges favoring low-perplexity, familiar text ([arXiv 2410.21819](https://arxiv.org/pdf/2410.21819)). Rubric judges can be more than 50% more likely to wrongly pass a failed criterion when the output is their own ([arXiv 2604.06996](https://arxiv.org/abs/2604.06996)). The counter-evidence is real: in one blind narrative study, apparent self-preference disappeared once quality was controlled ([arXiv 2608.18091](https://arxiv.org/html/2608.18091)), and the sign of the bias varies by judge ([arXiv 2604.22891](https://arxiv.org/html/2604.22891v4)). These studies were read only as summaries, and none tests the GPT-6 family. Third, the only claims of Terra's quality come from OpenAI, and one forum user reports it picks the wrong tool more often than Sol ([OpenAI Developer Community](https://community.openai.com/t/gpt-6-1-terra-delivering-fast-and-capable-computer-use-at-a-lower-price/1409900)).

Run the bake-off in Phase 0. Hand-label 50–100 specs, publishes and agent runs that include deliberately broken ones. Score them with Terra, gpt-6.1-sol, and one non-OpenAI judge, all using identical rubrics and blind evidence packets. Measure agreement with the human labels, false-pass rates on the planted failures, and whether scores keep the expected quality ordering. That ordering check is part of OpenAI's own grader guidance, alongside few-shot examples of excellent, fair and poor answers ([OpenAI graders guide](https://developers.openai.com/api/docs/guides/graders)). If Terra matches Sol within your tolerance, keep it, since it is half the price. If its false-pass rate is high on Luna-built artifacts specifically, that is family bias, and you should add a cross-vendor spot-check on blocking gates. In every case, run deterministic checks (tests, static analysis, policy rules) before the judge, and keep production deploys and destructive actions behind a human.

## Pick the runtime tier by who owns scheduling and licensing

The harness is the same at every tier. The tiers differ in who provides threads, queues, crons, auth and the store, and in what you pay for. The table summarizes the trade.

| Tier | You get | You build | Licensing and cost |
|---|---|---|---|
| **Bare library** (`create_deep_agent` + PostgresSaver/Store) | Durable threads, HITL, subagents, memory files | Scheduler (Celery, Temporal, APScheduler), queue with one run per thread, auth, double-texting, webhooks. **No async-subagent notifications** | deepagents is **MIT**. Infrastructure and model tokens only |
| **Agent Server** (`langgraph build` image, Postgres + Redis; or LangSmith Cloud) | Assistants, threads, runs, background runs, crons, double-texting, run priority, injected checkpointer/store, async-subagent wake-ups | Auth (**API auth is off by default**), platform glue, UI | `langgraph dev` is free for development. Self-hosted needs `LANGGRAPH_CLOUD_LICENSE_KEY` and egress to `beacon.langchain.com` unless air-gapped. Self-hosted LangSmith is an Enterprise add-on |
| **LangSmith Managed Agents** (beta; `define_deep_agent`, `mda deploy`) | Above plus managed memory, Tool Gateway, channels (Slack), schedules, per-thread sandboxes, identity | Platform glue, UI | LangSmith Cloud, BYOC or self-hosted v0.18+. The template needs Plus/Enterprise. Pricing was not found |

Sources: [Agent Server](https://docs.langchain.com/langsmith/agent-server), [Standalone server](https://docs.langchain.com/langsmith/deploy-standalone-server), [Self-hosted](https://docs.langchain.com/langsmith/self-hosted), [Managed Agents migrate](https://docs.langchain.com/langsmith/python/managed-agents-migrate), [PyPI](https://pypi.org/project/deepagents/).

**Recommendation: build on Agent Server, and borrow Managed Agents' structure without depending on it.** Agent Server enforces "at most 1 run … for a given thread at one time". That is exactly the single-worker-per-agent inbox rule always-on agents need, and it supplies the cron API that heartbeat and dreaming jobs use ([Agent Server](https://docs.langchain.com/langsmith/agent-server)). Managed Agents is attractive, because Tool Gateway's "neither the model nor sandboxed code ever sees raw secrets" model matches Vibe's no-credential rule ([LangChain blog](https://www.langchain.com/blog/building-persistent-agents)). But it is beta and unpriced, and its migration path drops `state_schema` and clears `permissions` once a sandbox is declared ([Managed Agents migrate](https://docs.langchain.com/langsmith/python/managed-agents-migrate)). Pilot it with the Persistent-Agent template for the Slack-assistant use case, and keep app-building graphs on Agent Server where you own the store. Only the bare library avoids the license key, but you would rebuild most of the runtime the post describes.

On Agent Server, the always-on pieces are a `langgraph.json` with several graphs plus cron registrations. Crons run in UTC, and forgotten crons are a documented cost leak ([Cron jobs](https://docs.langchain.com/langsmith/cron-jobs)).

```python
# UNTESTED sketch. langgraph.json:
# {"dependencies": ["."], "env": ".env",
#  "graphs": {"vibe_agent": "./agent.py:agent", "dreaming": "./dreaming.py:agent",
#             "publish_gate": "./gates.py:publish_gate"}}
from langgraph_sdk import get_client
client = get_client(url="https://agents.internal")

# heartbeat on the agent's own thread (state persists between runs)
await client.crons.create_for_thread(thread_id, assistant_id="vibe_agent", schedule="0 * * * *",
    input={"messages": [{"role": "user", "content": "Heartbeat: check goals and inbox."}]})
# nightly dreaming: a new thread each run; lookback must equal the interval
await client.crons.create(assistant_id="dreaming", schedule="0 2 * * *",
    input={"messages": [{"role": "user", "content": "Consolidate last 24h into /memories_next/"}]})
```

For long jobs, `AsyncSubAgent` specs (matching a `graph_id` in `langgraph.json`) return a task ID immediately. With `notify_parent` or webhooks, they wake the idle supervisor when done, but only on Agent Server and only as beta features in 0.7.26–0.7.39. Each active run uses a worker slot, so size `N_JOBS_PER_WORKER` accordingly ([Async subagents](https://docs.langchain.com/oss/python/deepagents/async-subagents)).

### The UI streams from Agent Server through useStream

Both `deep-agents-ui` and `agent-chat-ui` are archived. The chat UI's passthrough proxy "does not authenticate callers," so do not fork either ([deep-agents-ui](https://github.com/langchain-ai/deep-agents-ui); [agent-chat-ui](https://github.com/langchain-ai/agent-chat-ui)). Build the five screens (builder, agent card, inbox, feed, console) in your own React app on `useStream` from `@langchain/react` 2.0. It exposes `messages`, `subagents` and `values`, keeps runs going server-side after a disconnect, and reconnects up to five times ([Frontend overview](https://docs.langchain.com/oss/python/deepagents/frontend/overview); [Going to production](https://docs.langchain.com/oss/python/deepagents/going-to-production)).

```tsx
// UNTESTED sketch: @langchain/react 2.0 against Agent Server behind your SSO proxy
import { useStream } from "@langchain/react";

export function BuilderPane({ threadId }: { threadId: string }) {
  const stream = useStream({ apiUrl: "https://agents.internal", assistantId: "vibe_agent", threadId });
  return (
    <>
      {stream.messages.map((m) => <MessageView key={m.id} message={m} />)}
      <SubagentPanel subagents={stream.subagents} />           {/* per-subagent progress */}
      <RubricCard values={stream.values} />                    {/* surface rubric/gate verdicts */}
      <Composer onSend={(text) => stream.submit({ messages: [{ type: "human", content: text }] })} />
    </>
  );
}
```

The inbox screen lists threads paused on `interrupt_on` tools, which surface as `__interrupt__` in streamed updates ([Streaming](https://docs.langchain.com/oss/python/deepagents/streaming)). It resumes them with approve, edit, reject or respond decisions. Before an approved action runs after a long pause, re-read external state and permissions. Agent Server's API auth is off by default, so put SSO-backed custom auth in front of it before any end user connects ([Standalone server](https://docs.langchain.com/langsmith/deploy-standalone-server)).

### v0.7 breaking changes to pin against

The current release is **deepagents 0.7.49** (Dec 10, 2026, "4 - Beta") ([PyPI](https://pypi.org/project/deepagents/)). The 0.7.0 release (July 29, 2026) made several changes code written against older docs will hit ([CHANGELOG](https://github.com/langchain-ai/deepagents/blob/main/libs/deepagents/CHANGELOG.md)):

- The `write_todos` planner is no longer included by default.
- `BASE_AGENT_PROMPT` is deprecated and will be removed in 0.9.0.
- Filesystem and LocalShell backends default to `virtual_mode=True`.
- **A recursive `delete` tool is exposed by default.** Deny it with permissions on anything that matters.
- `write_file` now overwrites.
- Backend factories are gone, so `StoreBackend` needs an explicit `namespace`.
- `files_update` is removed.
- `SummarizationMiddleware(history_path_prefix=)` raises a TypeError.

The Dec 11–12 partner-package releases pin `deepagents<0.8.0` ([Releases](https://github.com/langchain-ai/deepagents/releases)), so pin `deepagents>=0.7.49,<0.8`, `langchain-openai>=1.8.8` and `langchain[mcp]>=1.4.0`. Expect churn in the beta surfaces you will lean on: async-subagent notifications, forks, `MCPAdapter` and Managed Agents. The base input prompt also shrank from about 6K to about 2K tokens in v0.7 ([Deep Agents v0.7 blog](https://www.langchain.com/blog/deep-agents-v0-7)), which helps the local Qwen path most. Finally, filesystem permissions do not apply inside sandbox backends, so sandbox egress policy is your real boundary there ([Backends](https://docs.langchain.com/oss/python/deepagents/backends)).

## Ship apps first, then agents, with Terra's calibration as the release gate

The durations are planning estimates for a three-to-five-engineer platform team that already has SSO. They are not sourced figures.

| Phase | Scope on the LangChain stack | Model and judge work | Exit criterion |
|---|---|---|---|
| **0. Substrate and qualification (wk 0–6)** | MCP gateway (tools off by default, user passthrough, audit). Agent Server on `langgraph dev`, then a licensed or Cloud deployment. LangSmith tracing. Pins set | Run the Deep Agents eval suite on gpt-6-luna and qwen4. **Judge bake-off: Terra vs Sol vs cross-vendor on 50–100 labelled items** | Known judge agreement and false-pass rates. Luna and Qwen pass-rates known |
| **1. Vibe-lite (wk 6–14)** | Platform MCP server (create, stage, publish, rollback). Skills library in `/skills/`. Sandbox backend for builds. Staging slots. Builder + Console on `useStream` | Builder on Luna with `RubricMiddleware(terra)`. Spec gate advisory. Publish gate blocking for shared or write apps | Most pilot apps pass the browser check on first publish. Zero credential-bearing apps |
| **2. Persistent agents (wk 14–24)** | Persistent-Agent pattern: per-user `StoreBackend` memory, heartbeat crons, inbox from `interrupt_on`, outbox table, idempotent tools, async subagents. Qwen private-data subagent on vLLM or an on-prem Ollama | Inline outbox judging for external or broad sends. LangSmith online evals on sampled runs | No duplicate side effects under chaos tests. Spend per agent visible. Crons audited |
| **3. Autonomy and scale (wk 24+)** | Dreaming with staged `/memories_next/` + Terra diff review. App-event triggers. Run priority. Managed Agents evaluated for the Slack/assistant surface | Regression gate on every model, skill or prompt change. Publish gate blocking by default once calibrated. Cross-vendor spot-checks if family bias shows | No injection carry-through in red-team memory tests. Model upgrades (e.g. GPT-5.6 retirement-style events) pass regression first |

GPT-5.6 Sol and Terra retire on December 23, 2026 ([OpenAI latest-model guide](https://developers.openai.com/api/docs/guides/latest-model)), and GPT-6.3 Astra shipped December 11 ([CNBC](https://www.cnbc.com/amp/2026/12/11/openai-announces-gpt-6point3-astra-its-latest-ai-model.html)). Expect a model change every quarter or so, which is why the Phase 3 regression gate is not optional.

## Daylight as the app factory: mapping to Uber Vibe

**Daylight already covers Uber's *graduated* path, from spec to reviewed PR to deploy, and it is stricter than Vibe about evidence. It has none of Vibe's multi-user platform layer, and it is hard-wired to Claude.** Daylight (`learning_101/daylight_v1.0`) is a local Claude Code plugin written in TypeScript. It takes a PRD, GitHub issue or task file and drives preflight → triage → design → Gate 1 → plan → a generator/evaluator TDD loop in git worktrees → sensors → judge → code and security review → PR → CI → Gate 2 → Docker deploy → smoke → wiki (`README.md`, `ARCHITECTURE.md` §3). `plugin/src/pipeline.ts` is only the sequencer. Every phase is also a CLI command, and every action goes to a SHA-256 hash-chained JSONL log and an offline HTML report. Models are set in `plugin/config/defaults.json`: `claude-sonnet-5-5` generates, `claude-opus-5-5` evaluates, judges, designs and dreams. Every model call goes through `claude -p`, with arguments built in `plugin/src/agent.ts`. One name clash to avoid: Daylight's `plugin/src/vibe.ts` is unrelated to Uber's Vibe. It is a Stop hook for interactive "vibe mode" (`/daylight:mode on`) that blocks a session from ending while fast sensors fail. The evidence is thin. `docs/STATUS.md` records one greenfield success with 0 touchpoints (840 s, $2.37) and one brownfield success with 2 touchpoints, and states that brownfield runs are "NOT yet stable". The Dec 7 changes have been tested only against a stubbed `claude` and `gh`.

| Uber Vibe capability | Daylight equivalent | Status |
|---|---|---|
| Spec (`spec.md` per app) | `/daylight:brainstorm` → `prd.md` + `daylight prd check`; design writes `intent.md`, `spec.md`, `architecture.md`; design lint | Has |
| Build by agent with skills | Generator in per-task worktrees (`loop.ts`, `worktree.ts`, `agents/generator.md`); skills in `plugin/skills/` | Has (Claude only) |
| Check | `sensors.ts`, red-at-base `tdd.ts`, `propcheck.ts`, `trace.ts`, evaluator, `judge.ts`, `review.ts` | Has |
| Headless-browser test | None in `plugin/src`. `[run]` ACs (`delivery.ts`) bring compose up, check health, run the project's smoke command and bring it down | Partial |
| 11 staging slots, each with a URL and test data | One compose stack on fixed host ports. Preflight *refuses* a port clash (`compose.ts`) | Missing |
| Publish | `deploy.ts`: `docker compose up` only after a Gate 2 approval tied to the head SHA | Partial (local Docker, one environment) |
| Versioning and instant rollback | Git history via squash merges. No rollback command | Missing |
| Private-by-default sharing, ACLs | None | Missing |
| Data via MCP gateway with identity passthrough | Agents run with `--strict-mcp-config` (no MCP servers). `guard.ts` denies credential paths. The docs sensor enforces a blank `.env_template` | Missing (Partial on "no secrets in code") |
| Graduation to git-release-only prod | Every change already goes PR → CI → Gate 2 → squash merge | Has (it is Daylight's only mode) |
| Vibe Console | Per-run HTML report (`report.ts`), CLI and slash commands | Partial |
| Human confirmation of destructive actions | Gates, `notify.ts` (osascript or a shell command), and a guard that blocks pushes to main and real deploys | Partial |
| Support agent watching errors | `monitor()` in `deploy.ts` turns a failing health or smoke check into a task file that goes back through triage | Partial |
| Agents improving the platform | `reflect.ts` lessons → `dream.ts` opens a PR to the harness, limited to an allowlist (`skills/**`, `rubrics/**`, `CLAUDE.md`, `daylight.yaml`) | Has |
| Software Factory cost governance | `efficiency.ts` (phase × role × model cost, six anti-patterns, built from Uber's factory post per `docs/spikes.md`), per-role `max_budget_usd` | Has |
| Multi-tenant hosting, app catalog | None | Missing |

### Where Daylight is stronger, and where it falls short

**Stronger.** Vibe's check is a headless browser clicking through a staging slot, and ungraduated apps "merge changes without review". Daylight proves every AC by script in one of four modes: `[test]` red-at-base, `[run]` live Docker delivery, `[property]` with an anti-weakening guard and mutation-based vacuity grading, and `[sensor:x]`. "Models never overrule" a failing sensor (ADR-002), and an uncited fail is treated as inconclusive. Gate 2 is deterministic: a located finding blocks if it has a repro or is rated important or above. Fix rounds are capped. Judges read config and rubrics from the base branch, and hooks stop the generator from editing them. The tamper-evident audit chain, per-role spend caps and cost decomposition go further than anything the Vibe post describes. Uber's post publishes no threat model or audit-retention policy.

**Short for a multi-user Vibe platform.** Daylight is single-operator and runs on one machine. It assumes the operator has Node 24, the logged-in `claude` CLI, git, Docker and `gh`. It has no multi-tenant hosting, no per-user identity or MCP gateway, no staging slots with URLs, no headless browser test, no web UI, and no sharing or permissions model. Rollback means a manual git revert, and there is no app catalog. Its UX is built for engineers. `/daylight:ship` comes closest for a non-engineer, since it needs only one PRD approval, but it still produces a repository, a PR and a Docker stack. Its rigour also costs minutes and dollars per change (840 s and $2.37 for the greenfield demo). That is too heavy for Vibe's quick tweak-and-republish loop on ungraduated apps (inference).

### Integration options

**(a) Keep Daylight on Claude Code as a headless factory worker.** The Deep Agents orchestrator calls `node plugin/src/cli.ts run prd.md --agents` as a job inside a sandbox, then reads the summary and audit files back. This is cheap to start, and every gate stays intact. **But it contradicts your model choice.** Generation, evaluation, review (`/code-review` and `/security-review` are Claude Code built-ins) and dreaming would all stay on Sonnet and Opus, under a second vendor contract and a second billing line. `DAYLIGHT_CLAUDE` can swap the binary, but `agent.ts` passes Claude-CLI-specific flags (`--plugin-dir`, `--agent`, `--max-budget-usd`, `--setting-sources`). Pointing it at another model therefore means writing a CLI emulator, not changing a config value (inference from the code).

**(b) Port Daylight's pipeline and gates into Deep Agents (Python).** gpt-6-luna becomes the generator and gpt-6.1-terra the evaluator and judge, with Daylight's deterministic sensors and gates exposed as tools. This keeps one stack and one model policy. It means re-implementing the sequencer, the inner loop and the gate logic, which is roughly the custom-code budget the ledger tracks (3,911 of 4,000 lines per the Dec 12 spec).

**(c) Hybrid.** Port the control flow and model roles, and call Daylight's model-free scripts unchanged as subprocess tools.

**Recommendation: (c), with two lanes that copy Uber's split.** The *ungraduated lane* is Vibe-lite as designed earlier in this report. It runs Spec → Build (Luna + `RubricMiddleware(terra)`) → Check → Browser → Publish to a slot, and relies on instant rollback instead of review. The *graduated lane* is a Daylight-shaped LangGraph factory that apps enter when their owner graduates them. It makes git release the only path to production, which is Uber's rule, with Daylight's gates enforcing it. Keep option (a) only as a benchmark arm that runs the same PRDs through both factories, if you accept Claude spend for that.

Concrete steps:

1. **Wrap the scripts.** Expose `sensors run`, `tdd`/`red`, `propcheck`, `trace`, `scope`, `deploy`/`monitor`, `efficiency` and `ledger --check` as Deep Agents tools that run in the build sandbox. `ARCHITECTURE.md` marks P5 sensors as "plain scripts", but check each command for hidden `claude` calls first. For example, `wiki.ts` can call `claude -p` for summaries.
2. **Rebuild the sequencer as a LangGraph graph** with these nodes: triage → design → design lint → Gate 1 (`interrupt_on`) → plan → plan lint → a per-task inner-loop subgraph (Luna generator in a worktree; Terra evaluator in a *separate* graph that sees only the diff, rubric and trace matrix) → judge → review → PR → CI wait → Gate 2 → deploy. Put ADR-002 ("computational failure wins") in code, never in a prompt. Port `skills/evaluator-rubric`, `pr-rubric` and `design-rubric` as Deep Agents skills.
3. **Port the guardrails.** Turn `guard.protected_paths` and `credentials.deny_patterns` into tool-layer checks. Deep Agents filesystem permissions do not apply inside sandbox backends (see above), so the tool layer and sandbox egress have to enforce them. Emit Daylight's hash-chained JSONL from middleware alongside LangSmith traces.
4. **Close the Missing gaps.**
   - *Staging slots:* a platform MCP `stage(app, slot)` call allocates a hostname, container and seeded test data. Replace the fixed compose ports, since one fixed set cannot serve 11 slots.
   - *Browser test:* add a `[browser]` AC mode next to `[run]`. It runs Playwright against the slot URL and feeds screenshots and console logs into Terra's publish gate.
   - *Versioning:* each publish is an immutable image digest plus a `head.json` pointer. Rollback republishes an older digest.
   - *Sharing:* store ACLs in `meta.json`, private by default, and enforce them at the SSO proxy and gateway.
   - *Identity:* the MCP gateway from Phase 0.
   - *UI and catalog:* `useStream` builder and console screens that embed Daylight's HTML report and trace matrix, plus a catalog built from `meta.json`.
   - *Non-engineer UX:* turn the brainstorm skill into a spec interview in the UI, and keep git out of sight until graduation.
5. **Persistent agents.** The heartbeat cron per app runs `monitor()` semantics: a failing health or smoke check becomes a task that goes back through triage. This is Uber's support agent. Run `reflect` after each run and write lessons to an org-scoped store. Move `dream` (default cron `0 3 * * 0`) to an Agent Server cron graph. It keeps Daylight's rules (cite event IDs, stay inside the allowlist, never apply changes silently) and adds Terra diff review before a human merges. That is the same staged-swap pattern this report proposes for memory dreaming.

## Conclusion

Moving from the Claude stack to Deep Agents with OpenAI models changes the economics more than the architecture. The harness/runtime/environment split, the inbox-outbox discipline and the identity rules carry over unchanged. What changes is that **the judge becomes cheap enough to run on every gated publish**, while the worker becomes a small model whose ceiling is still unmeasured on Deep Agents' own evals. That shifts the risk from judge cost to judge correlation. When the builder and the grader share a model family and the grader is cheap, the danger is a fast, confident rubber stamp. Treat the Phase 0 bake-off, and the cross-vendor spot-check it may justify, as core infrastructure rather than polish.

Qwen4's real value is not cost, since Luna is already cheap. It is **data locality**: a path for the enterprise data that must never reach an external API, behind the same `create_deep_agent` interface. Design the platform so the model is a per-subagent configuration choice, and keep both your skills and your judge's labelled history portable. Then the next model swap (Sol, Astra, a newer Qwen) becomes a regression run rather than a migration.
