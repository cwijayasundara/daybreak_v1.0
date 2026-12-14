# Anthropic guidance on always-on / long-running agents (building blocks for a persistent-agent platform on Claude)

Research date: 2026-12-12. All product names, model names, beta headers and prices are as stated in the sources on that date. Managed Agents, scheduled deployments, memory stores and vaults are **beta**; dreaming and MCP tunnels are **research preview**; Claude Code cloud scheduled tasks are **research preview**.

## Q1. What does "Building always-on agents" define, which patterns does it recommend, and which pitfalls does it warn about?

### Takeaway
Anthropic's article (William Hu, Nov 13, 2026) says an always-on agent is not literally always running. It is a normal agent loop wrapped in five durable primitives: **event inbox, timers, memory, permissions, outbox**. The agent wakes for short "runs", does work, persists state, and sleeps without spending tokens. The main risks it names are permissions (the agent holds user access while unattended), duplicate or conflicting runs, context bloat, and over-messaging users.

### Cited Findings
**Definitions**
- Article metadata: "Building always-on agents: agentic AI architecture", by William Hu (thanks to Rodrigo Olivares and Michael Segner), Nov 13, 2026, Claude Platform, Best practices category — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- An always-on agent is "stateful and proactive". It manages context across sessions and acts without direct supervision, using the same core agent loop as any other agent. Quote: "An always-on agent is not actually 'always on.'" The phrase describes the user experience — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- "Always-on agents run indefinitely, deciding how and when to act across many sessions." — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- Vocabulary — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents):
  - **Run:** one brief work period. The agent gets an event, does the task, and saves what happened.
  - **Session:** the transcript of messages and tool calls. A run works inside a session.
  - **Cycle:** runs separated by long idle periods, with no tokens spent between runs.
  - **Agentic AI architecture:** the system around the loop. It decides when the agent runs, what it can use and remember, what it may do, and how its work reaches people.
- Why now: newer models judge user intent and check-in timing better, and long-horizon work is getting cheaper. On one long-horizon coding benchmark, Opus 5.5 cost 78% less per solved task than Opus 5, versus 40% less on typical workloads — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)

**Primitive 1: event inbox (triggers and event-driven wake-ups)**
- The inbox is a durable list, usually a DB table, that every event source writes to: webhooks, scheduled tasks, background jobs. It has three parts: the durable list, a handler (usually an HTTP endpoint) that writes events, and a worker (usually a background service) that reads them. It tracks per-event status and dedupes by source identifier. Start with one inbox per user — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- Inbox practices — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents):
  - The handler should acknowledge fast. Deeper checks such as prompt-injection screening belong in the run.
  - "The inbox should be the source of truth." A replacement worker can retry an event if the original worker dies (this is the checkpoint/recovery mechanism).
  - "An inbox should only have one active worker at a time," which avoids duplicate or conflicting runs.
  - Batch pending events (for example several rapid user messages) into a single run.
  - For an event that arrives mid-run, choose one of three options: queue it for the next run, fold it into the current run, or interrupt and restart.
  - An event that continues earlier work resumes the existing session. Other events start a new session.

**Primitive 2: timers (scheduling)**
- **Follow-ups** are deadlines the agent sets for itself and are marked done once fired. **Schedules** are recurring and track recurrence: the due time moves to the next occurrence after firing. Timers are stored separately from the inbox — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- A scheduler polls at a fixed interval, finds due timers, updates them, and adds an event to the inbox. You can build it or use a durable execution engine. "Timers never start runs directly." — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)

**Primitive 3: memory and context management**
- Keep memory on durable storage (DB or object store) so it outlives workers. Structure it as a directory of files, as Claude Code auto memory and the Messages API memory tool do. Rule of thumb: store only what the agent cannot look up again, and save a pointer when the information lives in another system — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- Memory types — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents):
  - user instructions, loaded every run
  - user notes (role, preferences, corrections): start with one file, then split into small files behind an index
  - past messages, so the agent does not repeat itself
  - per-task progress files, so new runs can resume
- "Dreaming" reviews past sessions to curate memory: it replaces outdated entries and finds patterns across runs — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- Context: the system prompt, tool definitions and memory files load on every run, so keep that overhead lean and use prompt caching. New sessions start from that overhead plus the triggering events. Existing sessions reload their transcripts. Long sessions can be compacted or replaced, and both lose detail, so persist important facts to memory first — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)

**Primitive 4: permissions (human approval and sandboxing)**
- The article calls permissions the highest-risk component, because runs hold the user's access and operate unattended. Every tool call is allowed, blocked, or sent for approval — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- Credentials: the recommended pattern is an external proxy that injects credentials into outgoing requests, so the agent never handles them — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- **Auto mode**, derived from Claude Code auto mode: classifiers review higher-risk actions and block dangerous ones so the agent can look for a safer route. Human review is still needed for the most important decisions — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- **Deferred tool calls** — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents):
  - A hook defers the call, the run ends, and the session is saved mid-call.
  - The request is shown to the user, for example through an MCP Apps interactive card.
  - The user's answer comes back as an inbox event that resumes the session.
  - The worker handles other events in the meantime.

**Primitive 5: outbox**
- The outbox holds finished work until delivery: users get outcomes, not live step-by-step streams. A run ends one of three ways: a message goes to the outbox, nothing is sent, or a deferred tool call asks the user — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- A simple "send" tool is enough for most agents. You need a formal outbox and a dispatcher (a background service) to pace messages or recover from errors — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- Recommended posture: "it's better for the agent to start quiet and then earn more of the user's attention over time." Tune message volume with evals — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)

**How the pieces fit together** — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
1. A timer or inbox event starts a run.
2. The worker opens a new or existing session.
3. The agent reads memory, acts within its permissions, and writes memory back.
4. It pushes a row to the outbox, and the dispatcher delivers it.
5. Replies return as inbox events, and a run can set new timers.

**Managed option named in the article** — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- Claude Managed Agents (beta) can host memory, or you self-host it. Memory stores are synced, versioned, and can be read-only.
- The harness, sandbox and session log are decoupled: a failed sandbox is replaced, and a failed harness resumes from the last log event.
- A vault holds credentials. Permission policies catch dangerous actions and support deferring calls.
- Scheduled deployments supply schedule timers and start sessions directly, bypassing the inbox. **You still build follow-up timers, the inbox and the outbox if you need them.**

**Other guidance** — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- Start with a single agent. Split into several agents only when the task is broad enough to justify the extra tokens.
- Build evals to tune how often the agent messages users.

**Pitfalls the article warns about (summarised)** — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents)
- multiple workers on one inbox
- slow handlers that do heavy checks
- timers that start runs directly instead of going through the inbox
- storing data that can be looked up again
- bloated per-run overhead
- losing facts to compaction
- handing the agent raw credentials
- relying on auto mode for the highest-stakes decisions
- over-messaging users

### Inferences
- The five primitives map cleanly onto a platform backend: an inbox table with a single-worker lease per user or agent, a timers table plus a scheduler, a memory store per user or agent, a policy engine plus approval UI, and an outbox plus dispatcher. The approval UI and outbox feed are natural first-class screens for a user-facing UI.
- Managed Agents covers memory, sandbox, session durability, credentials, permission checks and cron schedules. A platform builder still owns the inbox (webhooks/events), follow-up timers, the outbox/notification layer and the end-user UI.

### Gaps
- The article gives no rate limits, quotas or prices. Its only figures are the 78% and 40% cost reductions.
- The linked "Building effective agent automations" and "Automating eval design" posts on claude.dev, and "Auto mode in production", were not fetched.

## Q2. Which Anthropic products and APIs support this, with capabilities, limits and pricing?

### Takeaway
The main hosted building block is **Claude Managed Agents** (beta header `managed-agents-2026-04-01`). It provides agents, environments (cloud or self-hosted sandbox), durable sessions and events, memory stores, vaults, permission policies (`auto`/`always_ask`/`always_allow`), scheduled deployments, webhooks, budgets, multi-agent threads, and dreams (preview). It is billed as tokens plus **$0.08 per session-hour of `running` time**.

For self-hosting the loop, the **Claude Agent SDK** (Python/TypeScript, which runs the Claude Code binary) plus a `SessionStore` is the path. Lower-level Messages API primitives are the memory tool, compaction and context editing. Claude Code cloud scheduled tasks (formerly "routines") are a lighter, developer-facing scheduler.

### Cited Findings
**Claude Managed Agents: overview**
- Managed Agents is a "pre-built, configurable agent harness that runs in managed infrastructure", "best for long-running tasks and asynchronous work". It has built-in prompt caching and compaction — [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview)
- Core concepts — [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview):
  - **Agent:** model, system prompt, tools, MCP servers, skills
  - **Environment:** an Anthropic cloud sandbox or a self-hosted sandbox
  - **Session:** a running instance
  - **Events:** user turns, tool results, status updates, streamed over SSE. Server-side history can be fetched in full, and you can steer or interrupt a session mid-run.
- Built-in tools: Bash; file read/write/edit/glob/grep; web search and fetch (with optional domain allow/block lists); MCP servers — [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview)
- Use cases listed — [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview):
  - long-running execution (minutes to hours)
  - cloud sandboxes
  - self-hosted sandboxes, or the whole service self-hosted
  - stateful sessions with persistent filesystems
  - cron scheduled execution
- Status and availability — [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview):
  - Beta, available on the Claude API, Amazon Bedrock, Claude Platform on AWS, and Claude Models on Google Cloud (Anthropic managed). Endpoints: `/v1/agents`, `/v1/sessions`, `/v1/environments`.
  - Enabled by default for all API accounts.
  - Supported models include claude-opus-5-5, claude-sonnet-5-5, claude-haiku-5-5, claude-fable-5-x, claude-mythos-5-x and several 4.x models.
- Data handling: Managed Agents is **not eligible for ZDR or HIPAA BAA**, except self-hosted Managed Agents under Legacy ZDR. Sessions are stateful and transcripts persist until deleted — [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview)
- Rate limits per organization: create endpoints 300 requests/min, read endpoints (retrieve, list, stream) 1,200 requests/min. Org spend and usage-tier limits also apply — [Managed Agents reference](https://platform.claude.com/docs/en/managed-agents/reference)
- Branding: partners may say "Claude Agent" or "{YourAgentName} Powered by Claude". They must not say "Claude Code" or "Claude Cowork" agent — [Managed Agents reference](https://platform.claude.com/docs/en/managed-agents/reference)
- Event types — [Managed Agents reference](https://platform.claude.com/docs/en/managed-agents/reference):
  - user events: `user.message`, `user.interrupt`, `user.tool_confirmation`, `user.custom_tool_result`, `user.define_outcome`
  - agent events: `agent.tool_use`, `agent.mcp_tool_use`, `agent.thread_context_compacted`
  - session events: `session.status_idle` (with `stop_reason`), `session.status_rescheduled` (automatic retry after transient errors), `session.usage` (cumulative cost and budget)
  - multi-agent thread events and `workflow_run.*` events
- Webhooks cover session status, `session.budget_reached`, vault and credential lifecycle (including `vault_credential.refresh_failed`), agent lifecycle, and deployment and deployment-run events — [Webhooks](https://platform.claude.com/docs/en/managed-agents/webhooks)

**Scheduled deployments (schedule timers)**
- A deployment starts sessions autonomously on a POSIX cron `expression` plus an IANA `timezone`, at minute granularity. It requires agent and environment configuration plus at least one initial event (`user.message` or `user.define_outcome`). Optional resources: files, GitHub repo, memory stores, vaults — [Scheduled deployments](https://platform.claude.com/docs/en/managed-agents/scheduled-deployments)
- Execution timing — [Scheduled deployments](https://platform.claude.com/docs/en/managed-agents/scheduled-deployments):
  - Jitter of up to 15% of the interval (minimum 5 s, maximum 9 min).
  - DST: times that do not exist on spring-forward days are skipped, and repeated times on fall-back days fire twice.
  - Maximum of 1,000 scheduled deployments per organization.
- A per-run `budget` is copied to each session (a "2000" cap is about $20 per run), and the session pauses with `budget_reached` — [Scheduled deployments](https://platform.claude.com/docs/en/managed-agents/scheduled-deployments)
- Lifecycle — [Scheduled deployments](https://platform.claude.com/docs/en/managed-agents/scheduled-deployments):
  - Pause, unpause, archive, and manual `run`. Missed triggers are not backfilled.
  - Every attempt creates a `deployment_run` record. Errors include `session_rate_limited_error` (not retried; the schedule tries again at the next occurrence), `environment_archived_error` and `agent_archived_error`. Unrecoverable errors auto-pause the deployment.
  - A retired model makes the next trigger fail and the deployment pause.
- Launch post (June 9, 2026) — [What's new in Managed Agents](https://claude.com/blog/whats-new-in-claude-managed-agents):
  - Scheduled deployments and vaults went to public beta.
  - Customer examples: Rakuten (scheduled reports, log monitoring), Actively AI, Ando (follow-ups and reminders; "Most of our users prefer to work with fewer agents rather than many"), Notion, Browserbase, KERNEL, Milana.

**Memory stores (Managed Agents)**
- A workspace-scoped collection of text documents, mounted in the sandbox at `/mnt/memory/<slug>/` and accessed with ordinary file tools. A note describing each mount is added to the system prompt automatically — [Managed Agents memory](https://platform.claude.com/docs/en/managed-agents/memory)
- Every change creates an immutable memory version, which gives an audit trail and point-in-time recovery — [Managed Agents memory](https://platform.claude.com/docs/en/managed-agents/memory)
- Limits — [Managed Agents memory](https://platform.claude.com/docs/en/managed-agents/memory):
  - 100 kB (about 25k tokens) per memory
  - 10,000 memories per store
  - 8 stores per session
  - `instructions` capped at 4,096 characters
- Stores attach only at session creation. Memory store API calls use the beta header `agent-memory-2026-07-22`; sending it together with `managed-agents-2026-04-01` returns 400 — [Managed Agents memory](https://platform.claude.com/docs/en/managed-agents/memory)
- Access defaults to `read_write`; `read_only` is enforced at the filesystem level. Warning: with untrusted input, a prompt injection could write malicious content that later sessions read as trusted memory, so use `read_only` for reference material. Suggested layout: one shared read-only store plus a store per user, team or project — [Managed Agents memory](https://platform.claude.com/docs/en/managed-agents/memory)

**Dreams (research preview)**
- An asynchronous job that reads a memory store plus 1–100 past sessions and produces a **new** reorganized store: duplicates merged, stale entries replaced, insights surfaced. The input store is never modified. Takes minutes to a few hours. Optional `instructions` steer it. Beta headers: `managed-agents-2026-04-01, dreaming-2026-04-21`. Access by request — [Dreams](https://platform.claude.com/docs/en/managed-agents/dreams)

**Messages API primitives (for a self-built loop)**
- **Memory tool** (`memory_20250818`) — [Memory tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool):
  - Stable, ZDR-eligible, client-side: Claude requests file operations under `/memories` and your application executes them against your own storage.
  - Available on all Claude 4 and later models.
  - SDK helpers: `BetaAbstractMemoryTool` (Python/C#), `betaMemoryTool` (TS), `BetaLocalFilesystemMemoryTool`.
- **Compaction** — [Compaction](https://platform.claude.com/docs/en/build-with-claude/compaction):
  - Server-side summarisation of older turns.
  - "On demand" (beta `compact-2026-09-04`, top-level `compaction` parameter) can keep recent turns verbatim and run in the background.
  - "At a token threshold" lets the API compact automatically.
  - Context editing clears old tool results or thinking blocks by rule.

**Claude Agent SDK (self-hosted loop)**
- "The same tools, agent loop, and context management that power Claude Code, programmable in Python and TypeScript." Capabilities: built-in tools, hooks, subagents, MCP, permissions, sessions (resume and fork), skills, commands and memory loaded from `.claude/`, plugins — [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)
- Third-party products may not offer claude.ai login or rate limits unless approved, so use API keys — [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)
- Hosting model — [Agent SDK hosting](https://code.claude.com/docs/en/agent-sdk/hosting):
  - Each session is a `claude` CLI subprocess with local JSONL transcripts that do not survive container restarts.
  - Four patterns: ephemeral; long-running (persistent containers serving email, Slack or similar streams); **hybrid** (ephemeral containers that hydrate from a `SessionStore` and spin down when idle — "required for this pattern, not optional"); and multi-agent container.
- Headless use: `claude -p` with `--output-format json` drives the same loop from other languages — [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)

**Claude Code cloud scheduled tasks (formerly "routines")**
- A saved Claude Code configuration (prompt, repos, connectors) that runs on Anthropic cloud infrastructure or a self-hosted environment — [Scheduled tasks docs](https://code.claude.com/docs/en/routines)
- Triggers: **Schedule** (recurring or one-off), **API** (HTTP POST with a bearer token), **GitHub** events — [Scheduled tasks docs](https://code.claude.com/docs/en/routines)
- Status and plans: research preview. Available on Pro, Max, Ultra, Team and Enterprise. Managed at claude.ai/code/routines or with `/schedule`. Org owners can toggle it off — [Scheduled tasks docs](https://code.claude.com/docs/en/routines)
- Example uses: backlog grooming, alert triage that opens draft PRs, deploy verification, docs drift — [Scheduled tasks docs](https://code.claude.com/docs/en/routines)

**Pricing (USD)** — [Pricing docs](https://platform.claude.com/docs/en/about-claude/pricing)
- Managed Agents is billed on tokens plus **session runtime at $0.08 per session-hour**, metered to the millisecond, and only while the session is `running`. Idle time (waiting for a message or tool confirmation), rescheduling and terminated time are free.
- Session runtime replaces code-execution container-hour billing.
- Worked example: a 1-hour Opus 5.5 session with 50k input and 15k output tokens costs $0.58.
- Self-hosted Managed Agents: contact Anthropic. On Bedrock, AWS bills.
- Token prices per MTok (input/output): Opus 5.5 $4/$20; Sonnet 5.5 $2/$10; Haiku 5.5 $0.10/$0.50 (prompts up to 100k tokens); Opus 5 $5/$25; Fable 5.2 $8/$40.
- Cache hits on Opus 5.5 and Sonnet 5.5 cost 0.05x base input; the standard multiplier is 0.1x. The Batch API is 50% off.
- Claude 4.7+ models use a tokenizer that produces about 30% more tokens.
- Code execution (outside Managed Agents) is free with web search or fetch. Otherwise it is 1,550 free hours per month, then $0.05 per container-hour. Web fetch has no extra charge.
- Permission-policy `auto` checks are not billed on Anthropic-hosted Managed Agents — [Permission policies](https://platform.claude.com/docs/en/managed-agents/permission-policies)

**Agent Skills and MCP**
- Skills (folders with `SKILL.md`) are supported in Claude.ai, Claude Code, the Agent SDK and the Claude Developer Platform. Managed Agents agents are configured with "tools, MCP servers, and skills" — [Agent Skills post](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills); [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview)

### Inferences
- **Cost:** for an always-on platform the dominant cost is tokens, not runtime ($0.08/hour, and idle time is free). Prompt caching of the fixed per-run overhead (system prompt, tools, memory index) matters a lot given the 0.05x cache-hit price on Opus/Sonnet 5.5.
- **Model choice:** a tiered approach looks well suited — Haiku 5.5 for triage and inbox screening, Sonnet or Opus 5.5 for runs. This is inferred from the routing pattern in "Building effective agents" combined with current prices.
- **Compliance:** the lack of ZDR and HIPAA eligibility is a material constraint for regulated enterprise data. Self-hosted Managed Agents or the Agent SDK would be the route there.

### Gaps
- No public price for self-hosted Managed Agents.
- The concurrent-sessions-per-org cap and session max duration were not found in the pages fetched.
- The "Keep agents working while they wait for tools" (async tools, Dec 9, 2026) post and the async-tools docs were not fetched.
- Claude Code GitHub Actions docs were not fetched.
- The MCP connector (Messages API) and Skills API pages were not fetched directly.

## Q3. Related Anthropic engineering posts and their key takeaways

### Takeaway
The posts agree on a few lessons:
- Keep harnesses simple and model-driven.
- Treat context as a scarce budget: use just-in-time retrieval, compaction, notes and subagents.
- Make state external and durable: progress files, git, event logs, memory stores.
- Use progressive disclosure for tools and skills, including MCP exposed as code.
- Decouple the brain (harness) from the hands (sandbox) and from the session log, so each can fail and be replaced independently.

### Cited Findings
**"Building effective agents" (Erik S. & Barry Zhang, Dec 19, 2024)**
- Workflows are "orchestrated through predefined code paths". Agents "dynamically direct their own processes and tool usage" — [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
- Five workflow patterns: prompt chaining, routing, parallelization (sectioning and voting), orchestrator-workers, evaluator-optimizer — [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
- Core advice — [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents):
  - Start simple. Use the API directly before frameworks.
  - Pause for human feedback at checkpoints, and set stopping conditions such as a max-iteration count.
  - Sandbox testing matters because errors compound.
- Three principles: simplicity, transparency (show the plan), and careful agent-computer-interface (ACI) and tool design ("poka-yoke" your tools) — [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)

**"Effective context engineering for AI agents" (Sep 29, 2025)**
- Context is "a finite resource with diminishing marginal returns" because of context rot and the n² attention budget. Goal: "the smallest set of high-signal tokens" — [Context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- Retrieval: just-in-time (lightweight identifiers loaded by tools), progressive disclosure, or a hybrid (CLAUDE.md up front plus glob/grep) — [Context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- Long-horizon techniques: compaction (Claude Code keeps decisions, open bugs and the 5 most recent files), structured note-taking (NOTES.md, to-dos), and sub-agents that return 1–2k-token summaries — [Context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- Pitfalls: bloated or overlapping tool sets, laundry-list prompts, over-aggressive compaction, relying on bigger windows — [Context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)

**"Effective harnesses for long-running agents" (Justin Young, Nov 26, 2025)**
- Two failure modes — [Harnesses post](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents):
  - The agent one-shots the task and runs out of context, leaving half-built undocumented work.
  - A later session sees progress and declares the job done.
  - Compaction alone was not enough for Opus 4.5.
- Pattern — [Harnesses post](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents):
  - An **initializer agent** writes `init.sh`, `claude-progress.txt`, an initial git commit, and a JSON feature list (200+ features with `passes:false`). JSON was chosen because models are less likely to overwrite it than Markdown.
  - A **coding agent** then does one feature per session, commits, and updates progress.
  - The two differ only in their initial prompt.
- Session startup routine: `pwd`, read the git log and progress file, pick the top unfinished feature, run `init.sh` plus a basic end-to-end check — [Harnesses post](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)
- End-to-end browser testing (Puppeteer MCP) "dramatically improved performance" versus marking features done after unit or curl tests — [Harnesses post](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)

**"Scaling Managed Agents: Decoupling the brain from the hands" (Lance Martin, Gabe Cemaj, Michael Cohen, Apr 8, 2026)**
- Three virtualised components — [Managed Agents engineering post](https://www.anthropic.com/engineering/managed-agents):
  - **session**: a durable append-only event log
  - **harness**: a stateless loop
  - **sandbox**: disposable "cattle"
- Interfaces: `execute(name,input)`, `provision`, `wake(sessionId)`, `getSession`, `emitEvent`, `getEvents` — [Managed Agents engineering post](https://www.anthropic.com/engineering/managed-agents)
- Failure handling: a crashed harness resumes from the last event, and a sandbox failure becomes a retryable tool error — [Managed Agents engineering post](https://www.anthropic.com/engineering/managed-agents)
- Decoupling cut p50 time-to-first-token by about 60% and p95 by over 90% — [Managed Agents engineering post](https://www.anthropic.com/engineering/managed-agents)
- Credentials never live in the sandbox: "The harness is never made aware of any credentials." Git tokens are used at clone time, and MCP calls go through a proxy that pulls from a vault — [Managed Agents engineering post](https://www.anthropic.com/engineering/managed-agents)
- Harness assumptions go stale as models improve (for example, context resets added for Sonnet 4.5's "context anxiety" became dead weight on Opus 4.5). Irreversible context pruning can lose needed information, so keep the full log outside the window — [Managed Agents engineering post](https://www.anthropic.com/engineering/managed-agents)

**"The components of agent memory" (Lance Martin, Nov 6, 2026)**
- Memory hierarchy: transcripts (searchable log), then memory notes and representations (for example wikis), then a small injected context. "The top layer of the memory hierarchy has to stay relatively small." — [Components of agent memory](https://www.anthropic.com/research/components-of-agent-memory)
- CL-Bench 1.0, baseline versus with a memory store — [Components of agent memory](https://www.anthropic.com/research/components-of-agent-memory):

  | Model | Baseline | With memory |
  |---|---|---|
  | Opus 5.5 | 0.655 | 0.838 |
  | Sonnet 5.5 | 0.644 | 0.833 |
  | Opus 5 | 0.564 | 0.828 |
  | Sonnet 4.6 | 0.330 | 0.364 |

- Tell Claude what memory is *for*, not how to use it. Prescriptive rules such as "record only failures" hurt stronger models (Opus 5 lost 0.234 of its memory gain) — [Components of agent memory](https://www.anthropic.com/research/components-of-agent-memory)
- Pokémon test of salience — [Components of agent memory](https://www.anthropic.com/research/components-of-agent-memory):
  - Sonnet 3.7 wrote 413 files and got 1 badge.
  - Fable 5 wrote 10 files and got 4 badges.
- Dreaming fixed a wrong memory that had caused looping. Wiki plus search beat search alone (61% vs 53%) and saved about 20k tokens per question — [Components of agent memory](https://www.anthropic.com/research/components-of-agent-memory)
- Concurrent agents writing to a shared table lost 72% of facts. One page per entity kept 100% — [Components of agent memory](https://www.anthropic.com/research/components-of-agent-memory)
- Claude Code auto memory loads only the first 200 lines or 25 KB of `MEMORY.md` — [Components of agent memory](https://www.anthropic.com/research/components-of-agent-memory)

**"Equipping agents for the real world with Agent Skills" (Barry Zhang, Keith Lazuka, Mahesh Murag, Oct 16, 2025)**
- Skills are "organized folders of instructions, scripts, and resources" with a `SKILL.md` (YAML `name` and `description`) — [Agent Skills post](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)
- Three-level progressive disclosure: metadata in the system prompt, then the full SKILL.md when relevant, then linked files and scripts on demand — [Agent Skills post](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)
- One general agent plus composable skills replaces many bespoke agents — [Agent Skills post](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)
- Became an open standard (agentskills.io) on Dec 18, 2025 — [Agent Skills post](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)
- Practices: start from evals, split large skills, and write the `name`/`description` carefully — [Agent Skills post](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)

**"Code execution with MCP" (Adam Jones & Conor Kelly, Nov 4, 2025)**
- Present MCP servers as code APIs (a filesystem tree like `./servers/<server>/<tool>.ts`) that the agent discovers and calls from code. A Drive-to-Salesforce workflow fell from about 150k to about 2k tokens (98.7% saving) — [Code execution with MCP](https://www.anthropic.com/engineering/code-execution-with-mcp)
- Other benefits — [Code execution with MCP](https://www.anthropic.com/engineering/code-execution-with-mcp):
  - filter large results in code
  - loops and polling in code
  - PII tokenisation so raw data never reaches the model
  - workspace files for state
  - saving working code as reusable skills
- Caveat: it requires a secure sandbox with resource limits and monitoring — [Code execution with MCP](https://www.anthropic.com/engineering/code-execution-with-mcp)

### Inferences
- For a "vibe"-style platform exposing many enterprise MCP servers, the combination of skills (packaged workflows such as "create app", "deploy to env") and code-execution-style progressive tool disclosure is Anthropic's recommended way to scale to hundreds of tools without context blowup.
- The harnesses-post pattern (initializer, feature list, progress file, git, e2e test) is directly reusable for "build a new app" agents that span many runs.

### Gaps
- "Harness design for long-running apps", "Writing tools for AI agents", "Multi-agent research system", "Advanced tool use" and "Unhobbling agent harnesses" (Dec 8, 2026) are referenced but were not fetched.

## Q4. Security and governance recommendations (permissions, prompt injection, credentials)

### Takeaway
Anthropic's consistent stance:
- **Credentials stay outside the agent's boundary.** Use proxy or egress injection, vault placeholders, and per-host allowlists.
- **Gate every tool call by policy.** Use allow, ask or deny, with classifier "auto" for the middle ground.
- **Require a human approval for high-stakes actions**, because auto mode "is not a human checkpoint".
- **Assume prompt injection.** Keep memory read-only where possible, and do not treat relayed end-user text as trusted intent.
- **Give agents their own scoped, auditable identities** rather than acting as the user.

### Cited Findings
**Threat model and deployment hardening**
- Threat model: prompt injection or model error. Defense in depth — [Secure deployment](https://code.claude.com/docs/en/agent-sdk/secure-deployment):
  - security boundaries (put credentials outside the agent's boundary and inject keys through a proxy)
  - least privilege: mount only needed directories, read-only where possible; restrict network through a proxy; inject credentials; drop Linux capabilities
- Isolation options — [Secure deployment](https://code.claude.com/docs/en/agent-sdk/secure-deployment):

  | Option | Isolation | Overhead |
  |---|---|---|
  | sandbox-runtime (bubblewrap / sandbox-exec plus proxy) | good | very low |
  | Docker | setup-dependent | — |
  | gVisor | excellent | medium/high |
  | Firecracker/QEMU VMs | excellent | high |

**Vaults (credentials)**
- Vaults are per-end-user credential collections referenced by ID at session creation — [Vaults](https://platform.claude.com/docs/en/managed-agents/vaults)
- Credential types — [Vaults](https://platform.claude.com/docs/en/managed-agents/vaults):
  - MCP credentials (`mcp_oauth` with automatic refresh, `static_bearer`, `wag` workload authorization grants)
  - `environment_variable` secrets held in the sandbox as opaque placeholders, substituted at egress only for `allowed_hosts`. "The agent never sees the secret value."
- Secret fields are write-only. Vaults are workspace-scoped, so any key with workspace access can reference them. Delete to revoke — [Vaults](https://platform.claude.com/docs/en/managed-agents/vaults)
- Narrowest setting: `injection_location` header-only, because request bodies are assembled from agent content — [Vaults](https://platform.claude.com/docs/en/managed-agents/vaults)
- Running sessions pick up rotated keys on their next call — [What's new in Managed Agents](https://claude.com/blog/whats-new-in-claude-managed-agents)

**Permission policies (Managed Agents)**
- Three policies — [Permission policies](https://platform.claude.com/docs/en/managed-agents/permission-policies):
  - `auto`: the server allows, denies or asks
  - `always_ask`
  - `always_allow`
- API defaults: the agent toolset and custom tools are `always_allow`; MCP toolsets are `always_ask`. Per-tool overrides go in `configs` — [Permission policies](https://platform.claude.com/docs/en/managed-agents/permission-policies)
- `auto` denials cannot be overridden by the client. Each tool-use event records `evaluated_permission` and `evaluation.reason_code` for audit — [Permission policies](https://platform.claude.com/docs/en/managed-agents/permission-policies)
- Prompt-injection caveat: relayed untrusted end-user text in `user.message` "counts as your intent" and can lead `auto` to allow a call. Use `always_ask` on tools an end user shouldn't run unreviewed — [Permission policies](https://platform.claude.com/docs/en/managed-agents/permission-policies)
- "`auto` is not a human checkpoint." — [Permission policies](https://platform.claude.com/docs/en/managed-agents/permission-policies)
- Approval flow — [Permission policies](https://platform.claude.com/docs/en/managed-agents/permission-policies):
  - The session emits a tool-use event with `evaluated_permission: "ask"`, then `session.status_idle` with `stop_reason: requires_action`.
  - The client replies with `user.tool_confirmation` (`allow`/`deny` plus `deny_message`).
  - Idle time while waiting is not billed ([Pricing](https://platform.claude.com/docs/en/about-claude/pricing)). This is the hosted equivalent of the article's deferred tool call.

**Hooks (Claude Code / Agent SDK)**
- `PreToolUse` can return `permissionDecision: "deny"`; `PermissionRequest` and `PermissionDenied` hooks exist. "A hook can deny a call but silence doesn't approve one." — [Hooks docs](https://code.claude.com/docs/en/hooks)
- The article links a "defer a tool call for later" hook section — [Anthropic article](https://claude.com/resources/articles/building-always-on-agents). Its contents were not visible in the fetched copy.

**Claude Code auto mode (John Hughes, Mar 25, 2026)**
- Motivation: users approved 93% of permission prompts, which causes approval fatigue — [Auto mode post](https://www.anthropic.com/research/claude-code-auto-mode)
- Design — [Auto mode post](https://www.anthropic.com/research/claude-code-auto-mode):
  - A server-side prompt-injection probe scans tool outputs.
  - A two-stage transcript classifier runs on Sonnet 4.6: a fast yes/no stage, then chain-of-thought.
  - The classifier is "reasoning-blind": it sees only user messages and tool calls.
  - Three tiers: allowlist; in-project edits; classifier for shell, web, external tools, subagents and out-of-project file operations.
  - More than 20 default block rules: destroy or exfiltrate, degrade security, cross trust boundaries, bypass review.
- Results — [Auto mode post](https://www.anthropic.com/research/claude-code-auto-mode):
  - 0.4% false-positive rate on real traffic
  - 17% false-negative rate on real overeager actions
  - 5.7% false-negative rate on synthetic exfiltration
- Behaviour on denial: the agent gets the reason and tries another path. After 3 consecutive or 20 total denials it escalates to a human; headless mode terminates instead. Auto mode is "not a drop-in replacement for careful human review on high-stakes infrastructure." — [Auto mode post](https://www.anthropic.com/research/claude-code-auto-mode)

**Memory and skills**
- Default `read_write` memory plus untrusted input risks persistent injection into future sessions. Use `read_only` stores — [Managed Agents memory](https://platform.claude.com/docs/en/managed-agents/memory)
- Memory tool handlers must block path traversal (`/memories/../../secrets.env`), strip sensitive data, cap file sizes and expire old files — [Memory tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool)
- Install skills only from trusted sources, and audit bundled scripts and network calls — [Agent Skills post](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)

**Agent identity (Claude Tag article, Noah Zweben, Jun 24, 2026)**
- Move from "act as the user" to an **agent identity**: admin-provisioned service accounts with per-channel or compartment scopes ("what can this agent do in this compartment?") — [Agent identity article](https://claude.com/resources/articles/agent-identity-access-model)
- Controls — [Agent identity article](https://claude.com/resources/articles/agent-identity-access-model):
  - credentials injected at the network boundary
  - outbound traffic blocked to non-allowed hosts
  - audit logs of every routine, memory write and network call
  - revoking one identity removes access everywhere
- Roadmap: just-in-time credential grants for single sensitive actions — [Agent identity article](https://claude.com/resources/articles/agent-identity-access-model)

**Data governance**
- Managed Agents is not ZDR or HIPAA eligible. Sessions persist until deleted, and sessions and files can be deleted through the API — [Managed Agents overview](https://platform.claude.com/docs/en/managed-agents/overview)

### Inferences
- A multi-user "vibe" platform should combine several controls:
  - per-user (or per-team) vaults
  - per-user read-write memory plus shared read-only stores
  - MCP toolsets left at `always_ask` for write or deploy tools, with `auto` for read tools
  - an approvals inbox in the UI that maps to `user.tool_confirmation`
  - agent service identities scoped per project or environment, rather than end users' personal tokens
- Deploy-to-production actions match auto mode's default block categories (production deploys, bypassing review), so they should always require explicit human approval.

### Gaps
- The exact deferred-tool-call hook semantics in Claude Code were not visible in the fetched hooks page.
- The articles "Auto mode in production" and "Enterprise guide to securing coding agents" were not fetched.
- No Anthropic guidance was found on multi-tenant isolation inside Managed Agents beyond workspace-scoped vaults and stores. The Agent SDK hosting page has a multi-tenant section that was only partly read.
