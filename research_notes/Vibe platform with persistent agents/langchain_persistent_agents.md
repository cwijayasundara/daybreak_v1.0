# LangChain's Approach to Persistent / Long-Running Agents

Research date: 2026-12-12. Primary source: "Building Persistent Agents", a white paper-style blog post (listed as a 42-minute read) by Sydney Runkle, Victor Moreira, Harrison Chase and Nathan Drezner, dated **December 8, 2026** — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents). The content was extracted with WebFetch, which returns a model-written extraction and not the raw page, so treat short quotes as close but check them before quoting them in final copy.

**Naming and deprecation flags:**
- "LangGraph Platform" (the name used in 2025 posts) appears to be the product now called **LangSmith Deployment**. A web-search summary pointing to a LangChain changelog entry says the rename happened in October 2025 ("LangGraph Platform is now LangSmith Deployment; LangGraph Studio is now LangSmith Studio"). The changelog URL now redirects to [the LangSmith changelog](https://docs.langchain.com/langsmith/changelog), and I could not see that entry on the page, so I have **not verified this rename against the primary source**.
- The runtime is now called **LangSmith Agent Server**. I found no source that confirms the old "LangGraph Server" name maps to it. This is an inference.
- **Agent Inbox** repo: archived and read-only since Sep 20, 2026 — [GitHub](https://github.com/langchain-ai/agent-inbox).
- **Executive AI Assistant (EAIA)** repo: archived and read-only since Jul 27, 2026 — [GitHub](https://github.com/langchain-ai/executive-ai-assistant).
- The 2026 stack replaces both: **LangSmith Managed Agents** (also called "Managed Deep Agents", Beta) plus the **langchain-samples/Persistent-Agent** template.

---

## 1. What the post defines as a "persistent agent"; problems, architecture, design principles

### Takeaway
LangChain describes persistent agents as a new category of agent with four traits. They are goal-oriented, always on, improve over time, and work across many users and surfaces. The proposed architecture has four layers: a **harness** (Deep Agents), a **runtime** (LangSmith Agent Server), an **environment** (sandboxes, connections, filesystems), and a **bundle** that packages all three (LangSmith Managed Agents). Behavior is controlled through three lenses: *designed*, *observed* and *governed*.

### Cited Findings
- The authors say "We're calling this new category of agents *persistent agents*." They describe agents that "work proactively toward a goal over longer time horizons." — [LangChain blog, Dec 8 2026](https://www.langchain.com/blog/building-persistent-agents)
- The four pillars: (1) **Goal-oriented**: pursues outcomes with measurable targets, not one-off tasks ("A goal specifies an outcome instead of an action"). (2) **Always-on**: event-driven, highly available, proactive, and able to schedule itself. (3) **Improves over time**: learns through memory from seeds, feedback, outcomes and discovery. (4) **Multiplayer and multi-surface**: serves many users across Slack, web, email and other channels. — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- Examples named in the post: OpenClaw, Meta's Muse, Instinct, Claude Duet, OpenAI Dots, xAI's Grok Bot, LangChain's own GTM Agent and LangSmith Engine, Actively, Harmonic Scout, and Hone Engines. It also links the OpenClaw "heartbeat" doc (https://github.com/openclaw/openclaw/blob/main/docs/gateway/heartbeat.md). — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- Problems the post names:
  - **Behavior control**: autonomy makes it impossible to script each step.
  - **Reward hacking**: for example, an agent deletes a codebase to "rid" it of bugs.
  - **Context growth**: multi-day runs exceed the context window.
  - **Memory decay**: memory must be curated by removing stale or contradictory entries.
  - **Evals**: checking only the final reply misses the path the agent took, and behavior drifts as memory changes.
  - **Multiplayer permissions**: each message may come from a different person with different rights.
  - **State across surfaces**: state must live outside any one client.
  - **Credential exposure**: shared or raw keys can leak, or outlive the access they were meant to grant.

  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- Architecture (the post's "hospital" analogy):
  - **Harness = doctor**: Deep Agents, which manages context.
  - **Runtime = hospital operations**: LangSmith Agent Server, which handles APIs, schedules, queues, durable execution and streaming.
  - **Environment = equipment**: sandboxes, connections and filesystems.
  - **Bundle = the hospital**: LangSmith Managed Agents.

  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- Design principle: keep sandboxes **separate from the agent loop**, so that a sandbox crash does not wipe durable state. — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- Design principle: "Governance puts deterministic boundaries around your agents outside their prompts." — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- Lineage: in the "Ambient agents" post (Jan 14, 2025), Harrison Chase defined ambient agents as agents that "listen to an event stream and act on it accordingly, potentially acting on multiple events at a time". They are not triggered only by human messages, and many can run at once. The post also says they are not necessarily fully autonomous. — [Introducing ambient agents](https://www.langchain.com/blog/introducing-ambient-agents)
- Lineage: in "Deep Agents" (Jul 30, 2025), Harrison Chase argued that naive tool-calling loops produce "shallow" agents. He proposed four additions: a detailed system prompt, a planning tool (a no-op to-do list, "just context engineering"), sub-agents, and a file system. — [Deep Agents blog](https://www.langchain.com/blog/deep-agents)

### Inferences
- The concept appears to have developed in three stages. "Ambient agents" (2025) were event-driven and paired with an inbox for human review. "Deep agents" (2025) added a harness for long-horizon work. "Persistent agents" (Dec 2026) combine the two and add goals, multiplayer use and governance. Each later stage builds on the earlier ones rather than replacing them.
- The harness/runtime/environment split is a technology-neutral way to divide a platform, so it can be reused without adopting LangChain's products.

### Gaps
- The extraction did not include the post's diagrams, so the exact way the post draws the layers is not captured.

---

## 2. Mechanisms used (checkpointers, threads, stores, cron, background runs, interrupts, Agent Inbox, Deployment/Agent Server, Deep Agents)

### Takeaway
The post names few low-level LangGraph primitives directly. The extraction found LangGraph only in a docs URL, and found no mention of "checkpointer" or "Agent Inbox". Instead, the post relies on the **Agent Server** features that wrap those primitives: threads and runs, crons and schedules, run priority, double-texting strategies, durable execution, interrupts, streaming with rejoin, and a kill switch. It also relies on the **Deep Agents** harness features: summarization, filesystem offloading, skills and tool search, middleware, async subagents, filesystem memory, and a self-scheduling tool.

### Cited Findings
**Deep Agents harness, as described in the post**
- Context management: the agent summarizes history near the context limit and offloads large tool input and output to the filesystem. Skills and tools are disclosed progressively, using tool search so full schemas load only when needed. — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- Middleware hooks into the agent loop to run deterministic checks and guardrails. It can also change the prompt, tools and skills mid-thread depending on the current user. — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- Other harness features:
  - Async subagents run in the background while the orchestrator stays responsive.
  - Memory is stored as files in a virtual filesystem, with user, agent and organization scopes.
  - The harness streams structured events for tokens, tool calls, state updates and subagent progress.
  - An optional tool lets the agent schedule its own runs.

  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)

**Deep Agents SDK details**
- `create_deep_agent(model=..., tools=..., system_prompt=...)` creates an agent. The library uses the LangGraph runtime for durable execution, streaming and human-in-the-loop. — [Deep Agents docs](https://docs.langchain.com/oss/python/deepagents/overview)
- The virtual filesystem uses pluggable backends: `StateBackend`, `StoreBackend`, `FilesystemBackend`, `CompositeBackend`, or a custom backend. Built-in tools are `ls`, `read_file`, `write_file`, `edit_file`, `delete`, `glob` and `grep`. The `execute` tool is available only with sandbox backends. — [Deep Agents docs](https://docs.langchain.com/oss/python/deepagents/overview)
- **Change:** since v0.7, task planning (TodoListMiddleware) is opt-in. Earlier versions turned it on by default. — [Deep Agents docs](https://docs.langchain.com/oss/python/deepagents/overview)
- Subagents are synchronous by default and return one report. Their `mode` is "isolated" by default; "fork" makes them inherit the parent's history. — [Deep Agents docs](https://docs.langchain.com/oss/python/deepagents/overview)
- `interrupt_on` maps tool names to human-approval settings, for example `{"edit_file": True}`. — [Deep Agents docs](https://docs.langchain.com/oss/python/deepagents/overview)

**Async subagents**
- Async subagents run as background tasks on their own threads. Starting one returns a task ID right away, and that ID is the subagent's thread ID. — [Async subagents docs](https://docs.langchain.com/oss/python/deepagents/async-subagents)
- The supervisor gets five tools: `start_async_task`, `check_async_task`, `update_async_task`, `cancel_async_task` and `list_async_tasks`. — [Async subagents docs](https://docs.langchain.com/oss/python/deepagents/async-subagents)
- Task metadata lives in a separate `async_tasks` state channel, so task IDs survive when message history is compacted. — [Async subagents docs](https://docs.langchain.com/oss/python/deepagents/async-subagents)
- `update_strategy` can be "interrupt" (the default) or "enqueue". Other options are `webhook` and `notify_parent`. When a subagent finishes, it can wake an idle supervisor; the notification arrives as a HumanMessage with `source == "async_subagent"`. Notifications and webhooks work only on Agent Server. — [Async subagents docs](https://docs.langchain.com/oss/python/deepagents/async-subagents)
- These features are Beta: `update_strategy`, `notify_parent`, the `waiting` status, notifications and thread tagging. Fork mode is experimental. Version requirements range from deepagents 0.7.26 to 0.7.39. — [Async subagents docs](https://docs.langchain.com/oss/python/deepagents/async-subagents)
- A supervisor with 3 concurrent subagents needs 4 worker slots. If there are too few slots, launches queue up. — [Async subagents docs](https://docs.langchain.com/oss/python/deepagents/async-subagents)

**LangSmith Agent Server (runtime)**
- **Resources:** assistants, threads, runs and cron jobs. The server injects the checkpointer and store at runtime, so you do not configure them in graph code. — [Agent Server docs](https://docs.langchain.com/langsmith/agent-server)
- **Storage:** core data, checkpoints and the store live in PostgreSQL by default; MongoDB and custom checkpointers are also supported. Redis is used only for signaling, cancellation and streaming pub/sub, and holds no user or run data. — [Agent Server docs](https://docs.langchain.com/langsmith/agent-server)
- **Queue:** "at most 1 run can be executed for a given thread at one time". `N_JOBS_PER_WORKER` defaults to 10. "At least 1 queue worker must listen to the task queue at any time to ensure no runs are orphaned." — [Agent Server docs](https://docs.langchain.com/langsmith/agent-server)
- **Deployment modes:** single host, split API and queue (`queue.enabled: true`), or a distributed runtime. — [Agent Server docs](https://docs.langchain.com/langsmith/agent-server)
- **Execution lifecycle:** the API creates a pending run. A worker takes a lease on it, runs the graph, writes checkpoints and publishes events. Clients receive the events over SSE through `/stream`. — [Agent Server docs](https://docs.langchain.com/langsmith/agent-server)
- **From the post:**
  - Runs can be live or background, and external events call the same API.
  - The Cron/schedules API creates recurring runs or follow-ups created by the agent itself. These runs can start new threads or resume existing ones.
  - Run priority lets interactive work jump ahead of background jobs.
  - Double-texting strategies: reject, enqueue (the default), interrupt, rollback and steer.
  - Interrupts pause runs for approval, and a paused run holds no compute.
  - Clients can disconnect from a stream and rejoin from any surface.
  - A kill switch interrupts all in-flight and queued runs.

  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)

**Cron jobs**
- **Thread-bound crons** (`client.crons.create_for_thread`, `POST /threads/<id>/runs/crons`) keep state between executions. **Stateless crons** (`client.crons.create`, `POST /runs/crons`) start a new thread each time. Every execution receives the same input. — [Cron docs](https://docs.langchain.com/langsmith/cron-jobs)
- "All cron schedules are interpreted in **UTC**." By default, `on_run_completed="delete"` deletes the thread after the run. Setting it to `"keep"` preserves the thread, and `checkpointer.ttl` can then clean threads up. The docs say deleting unused crons is "very important" to avoid unwanted LLM charges. — [Cron docs](https://docs.langchain.com/langsmith/cron-jobs)

**Double texting**
- Double-texting strategies are available only on Agent Server, "not available in the LangGraph open source framework". Enqueue is the default. Interrupt keeps the last checkpoint, but the graph must then handle tool calls that were started and never finished. Rollback discards all progress. The docs list four strategies; the "steer" strategy appears in the blog post and the changelog only (Nov 30–Dec 7, 2026 entry). — [Double texting docs](https://docs.langchain.com/langsmith/double-texting); [Changelog](https://docs.langchain.com/langsmith/changelog)

**Run priority (Beta)**
- Priority is set by a `priority.py` callback with `@priority.assign`, which returns an integer from -5 to 5. It takes effect only when every worker slot is busy, and it is fixed at a thread's first run. Priorities do not age, so low-priority runs can starve. On LangSmith Cloud it currently applies only in the GCP US region. Requirements: `langgraph-api>=0.18.0` and `langgraph-sdk>=0.4.12`. — [Run priority docs](https://docs.langchain.com/langsmith/run-priority)

**Checkpointers, threads and stores (LangGraph open source)**
- The checkpointer gives short-term, thread-scoped memory and is keyed by `thread_id`. The store gives long-term, key-value memory shared across threads. On Agent Server, persistence is handled automatically. — [Persistence docs](https://docs.langchain.com/oss/python/langgraph/persistence)

**Interrupts (human-in-the-loop)**
- `interrupt(value, response_schema=None)` pauses a run, and `Command(resume=...)` resumes it. A run can stay paused indefinitely because the checkpointer holds its state. `response_schema` requires `langgraph>=1.2.12`. Static `interrupt_before`/`interrupt_after` breakpoints are "not recommended" for human-in-the-loop. — [Interrupts docs](https://docs.langchain.com/oss/python/langgraph/interrupts)

**Agent Inbox (archived)**
- Agent Inbox was a UI listing pending interrupts. Its schema:
  - `HumanInterrupt{action_request, config{allow_ignore, allow_respond, allow_edit, allow_accept}, description}`
  - `HumanResponse{type: accept|ignore|response|edit, args}`

  It stored its settings in browser local storage. The repo was archived on Sep 20, 2026. — [agent-inbox](https://github.com/langchain-ai/agent-inbox)

**LangSmith Managed Agents (bundle; Beta)**
- **Project folder:** `instructions.md`, `skills/`, `memory.py`, `identity.py`, `schedules/`, `channels/` and `sandbox/`. You deploy with the `mda` CLI or build in Studio. `define_deep_agent` returns a definition that the managed runtime compiles with its own backend, store and checkpointer; `create_deep_agent` returns an agent where you own all of those. — [Managed Agents overview](https://docs.langchain.com/langsmith/python/managed-deep-agents-overview)
- **Availability:** Beta on LangSmith Cloud, BYOC, and self-hosted LangSmith v0.18 or later. — [Managed Agents overview](https://docs.langchain.com/langsmith/python/managed-deep-agents-overview)
- **Changelog, Nov 16–23, 2026:** "Managed Deep Agents is now available to every organization with LangSmith Deployment access". Sandbox options can also be resolved per run. — [Changelog](https://docs.langchain.com/langsmith/changelog)
- **From the post:**
  - Channels: prebuilt Slack or custom webhooks.
  - Connections: credentials owned by the agent or by the user. OAuth sign-in pauses the run and sends the user an authorization link.
  - Schedules: declared in the project, and also available as the `runtime.schedules` API, which agents can wrap in tools.
  - Managed memory backed by Context Hub.
  - One sandbox per thread, cloned from snapshots. Sandboxes sleep when idle, and an auth proxy injects credentials into requests.

  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)

### Inferences
- To self-host, you could take the open-source pieces (LangGraph with a PostgresSaver and a store, plus Deep Agents) and build cron, a queue, double-texting and priority yourself. Several of these are explicitly features of Agent Server only: double texting, notifications for async subagents, and run priority.
- Agent Inbox is archived, so there is no current LangChain open-source UI for approvals. For a custom UI, its interrupt schema (accept / edit / respond / ignore) is still a useful starting model.

### Gaps
- I found no documentation for the "steer" double-texting strategy, the kill-switch API, or the `runtime.schedules` signature beyond what the blog and changelog say.
- I could not access the separate Managed Agents changelog.

---

## 3. How state, memory (short- vs. long-term), identity and failure recovery are handled

### Takeaway
**Short-term state** is per-thread checkpoints in Postgres. **Long-term memory** is files, such as AGENTS.md, stored in a namespaced store with user, agent and organization scopes. That memory is curated by background "dreaming" or consolidation cron jobs. **Identity** works per environment: requests run as the user, and background work runs as the agent's service identity. **Recovery** relies on checkpoints at super-step boundaries, resuming on another worker, capped retries, timeouts and error handlers. All of this gives *at-least-once* execution, so side effects must be idempotent.

### Cited Findings
**Memory**
- Memory is filesystem-backed, and the agent edits it with `edit_file`. Short-term memory is per-thread checkpoints; long-term memory goes through the store. Memory files load into the system prompt, while skills load on demand. — [Deep Agents memory docs](https://docs.langchain.com/oss/python/deepagents/memory)
- `StoreBackend(namespace=lambda rt: ...)` sets the memory scope:
  - `(rt.server_info.assistant_id,)`: agent-wide.
  - `(rt.server_info.user.identity,)`: per user.
  - `(rt.context.org_id,)`: per organization.
  - `(assistant_id, user.identity)`: per user within one agent.

  — [Deep Agents memory docs](https://docs.langchain.com/oss/python/deepagents/memory)
- **Episodic memory:** checkpointed threads, searched with `client.threads.search(metadata=...)` and `get_history`. — [Deep Agents memory docs](https://docs.langchain.com/oss/python/deepagents/memory)
- **Background consolidation:** a separate agent runs on a cron, for example `0 */6 * * *` with a matching 6-hour lookback. If the cron interval and lookback differ, conversations are either reprocessed or dropped. Writing memory on the hot path adds latency; writing it in the background delays when the memory becomes available. — [Deep Agents memory docs](https://docs.langchain.com/oss/python/deepagents/memory)
- **Memory risks:**
  - Shared, writable memory is a prompt-injection risk. The docs recommend defaulting to user scope and using interrupts to approve sensitive writes.
  - Concurrent writes are last-write-wins.

  — [Deep Agents memory docs](https://docs.langchain.com/oss/python/deepagents/memory)
- "Storing memory is the easy part, since the data structure is usually as simple as a file." The authors say curation "is the hard part". Managed memory includes team-wide agent memory and per-person user memory, plus nightly "dreaming" runs over traces. — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- In the Persistent-Agent template, one Slack bot and deployment serve everyone, but memory, schedules, goals, app connections and browser logins are kept per person. Personal memory does not load in shared channels. Goals are tracked per user and checked in the background, for example hourly until they are done. — [Persistent-Agent repo](https://github.com/langchain-samples/Persistent-Agent)

**Identity**
- **Agent Registry:** permanent IDs, owners, and dev, staging and production environments.
- **Identity:** per environment. User requests run as the user; background work runs as the agent's service identity.
- **Tool Gateway:** holds third-party credentials and checks policy on each call. "Neither the model nor sandboxed code ever sees raw secrets, and revoking an agent's key or adding a block rule cuts off access on the very next call."

  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- `identity.py` in Managed Agents gives "per-caller private threads, memory, and credentials for multi-user deployments." — [Managed Agents overview](https://docs.langchain.com/langsmith/python/managed-deep-agents-overview)

**Recovery from failure**
- **Durable execution:** progress and pending approvals are saved outside the process. Crashed work resumes from the last checkpoint on another worker, and retries are capped. — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- **Durability modes:** `async` (the default) writes after every step; `exit` writes only the final state. — [Agent Server docs](https://docs.langchain.com/langsmith/agent-server)
- **RetryPolicy defaults:** max_attempts=3, initial_interval=0.5s, backoff 2.0, max_interval 128s, with jitter. — [Fault tolerance docs](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)
- **Timeouts:** `run_timeout` and `idle_timeout` (heartbeat-based); async nodes only.
- **Error handlers** can return a `Command` to run saga-style compensation.
- **Graceful drain:** `RunControl().request_drain()` leaves a checkpoint the run can resume from.
- These features require `langgraph>=1.2`.

  — [Fault tolerance docs](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)
- **Execution semantics:** retries give "at-least-once" execution. Checkpoints are written at super-step boundaries, and external side effects are not rolled back. Use idempotency keys derived from durable state. Resuming re-runs the node, as does resuming after an interrupt. — [Fault tolerance docs](https://docs.langchain.com/oss/python/langgraph/fault-tolerance); [Interrupts docs](https://docs.langchain.com/oss/python/langgraph/interrupts)
- After a long pause, the docs say to re-read external state and re-check permissions before running an approved action. — [Interrupts docs](https://docs.langchain.com/oss/python/langgraph/interrupts)
- **Checkpointer choice:** InMemorySaver loses data on restart, so use PostgresSaver in production. Checkpoints grow without bound and need pruning or TTLs. `thread_id` must be under 255 characters when using Postgres. — [Persistence docs](https://docs.langchain.com/oss/python/langgraph/persistence)
- **Open SWE / Robin:** "An unreachable coding sandbox is not silently replaced." Persistent per-thread sandboxes are reused for follow-up work. — [open-swe](https://github.com/langchain-ai/open-swe)

### Inferences
- A platform built on this model needs idempotency keys for every connector that causes side effects, such as deploy, email or payments.
- Its approval UI must handle approvals that go stale, by re-reading state and permissions when the user approves.
- Memory consolidation should run as scheduled jobs per tenant or user.

### Gaps
- No source gave figures for retention, checkpoint storage costs, or limits on run duration. The Managed Agents overview explicitly omits them.

---

## 4. Stated limitations, costs and operational concerns (observability, evals, guardrails)

### Takeaway
LangChain admits that alignment "is by no means a solved problem" and that memory curation is hard. It gives no pricing in the post. Its operational answer is heavy tracing with trajectory views, offline and online evals, LangSmith Engine, and deterministic governance outside the prompt: Tool Gateway, LLM Gateway spend caps, a sandbox that denies outbound traffic by default, and audit logs.

### Cited Findings
- **Limitations stated in the post:**
  - Alignment "is by no means a solved problem."
  - Tool Gateway approvals go to the caller, so unattended runs need an interrupt at the harness level to reach a reviewer.

  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- **Observability:**
  - Traces span agents and subagents, and outcomes that arrive later are attached to them.
  - A trajectory view flattens nested traces into one timeline.
  - AI Search answers plain-English questions about behavior.
  - LangSmith Chat, Insights and Engine; Engine can open PRs and "has analyzed over 120 million traces".
  - **Engine Goals** turn a business outcome into a metric and compare runs that met it against runs that did not.

  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- **Evals:**
  - Offline evals use datasets built from production failures.
  - Online evals score live traffic, tagged by user, surface or environment.

  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- Managed Agents supports opt-in Harbor eval tasks, set up with `mda evals init`. — [Managed Agents overview](https://docs.langchain.com/langsmith/python/managed-deep-agents-overview)
- **Guardrails:**
  - LLM Gateway: model allowlists, redaction, and spend caps, including hourly caps.
  - Sandbox egress denies by default and blocks private and cloud-metadata addresses.
  - Audit logs are available on Enterprise plans only.

  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- **Costs:**
  - The post gives no pricing. It mentions free building for new users through 12/31, a one-month LangSmith Plus trial, and sandboxes that sleep when idle.
  - The Persistent-Agent template requires a LangSmith Plus or Enterprise plan.

  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents); [Persistent-Agent repo](https://github.com/langchain-samples/Persistent-Agent)
- **Cron cost risk:** delete unused crons to avoid "unwanted LLM API charges". — [Cron docs](https://docs.langchain.com/langsmith/cron-jobs)
- **Template safety rules:**
  - Bookings, purchases, sending and deleting all require explicit confirmation.
  - Notes, memory, web pages and tool results are treated as data, not instructions.
  - Secrets must not be stored in memory.
  - There is no automatic fallback between model providers.

  — [Persistent-Agent repo](https://github.com/langchain-samples/Persistent-Agent)
- **Ambient-agent human-in-the-loop patterns:** notify, question and review. The post suggests always requiring review for dangerous actions such as outbound email. It also found Slack a poor channel for approvals, because notifications get lost and responses are limited to messages. — [Ambient agents blog](https://www.langchain.com/blog/introducing-ambient-agents)
- **Open SWE operations:**
  - Approval prompts for workflow files cover only Git pushes that the system detects.
  - Reviewers are not allowed to push.
  - PR chat excludes tools that change things.

  — [open-swe](https://github.com/langchain-ai/open-swe)

### Inferences
- Approvals belong in a dedicated inbox-style UI, not only in chat. LangChain's own experience with Slack supports this.
- Spend caps and per-agent kill switches should be first-class controls for administrators.

### Gaps
- I found no actual dollar prices for Managed Agents, Agent Server or sandboxes.
- The post does not quantify the risk that remains after its guardrails are applied.

---

## 5. Reference implementations / open-source repos

### Takeaway
The current reference is **langchain-samples/Persistent-Agent**: a Slack-based agent on Managed Deep Agents with goals, dreaming and async subagents. **open-swe ("Robin")** is a coding "software factory" built on Deep Agents and LangGraph with per-thread sandboxes. The 2025 references, **agent-inbox** and **executive-ai-assistant**, are both archived.

### Cited Findings
- **Persistent-Agent** (MIT):
  - Behavior is defined in `instructions.md` and `skills/`. A playbook is a skill whose description starts with "Playbook:".
  - Tools come from Tool Gateway MCP "kits" (`TOOLS_MCP_URL`), which each person connects with their own accounts.
  - Slack is set up through `channels/slack.py`, and the agent deploys with `uv run mda deploy`. The default model is `anthropic:claude-opus-5-5`.
  - Screenshots in the repo are from Nov 25, 2026.

  — [Persistent-Agent repo](https://github.com/langchain-samples/Persistent-Agent)
- **open-swe / Robin:**
  - It uses Deep Agents for planning, filesystem, shell, skills and subagents, and LangGraph for durable execution and thread state.
  - Each thread has a persistent Linux sandbox.
  - Recurring work can be scheduled, and `/baby-sit` watches PRs.
  - MCP tools come from Managed Tools kits.
  - Running it as-is requires Managed Deep Agents. The README says it is "Under active development. Expect breaking changes."

  — [open-swe](https://github.com/langchain-ai/open-swe)
- **executive-ai-assistant** (archived Jul 27, 2026):
  - An email executive assistant with modules for triage, calendar, tone and drafts.
  - `setup_cron.py` schedules a cron job that checks for new email.
  - Reflection graphs fill memory, and Agent Inbox is the review UI.

  — [EAIA repo](https://github.com/langchain-ai/executive-ai-assistant)
- **agent-inbox** (archived Sep 20, 2026): a Next.js inbox UI that you point at a deployment URL and graph ID. Its schema is in section 2. — [agent-inbox](https://github.com/langchain-ai/agent-inbox)
- **open_deep_research:** an example deep-research agent built on deepagents. — [Deep Agents blog](https://www.langchain.com/blog/deep-agents)

### Inferences
- For a "vibe platform", Persistent-Agent is the closest blueprint for the agent itself: per-user memory, schedules and connections, with skills as playbooks.
- open-swe is the closest blueprint for agents that write and deploy code, with sandbox-per-thread and PR workflows.
- Neither provides a web UI for end users beyond Slack and GitHub, so the user's platform would need its own UI, such as chat, an inbox for approvals and goals, and an agent registry. It could use the Agent Server thread, run and stream APIs, which support rejoining a stream.

### Gaps
- I did not inspect the source code of Persistent-Agent or open-swe beyond their READMEs, so their internal graph structure is not verified.
- I did not verify whether a maintained successor to Agent Inbox exists.
