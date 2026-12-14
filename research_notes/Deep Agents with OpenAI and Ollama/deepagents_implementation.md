# Deep Agents (Python) — implementation-level guide for persistent agents (with OpenAI and Ollama)

Researched 2026-12-12. Current SDK: **deepagents 0.7.49** (released 2026-12-10, PyPI classifier "4 - Beta", Python >=3.11). Sources are mainly docs.langchain.com, the deepagents GitHub repo and CHANGELOG, PyPI, and the LangChain blog. Some docs pages were summarized by the fetch tool rather than quoted in full. Code below follows the docs, and blocks labeled "composed" combine documented APIs for this user's model choices.

## 1. Version, core API, and model configuration (OpenAI gpt-6-luna main / gpt-6.1-terra evaluator / Ollama qwen4:35b-a3b)

### Takeaway
`create_deep_agent(...)` returns a compiled LangGraph graph. `model` accepts a `"provider:model"` string (resolved through `init_chat_model`) or any tool-calling `BaseChatModel` instance (for example `ChatOpenAI` or `ChatOllama`). So `openai:gpt-6-luna` and `ollama:qwen4:35b-a3b` (or `ChatOllama(model="qwen4:35b-a3b")`) both fit the API. An "evaluator LLM" maps most directly onto `RubricMiddleware(model=...)`, a grader model separate from the working model.

### Cited Findings
- Latest release is deepagents 0.7.49 (Dec 10, 2026), MIT license, "4 - Beta" classifier, Python >=3.11,<4.0, with extras `aws`, `quickjs`, `video`. 0.7.0 GA was Jul 29, 2026, and 0.1.0 was Oct 17, 2025 — [PyPI](https://pypi.org/project/deepagents/)
- Full signature (Customization page):
```python
create_deep_agent(
    model: str | BaseChatModel | None = None,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
    *,
    system_prompt: str | SystemMessage | None = None,
    middleware: Sequence[AgentMiddleware] = (),
    subagents: Sequence[SubAgent | CompiledSubAgent | AsyncSubAgent] | None = None,
    skills: list[str] | None = None,
    memory: list[str] | None = None,
    permissions: list[FilesystemPermission] | None = None,
    backend: BackendProtocol | None = None,
    interrupt_on: dict[str, bool | InterruptOnConfig] | None = None,
    response_format=None, state_schema=None, context_schema=None,
    checkpointer: Checkpointer | None = None,
    store: BaseStore | None = None,
    debug: bool = False, name: str | None = None, cache: BaseCache | None = None,
) -> CompiledStateGraph
``` — [Customization](https://docs.langchain.com/oss/python/deepagents/customization)
- Model strings have the form `provider:model`. The prefix picks the LangChain integration, and everything after the first colon goes to the provider as the model ID. Strings are resolved through `init_chat_model`, and any LangChain chat model with tool calling works — [Models](https://docs.langchain.com/oss/python/deepagents/models)
- Documented examples include `openai:gpt-6.1-sol` and `ollama:north-mini-code-1.0`. The quickstart says Ollama works locally (Ollama must be running) or on Ollama cloud (`OLLAMA_API_KEY`) — [Quickstart](https://docs.langchain.com/oss/python/deepagents/quickstart); [Overview](https://docs.langchain.com/oss/python/deepagents/overview)
- For full control, pass a configured instance: `init_chat_model(model=..., <params>)` or the provider class directly. A `ProviderProfile` (`register_provider_profile("openai", ProviderProfile(init_kwargs={...}))`) applies init kwargs only to string models, never to preconfigured instances — [Models](https://docs.langchain.com/oss/python/deepagents/models)
- `openai:` strings default to the **Responses API** through a built-in profile (`use_responses_api=True`). For Chat Completions use `init_chat_model("openai:gpt-6.1-sol", use_responses_api=False)`. For zero data retention use `use_responses_api=True, store=False, include=["reasoning.encrypted_content"]` — [Models](https://docs.langchain.com/oss/python/deepagents/models)
- OpenAI-compatible proxies that accept only a string `system` content can fail or silently drop the prompt, because Deep Agents middleware appends system-prompt sections as content-block lists. The docs work around this with a `ChatOpenAI` subclass (`FlatSystemChatOpenAI`) that overrides `_get_request_payload` to flatten them — [Models](https://docs.langchain.com/oss/python/deepagents/models)
- Runtime model switching: a `@wrap_model_call` middleware calls `init_chat_model(request.runtime.context.model)` and returns `handler(request.override(model=model))`, with `context_schema=Context` and `agent.invoke(..., context=Context(model="openai:..."))` — [Models](https://docs.langchain.com/oss/python/deepagents/models)
- The models page lists models that pass the Deep Agents eval suite (OpenAI gpt-5.5/gpt-5.4, open-weight GLM-5.2, Kimi-K2.7 Code, MiniMax-M3 via Baseten/Fireworks/OpenRouter/Ollama). It calls passing "necessary but not sufficient". The per-model scores include openai:gpt-5.5 at 80% overall and openrouter:z-ai/glm-5.1 at 89% — [Models](https://docs.langchain.com/oss/python/deepagents/models)
- `ChatOllama` (`pip install -U langchain-ollama`) supports tool calling, structured output, image input, token streaming and native async, but **not token usage**. The docs warn that tool args can come back with the wrong type (an int param returned as the string '123'), so validate them — [ChatOllama docs](https://docs.langchain.com/oss/python/integrations/chat/ollama)
- The Ollama library lists `qwen4:35b-a3b` (about 36–37 GB, 1M context, text and image input), plus Q4_K_M and bf16 tags (about 114 GB) — [ollama.com/library/qwen4:35b-a3b](https://ollama.com/library/qwen4:35b-a3b) (seen in search results only, not fetched). A third-party guide says it needs Ollama 0.40.21+, which I could not confirm — [computingforgeeks](https://computingforgeeks.com/run-qwen4-35b-a3b-locally/)
- `gpt-6.1-terra` is available in the OpenAI API under that ID (OpenAI post, Oct 26, 2026), positioned as fast and lower cost for visual reasoning, computer use and writing — [OpenAI on X](https://x.com/OpenAI/status/2114780720170164735). `gpt-6-luna` is a low-cost, high-volume GPT-6-family model with a 1.05M context. Release dates conflict across third-party pages (Sep 22 vs Sep 23, 2026) — [OpenRouter](https://openrouter.ai/openai/gpt-6-luna); [eesel](https://www.eesel.ai/blog/gpt-6-luna) (search-summary level only)
- **Evaluator / grader:** `RubricMiddleware` (deepagents>=0.6.5, `from deepagents import RubricMiddleware`) runs a separate grader `model` (string or `BaseChatModel`). The docs suggest something smaller or cheaper than the working model. Other parameters are `system_prompt`, `tools` (evidence gathering, such as running tests), `max_iterations` (default 3) and the `on_evaluation` callback. The rubric is passed as a `rubric` string key in the invoke input, and the middleware does nothing without one. Verdicts are `satisfied`, `needs_revision` (feedback injected as a HumanMessage and the agent reruns), `max_iterations_reached`, `failed`, `grader_error`. Custom stream events are `rubric_evaluation_start/end`, and the rubric persists on a checkpointed thread — [Grading rubrics](https://docs.langchain.com/oss/python/deepagents/rubric). It left beta in 0.7.33 — [CHANGELOG](https://github.com/langchain-ai/deepagents/blob/main/libs/deepagents/CHANGELOG.md)
- Planning (`write_todos`) is **opt-in since v0.7**: `middleware=[TodoListMiddleware()]` from `langchain.agents.middleware`. The base system prompt was removed, and base input tokens dropped about 65% (~6k to ~2k) — [Overview](https://docs.langchain.com/oss/python/deepagents/overview); [Deep Agents v0.7 blog](https://www.langchain.com/blog/deep-agents-v0-7)
- Middleware merge rule (>=0.7): an instance whose `.name` matches a built-in replaces it in place. Other instances are inserted after `PatchToolCallsMiddleware`. Stack order: Filesystem → SubAgent → Summarization → PatchToolCalls → AsyncSubAgent → user middleware → profile extras → Skills → Anthropic/Bedrock prompt caching → Memory → HITL → UnsupportedContent → ModelRefusal → excluded-tool filtering — [Customization](https://docs.langchain.com/oss/python/deepagents/customization)
- Summarization triggers by default at 85% of the model profile's `max_input_tokens`, keeping 10% (fallback: a 170k-token trigger, keeping 6 messages). `summarizer=` sets a different model (>=0.7.26). Tool results over 20k tokens are offloaded to the backend — [Context engineering](https://docs.langchain.com/oss/python/deepagents/context-engineering)
- Automatic prompt caching covers only `anthropic:`/Bedrock models. "Other providers need provider-specific middleware" — [Overview](https://docs.langchain.com/oss/python/deepagents/overview)
- Skills follow the Agent Skills standard (`SKILL.md` with `name`/`description` frontmatter, progressive disclosure). Pass them with `skills=["/skills/"]`, where each entry is a directory *of* skill dirs. Skill-gated tools use `metadata.include_tools` with `SkillsMiddleware(tools=...)` (>=0.7.22), and `pinned_skills` arrived in 0.7.23 — [Skills](https://docs.langchain.com/oss/python/deepagents/skills)
- HITL: `interrupt_on={"tool": True | False | {"allowed_decisions": [...]}}`, with decisions approve/edit/reject/respond. It **requires a checkpointer**. Resume with `Command(resume={"decisions": [...]})` on the same `thread_id`. The conditional `when` predicate needs langchain>=1.3.3, and `FilesystemPermission(..., mode="interrupt")` needs >=0.6.8 — [HITL](https://docs.langchain.com/oss/python/deepagents/human-in-the-loop)

Composed example for this user's models (documented APIs, not a verbatim docs snippet):
```python
from deepagents import create_deep_agent, RubricMiddleware
from langchain.chat_models import init_chat_model
from langchain_ollama import ChatOllama
from langgraph.checkpoint.memory import InMemorySaver

main_openai = init_chat_model("openai:gpt-6-luna")            # Responses API by default
main_local  = ChatOllama(model="qwen4:35b-a3b", temperature=0)  # or "ollama:qwen4:35b-a3b"

agent = create_deep_agent(
    model=main_openai,              # swap to main_local to run on Ollama
    tools=[...],
    system_prompt="...",
    middleware=[RubricMiddleware(model="openai:gpt-6.1-terra", max_iterations=3)],
    checkpointer=InMemorySaver(),
)
agent.invoke(
    {"messages": [{"role": "user", "content": "..."}], "rubric": "- cites sources
- under 300 words"},
    config={"configurable": {"thread_id": "t1"}},
)
```

### Inferences
- `"ollama:qwen4:35b-a3b"` should parse, because only the first colon separates the provider ([Models](https://docs.langchain.com/oss/python/deepagents/models) says everything after the colon goes to the provider). A `ChatOllama` instance avoids any ambiguity and gives access to `num_ctx`/base_url settings.
- Ollama `ChatOllama` reports no token usage, so summarization's 85% trigger depends on the model profile having `max_input_tokens`. If it doesn't, the 170k fallback applies, which may exceed the local `num_ctx`. Consider setting `SummarizationMiddleware(trigger=("tokens", N))` explicitly.
- Deep Agents relies heavily on tool calling, so a 3B-active MoE local model should be validated against the Deep Agents eval suite (libs/evals) before production use.
- `RubricMiddleware` handles in-loop evaluation. Offline evaluation of traces with gpt-6.1-terra as judge would use LangSmith evals, which I did not research here.

### Gaps
- No LangChain doc explicitly lists gpt-6-luna, gpt-6.1-terra or qwen4 in the Deep Agents eval table. Their Deep Agents eval scores are unknown.
- I could not verify that qwen4:35b-a3b's Ollama template supports tool calling (the library page was not fetched), or which Ollama version is required.

## 2. Subagents: sync, forked, async/background, dynamic

### Takeaway
Synchronous subagents go through the `task` tool, which blocks until a single report comes back. `AsyncSubAgent` specs run as separate threads on an Agent Protocol server (Agent Server), return a task ID immediately, and can be steered, cancelled, or report back via notifications and webhooks. Many async features are beta and version-gated in 0.7.26–0.7.39.

### Cited Findings
- SubAgent dict fields: `name`, `description`, `system_prompt` (required for isolated), `mode` ("isolated" default / "fork"), `tools` (replaces inherited), `model` (string or BaseChatModel), `middleware`, `interrupt_on`, `skills` (not inherited), `response_format`, `permissions` (replace parent's). A `general-purpose` subagent is added automatically — [Subagents](https://docs.langchain.com/oss/python/deepagents/subagents)
- `CompiledSubAgent(name, description, runnable=<compiled graph with 'messages' key>)` wraps any LangGraph graph, for example one from `create_agent` — [Subagents](https://docs.langchain.com/oss/python/deepagents/subagents)
- Fork mode (beta, >=0.7.13) inherits the parent's history. Forks cannot use `task` and reject `skills` — [Subagents](https://docs.langchain.com/oss/python/deepagents/subagents)
- Dynamic subagents (fan-out from code) need `deepagents[quickjs]` plus `CodeInterpreterMiddleware` (experimental) — [Subagents](https://docs.langchain.com/oss/python/deepagents/subagents); [CHANGELOG](https://github.com/langchain-ai/deepagents/blob/main/libs/deepagents/CHANGELOG.md)
- `AsyncSubAgent` fields: `name`, `description`, `graph_id` (must match `langgraph.json`), optional `url` (omit for in-process ASGI, which is recommended), `headers`, `mode`, `update_strategy` ("interrupt"/"enqueue", >=0.7.30, beta), `webhook` (>=0.7.30), `notify_parent` (default True, beta). The tools are `start_async_task`, `check_async_task`, `update_async_task`, `cancel_async_task`, `list_async_tasks`. Task metadata lives in an `async_tasks` state channel that survives summarization — [Async subagents](https://docs.langchain.com/oss/python/deepagents/async-subagents)
- Notifications that wake an idle supervisor need Agent Server (>=0.7.26, beta). They arrive as a `HumanMessage` with `source="async_subagent"`. Child threads are tagged `parent_thread_id`. Async-run streaming needs >=0.7.39. Size the worker pool, e.g. `langgraph dev --n-jobs-per-worker 10` (each active run uses a slot) — [Async subagents](https://docs.langchain.com/oss/python/deepagents/async-subagents)

### Inferences
- For "always-on" agents that spawn long jobs, async subagents plus webhooks or `notify_parent` are the native pattern. They assume Agent Server (managed or self-hosted) rather than a bare `invoke()` loop.

### Gaps
- No published concurrency or latency benchmarks for async subagents.

## 3. Backends and memory (state, filesystem, store, composite, ContextHub, AGENTS.md)

### Takeaway
All agent "files" go through a pluggable backend. Long-term memory means routing a path such as `/memories/` to a `StoreBackend` (LangGraph BaseStore) inside a `CompositeBackend`, with `StateBackend` (thread-scoped, checkpointed) as the default. `memory=["/memories/AGENTS.md"]` files are always injected into the prompt, and the agent edits them with `edit_file`.

### Cited Findings
- Backends: `StateBackend()` (default, per-thread), `FilesystemBackend(root_dir, virtual_mode=True)` (real disk, not for web servers), `LocalShellBackend` (adds unsandboxed `execute`), `StoreBackend(namespace=lambda rt: (...))` (cross-thread), `ContextHubBackend("my-agent")` (LangSmith Hub repo, commits as writes), and `CompositeBackend(default=..., routes={...})` (longest prefix wins) — [Backends](https://docs.langchain.com/oss/python/deepagents/backends); [Customization](https://docs.langchain.com/oss/python/deepagents/customization)
- StoreBackend namespace factories receive a `Runtime`: per-user `(rt.server_info.user.identity,)`, per-assistant `(rt.server_info.assistant_id,)`, per-thread `(rt.execution_info.thread_id,)`, org-level `(rt.context.org_id,)` (needs >=0.5.0). The production docs recommend `(assistant_id, user.identity)`. Pass `store=` to `create_deep_agent`, and omit it on Agent Server, which provisions one — [Backends](https://docs.langchain.com/oss/python/deepagents/backends); [Going to production](https://docs.langchain.com/oss/python/deepagents/going-to-production)
- Memory example (agent-scoped):
```python
agent = create_deep_agent(
    model=...,
    memory=["/memories/AGENTS.md"],
    skills=["/skills/"],
    backend=CompositeBackend(
        default=StateBackend(),
        routes={
            "/memories/": StoreBackend(namespace=lambda rt: (rt.server_info.assistant_id,)),
            "/skills/":   StoreBackend(namespace=lambda rt: (rt.server_info.assistant_id,)),
        },
    ),
)
# seed: store.put(("my-agent",), "/AGENTS.md", create_file_data("..."))  # key is backend-relative
``` — [Memory](https://docs.langchain.com/oss/python/deepagents/long-term-memory)
- Background "sleep-time" consolidation: a second deep agent registered in `langgraph.json` and scheduled with `client.crons.create(assistant_id="consolidation_agent", schedule="0 */6 * * *", input=...)`. Crons run in UTC, and the lookback window must match the cron interval. Concurrent writes to the same file are last-write-wins. Shared writable memory is a prompt-injection vector — [Memory](https://docs.langchain.com/oss/python/deepagents/long-term-memory)
- Permissions: `FilesystemPermission(operations=["write"], paths=["/policies/**"], mode="deny")`, first match wins. They apply only to built-in fs tools, **not** to sandbox backends — [Backends](https://docs.langchain.com/oss/python/deepagents/backends); [Overview](https://docs.langchain.com/oss/python/deepagents/overview)
- Custom backends subclass `BackendProtocol` (ls/read/write/edit/glob/grep and optional delete). They return result objects with `error` and do not raise — [Backends](https://docs.langchain.com/oss/python/deepagents/backends)

### Inferences
- For a Vibe-style multi-tenant platform, use `(assistant_id, user.identity)` for personal memory, read-only `(org_id,)` routes for enterprise policy and skills (enforced with permissions), and ContextHubBackend if versioned, Hub-hosted skills are wanted.

### Gaps
- No documented semantic-search tool over StoreBackend memories. Agent Server's store supports semantic search per the [Agent Server doc](https://docs.langchain.com/langsmith/agent-server), but how deepagents exposes it was not found.

## 4. Persistence, scheduling, and deployment (self-host vs Agent Server vs Managed Agents; Persistent-Agent template)

### Takeaway
Self-hosted SDK use means passing `checkpointer=` (e.g. `PostgresSaver`) and `store=` yourself. Agent Server (the `langgraph build` image with Postgres and Redis) injects both automatically and adds threads, runs, background runs, crons, webhooks and double-texting. LangSmith Managed Agents (public beta) wraps the same harness in a `define_deep_agent` project that the `mda` CLI deploys, with memory, channels (Slack), schedules and sandboxes. The Persistent-Agent template is built on it.

### Cited Findings
- Checkpointers: `PostgresSaver.from_conn_string("postgresql://...")` followed by `checkpointer.setup()`, or `AsyncPostgresSaver`. Keep `thread_id` under 255 chars (uuid7). There is no built-in pruning, so delete old checkpoints with a cron — [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- Every run should pass `config={"configurable": {"thread_id": ...}}`. Per-run data goes in `context=` (with `context_schema`). `langgraph.json` has `dependencies`, `graphs` ({"agent": "./agent.py:agent"}), `env` — [Going to production](https://docs.langchain.com/oss/python/deepagents/going-to-production)
- Agent Server: Postgres is the default for resources, checkpoints and the store, and Redis holds only ephemeral signaling and streaming data. `N_JOBS_PER_WORKER` defaults to 10. One run per thread at a time. "Do not configure [checkpointer/store] in your graph code" — [Agent Server](https://docs.langchain.com/langsmith/agent-server)
- Standalone self-hosted Agent Server: build with `langgraph build` and run the image with `DATABASE_URI`, `REDIS_URI`, `LANGSMITH_API_KEY`, `LANGGRAPH_CLOUD_LICENSE_KEY` (checked at startup). It needs egress to `beacon.langchain.com` for license verification and usage reporting unless air-gapped. Use the Helm chart `langgraph-cloud` for prod, with Docker/Compose for dev only. API auth is **off by default** — [Standalone server](https://docs.langchain.com/langsmith/deploy-standalone-server). Self-hosted LangSmith is "an add-on to the Enterprise plan" — [Self-hosted](https://docs.langchain.com/langsmith/self-hosted)
- Cron: `client.crons.create(assistant_id, schedule, input)` (new thread each run), `client.crons.create_for_thread(thread_id, ...)`, UTC schedules, and `on_run_completed="delete"|"keep"` (needs LangGraph API 0.5.18+) — [Cron jobs](https://docs.langchain.com/langsmith/cron-jobs)
- Agent Server runtime features for persistent agents: background runs, a cron API, run priority, double-texting strategies (reject, enqueue default, interrupt, rollback, steer), durable execution, join-run streams, and a kill switch — [Building Persistent Agents (blog, Dec 8 2026)](https://www.langchain.com/blog/building-persistent-agents)
- Managed Agents: beta on LangSmith Cloud, BYOC and self-hosted LangSmith v0.18+. The project layout is `agent.py` (`define_deep_agent` from `managed_deepagents`), `instructions.md`, `skills/`, `tools/`, `tools/mcp.py` (`define_mcp`), `middleware/`, `sandbox/`, `memory.py`, `identity.py`, `channels/`, `schedules/`, `evals/`. Commands: `mda init/dev/build/deploy` — [Managed Agents overview](https://docs.langchain.com/langsmith/python/managed-agents-overview); [Migrate](https://docs.langchain.com/langsmith/python/managed-agents-migrate)
- Migration mapping: `system_prompt` becomes `instructions.md`, `memory` becomes `define_memory(scope="agent")`, `backend` becomes `define_sandbox(...)` or routes, and `store/checkpointer` are removed (the runtime owns them). `state_schema` has no Python equivalent. Declaring a sandbox clears `permissions` — [Migrate](https://docs.langchain.com/langsmith/python/managed-agents-migrate)
- Persistent-Agent template (MIT, about 235 stars): a Slack assistant on Managed Deep Agents with modules `agent.py`, `heartbeat.py` (hourly goal checks), `dreaming.py` (nightly memory consolidation), `memory.py`, `identity.py`, `browser.py`, `channels/slack.py`, `tools/mcp.py` (LangSmith Tool Gateway kit via `TOOLS_MCP_URL`). Playbooks are skills whose description starts with "Playbook:". It needs a LangSmith Plus/Enterprise plan. `AGENT_MODEL` options are `anthropic:claude-opus-5-5` (default), `openai:gpt-6.1-sol`, or the LLM Gateway — [Persistent-Agent repo](https://github.com/langchain-samples/Persistent-Agent)

Self-hosted (no Agent Server) composed example:
```python
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.store.postgres import PostgresStore   # Postgres store as recommended by community guides
DB = "postgresql://..."
with PostgresSaver.from_conn_string(DB) as cp, PostgresStore.from_conn_string(DB) as store:
    cp.setup(); store.setup()
    agent = create_deep_agent(model=..., checkpointer=cp, store=store,
        backend=CompositeBackend(default=StateBackend(),
            routes={"/memories/": StoreBackend(namespace=lambda rt: (rt.context.user_id,))}),
        context_schema=Context)
```

### Inferences
- Bare `create_deep_agent` plus a Postgres checkpointer gives durable threads, but no scheduler, queue, webhooks or async-subagent notifications. For always-on agents you need either Agent Server (licensed when self-hosted beyond local dev) or your own scheduler (e.g. Celery/Temporal/APScheduler) that calls `agent.invoke` on known thread IDs.
- `rt.server_info.user.identity` is populated only under Agent Server auth. Self-hosted FastAPI setups should namespace by `rt.context.user_id` instead.
- Persistent-Agent's default models are Anthropic or OpenAI. Using gpt-6-luna would mean setting `AGENT_MODEL=openai:gpt-6-luna`. Ollama would need a reachable endpoint from the managed runtime, which a laptop Ollama is not.

### Gaps
- I found no explicit statement of free or "Lite/Developer" self-hosted Agent Server limits in the fetched pages (the older free self-host tier was not confirmed). `langgraph dev` (in-memory local server) is free for development.
- `PostgresStore` usage with deepagents is from community guides ([gist](https://gist.github.com/donbr/780c6c342a14b151011af8e83b8f48a6)), not official deepagents docs.
- Managed Agents pricing was not researched.

## 5. MCP integration and sandboxes

### Takeaway
MCP tools load as ordinary LangChain tools. As of langchain 1.4.0 the preferred path is `langchain.mcp.MCPAdapter` (beta, FastMCP-based), which supersedes the separate `langchain-mcp-adapters` package. Code execution uses sandbox backends, which add an `execute` tool, from nine providers.

### Cited Findings
- `pip install "langchain[mcp]"` (>=1.4.0, beta, emits `LangChainBetaWarning`). `async with MCPAdapter(target) as adapter: tools = await adapter.list_tools()`. Targets: https URL (streamable HTTP), a `Path` to a script (stdio), an `MCPConfig` dict `{"mcpServers": {...}}` for multiple servers, an in-process FastMCP, or a prebuilt `fastmcp.Client`. Pre-1.4 users should migrate from `langchain-mcp-adapters` — [LangChain MCP](https://docs.langchain.com/oss/python/langchain/mcp)
- Deep Agents MCP example: `config = {"mcpServers": {"my_server": {"url": "http://localhost:8000/mcp"}}}` passed to `MCPAdapter(config)`. OAuth, filtering and stateful sessions are covered in the MCP guide — [Customization](https://docs.langchain.com/oss/python/deepagents/customization)
- For large MCP catalogs, skill-gated tools can map one skill name to an entire MCP server through a resolver, or use `extras={"defer_loading": True}` with `ProviderToolSearchMiddleware()` — [Skills](https://docs.langchain.com/oss/python/deepagents/skills)
- Sandbox providers and classes: LangSmith `LangSmithSandbox`, Daytona (`langchain-daytona`), E2B (`langchain-e2b`), Modal, Runloop, Vercel (`langchain-vercel-sandbox`), AWS AgentCore (`langchain-agentcore-codeinterpreter`), Databricks (`databricks-langchain[deepagents]>=0.22.0`), NVIDIA OpenShell. A provider only needs to implement `execute()`, and `BaseSandbox` builds the file ops on top — [Sandboxes](https://docs.langchain.com/oss/python/deepagents/sandboxes)
- Security: "Never put secrets inside a sandbox". Use host-side tools or an auth proxy (the LangSmith sandbox auth proxy injects workspace secrets via `match_hosts`/`inject_headers`). Sandboxes don't stop context injection or exfiltration unless network is blocked — [Sandboxes](https://docs.langchain.com/oss/python/deepagents/sandboxes); [Going to production](https://docs.langchain.com/oss/python/deepagents/going-to-production)
- Lifecycle patterns: thread-scoped (`thread-{thread_id}`, `idle_ttl_seconds=3600`) or assistant-scoped, via an async graph factory reading `config["configurable"]` — [Going to production](https://docs.langchain.com/oss/python/deepagents/going-to-production)
- Lightweight alternative: `CodeInterpreterMiddleware` (QuickJS `eval`, with no shell, fs or network access) — [Overview](https://docs.langchain.com/oss/python/deepagents/overview)

### Inferences
- For a Vibe-style platform, enterprise data via MCP plus per-user OAuth maps onto the LangSmith Tool Gateway in managed mode, or onto `MCPAdapter` plus your own OAuth broker when self-hosted.

### Gaps
- I did not fetch the MCP auth subpage (`/oss/python/langchain/mcp/auth`), and the migration page URL I tried returned 404.

## 6. Front ends and streaming (Deep Agents Code CLI, deep-agents-ui, agent-chat-ui, custom UI)

### Takeaway
For custom UIs, use LangGraph streaming (`subgraphs=True, version="v2"`) on the server and `useStream` from `@langchain/react` 2.0 on the client, which exposes messages, subagents and values. Both `deep-agents-ui` and `agent-chat-ui` are now **archived**. The CLI is now "Deep Agents Code" (`dcode`).

### Cited Findings
- Python streaming: `agent.stream(input, stream_mode=["updates","messages","custom"], subgraphs=True, version="v2")`. An empty `ns` is the main agent, and `("tools:<task_id>",)` is a subagent. `lc_agent_name` and `lc_subagent_tool_call_id` metadata (>=0.7.33) identify the source. Interrupts appear as `__interrupt__` in updates — [Streaming](https://docs.langchain.com/oss/python/deepagents/streaming)
- React: `useStream<typeof agent>({ apiUrl: "http://localhost:2024", assistantId: "agent" })` exposes `stream.messages`, `stream.subagents`, `stream.values` and `useMessages(stream, subagent)`. `@langchain/react` 2.0 is used, and Vue/Svelte/Angular stay on 0.4.x — [Frontend overview](https://docs.langchain.com/oss/python/deepagents/frontend/overview). Runs continue server-side after a disconnect, and `useStream` reconnects up to 5 times — [Going to production](https://docs.langchain.com/oss/python/deepagents/going-to-production)
- `deep-agents-ui` (Next.js) was archived Jun 28, 2026 — [repo](https://github.com/langchain-ai/deep-agents-ui). `agent-chat-ui` is archived too (page shows Nov 3, 2026). Its passthrough proxy "does not authenticate callers" — [repo](https://github.com/langchain-ai/agent-chat-ui)
- Deep Agents Code CLI: `curl -LsSf https://langch.in/dcode | bash` then `dcode`. It supports remote sandboxes, goals/rubrics, memory and skills, MCP tools and HITL — [CLI overview](https://docs.langchain.com/oss/python/deepagents/cli/overview). The latest is deepagents-code 0.2.23 (Dec 12, 2026), and the repo also ships `deepagents-acp` and `deepagents-talon` (a Slack/chat assistant with a persistent Planner) — [Releases](https://github.com/langchain-ai/deepagents/releases)

### Inferences
- Build a custom React UI on `useStream` against Agent Server (or `langgraph dev` at :2024) instead of forking the archived UIs.

### Gaps
- Whether a non-Agent-Server backend (e.g. FastAPI with SSE) is officially supported by `useStream` 2.0 was not verified.

## 7. Limitations, beta features, and breaking changes

### Takeaway
0.7.0 (Jul 29, 2026) was the last big breaking release. Much of the persistent-agent surface (async-subagent notifications, `update_strategy`, forks, Managed Agents, `langchain.mcp`, v3 stream events, `CodeInterpreterMiddleware`) is still beta or experimental.

### Cited Findings
- 0.7.0 breaking changes: TodoListMiddleware no longer included by default, `BASE_AGENT_PROMPT` deprecated (removal in 0.9.0), prompt constants removed, `virtual_mode=True` default for Filesystem/LocalShell backends, a destructive recursive `delete` tool exposed by default, `write_file` now overwrites, backend factories removed (StoreBackend needs an explicit `namespace`), `files_update` removed, and `SummarizationMiddleware(history_path_prefix=)` raises TypeError — [CHANGELOG](https://github.com/langchain-ai/deepagents/blob/main/libs/deepagents/CHANGELOG.md)
- Version gates: delete and the fs tool allowlist need >=0.7, the 1,000-line read default needs >=0.7.44, `summarizer=` needs >=0.7.26, forks >=0.7.13 (beta), and async notifications >=0.7.26 (beta) — [Overview](https://docs.langchain.com/oss/python/deepagents/overview); [Customization](https://docs.langchain.com/oss/python/deepagents/customization); [Async subagents](https://docs.langchain.com/oss/python/deepagents/async-subagents)
- Security model: "trust the LLM". Enforce boundaries at the tool or sandbox level — [PyPI](https://pypi.org/project/deepagents/)
- The Dec 11–12 partner package releases raised the `deepagents` floor to 0.7.49 and pin `<0.8.0` (orjson exclusion) — [Releases](https://github.com/langchain-ai/deepagents/releases)
- `FilesystemBackend`/`LocalShellBackend` should not be used in deployed agents — [Going to production](https://docs.langchain.com/oss/python/deepagents/going-to-production)

### Inferences
- Pin `deepagents>=0.7.49,<0.8` and watch for 0.8/0.9, given the `BASE_AGENT_PROMPT` removal and partner-package upper bounds.
- With non-Anthropic models (OpenAI, Ollama) there is no automatic prompt caching middleware in the harness, so cost and latency on long persistent threads will be higher unless provider-side caching applies.

### Gaps
- No public roadmap for 0.8 was found.
