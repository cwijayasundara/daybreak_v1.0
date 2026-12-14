# Platform architecture and UI patterns for a "Vibe"-style internal app platform with persistent agents

Research date: 2026-12-12. Primary sources were preferred; where only secondary or vendor sources were available, this is flagged. Note that several of the key primary sources were published only days before this research (Uber Vibe, 10 Dec 2026; LangChain persistent agents, 8 Dec 2026).

## Infrastructure: MCP gateways/registries, sandboxes, durable execution, app hosting/promotion, secrets, observability

### Takeaway
The reference architecture that the sources converge on has five parts:
1. An MCP gateway in front of every enterprise system, acting with the end user's identity.
2. A skills registry.
3. A durable, event-driven agent runtime in which agents sleep between runs and hold no compute while idle.
4. Isolated sandboxes for building and testing, plus per-app staging slots that are promoted to production.
5. OTel-based tracing.

Uber Vibe is the clearest production proof point for the MCP + skills + staging + identity-inheritance half. The always-on design from Anthropic and LangChain covers the persistent-agent half: an inbox, timers, memory, a credential proxy, and an outbox.

### Cited Findings

**Uber Vibe (primary: Uber Engineering blog, Jason Varbedian, published 10 Dec 2026)**
- Vibe is an internal platform where employees build apps and agentic workflows with AI agents. It is internal-only, and every app runs behind Uber's employee identity system — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- The Vibe MCP server is at once the web server, MCP router, skill host, test harness, observability system, access-control layer, and host for utility tools. The blog calls it "AI-native": everything can be done through MCP tools — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Any agent that can load skills and call MCP tools can build Vibe apps. The blog names no specific agent. Vibe once exposed 66 tools — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Skills cover database persistence/schema, frontend code, and access controls. The skills "have shrunk over time" and now mainly point agents to tools, context, and examples — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Calls to internal services go through Uber's MCP Gateway with the identity of the person using the app. Each service applies its own permissions, Vibe apps hold no credentials for company data, and calls without a verified person are refused. As a result, two users of the same app can see different data — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/); [ZenML LLMOps DB summary](https://www.zenml.io/llmops-database/an-internal-platform-for-agent-built-applications)
- One of the stated lessons is "permissions must be inherited": reusing existing identity and permissions avoids building a second permission system for AI — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Storage and versioning:
  - App files live in Terrablob, Uber's blob store. Each app has a `meta.json` (owner, name, visibility) and a `head.json` (pointers to the live version and the staging slots) — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
  - Each app has 11 staging slots, each with its own URL and test data — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
  - Versioning supports push-to-staging, version comparison, and rollback. A rollback republishes an old version as a new one — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
  - Apps can sync to git, and an owner can "graduate" an app so production ships only from releases built from the main branch — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Before publishing, the agent tests the staging version end to end in a headless browser. Owners maintain a `spec.md` describing expected behavior — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/); [ZenML summary](https://www.zenml.io/llmops-database/an-internal-platform-for-agent-built-applications)
- Scheduled data refreshes run as Apache Airflow jobs, with the agent writing the SQL and pipeline. These replaced earlier live queries, which timed out — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Shared components (sortable table, chart, metric card), style guides, and built-in observability, alerts, and analytics are provided to every app — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Scale (company-reported): more than 30,000 apps, more than 7,500 used weekly, and more than 25,000 users since April 2026. Builders grew from 333 to 6,181 between May and November 2026, and more than half work outside Engineering — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Listed as "What's next": sharing apps outside Uber, serverless backends, and "longer-running, scheduled, or event-triggered agentic workflows". In other words, persistent agents are Uber's own stated next step — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Uber's broader agent platform (secondary: Port newsletter)**
- An automated crawler turns an internal API into an agent-ready MCP tool with one config change. SaaS tools such as Google, Slack, and Jira go through the same gateway, which "handles the login handshake" — [Port newsletter](https://newsletter.port.io/p/how-uber-built-a-software-factory)
- Uber replaced the full tool list with a single discover-and-call tool, compacted responses, and added a script-writing mode for the heaviest cases. Together these cut token use by more than 40%, with over 1,000 tools reachable — [Port newsletter](https://newsletter.port.io/p/how-uber-built-a-software-factory)
- Skills registry: 2,500 skills with automated lint and review, and more than 20,000 skill runs per day feeding usage traces and evals back to skill owners — [Port newsletter](https://newsletter.port.io/p/how-uber-built-a-software-factory)
- "Every call is also tagged to a project, a user, and a team." The governance layer handles over 100M model requests per day across 800+ projects — [Port newsletter](https://newsletter.port.io/p/how-uber-built-a-software-factory)
- Pre-provisioned "balloon pods" on Kubernetes, with repos snapshotted and code-search indexes prebuilt, let agents start within seconds. The background coding agent, Minion, stops at a draft PR — [Port newsletter](https://newsletter.port.io/p/how-uber-built-a-software-factory)

**Persistent-agent runtime design (primary vendor guidance)**
- Anthropic's always-on agent architecture is a series of short runs separated by idle time, built on five primitives:
  - a durable **event inbox** with one worker;
  - **timers** (self-set follow-ups and recurring schedules);
  - file-based **memory** on durable storage;
  - **permissions** (credential proxy, auto-mode classifiers, deferred tool calls);
  - an **outbox** for delivering finished work.
  
  Key quotes: "The inbox should be the source of truth" and "An inbox should only have one active worker at a time." — [Claude: Building always-on agents](https://claude.com/resources/articles/building-always-on-agents)
- Credentials stay outside the agent's environment, behind a proxy that injects them into outgoing requests. Deferred tool calls end the run, save the session, and resume when the user's answer arrives as an event — [Claude article](https://claude.com/resources/articles/building-always-on-agents)
- Claude Managed Agents (beta) provides memory stores (versioned, with read-only options), a credential vault, permission policies, and a harness decoupled from the sandbox ("decouples the brain from the hands") — [Claude article](https://claude.com/resources/articles/building-always-on-agents)
- LangChain (8 Dec 2026) splits persistent agents into three layers:
  - **harness**: Deep Agents (context, memory, middleware, async subagents);
  - **infrastructure**: Agent Server (APIs, queues, scheduling, durable execution, streaming);
  - **environment**: sandboxes, connections, filesystems.
  
  LangSmith Managed Agents bundles all three — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- LangChain Agent Server details:
  - Priority queues put interactive chat ahead of background jobs.
  - "Double texting" (a message arriving mid-run) can be handled by reject, enqueue (the default), interrupt, rollback, or steer.
  - Streaming is decoupled from execution, so clients can disconnect and rejoin.
  - A paused agent "parks and holds no active compute, only persisted state."
  
  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- LangSmith's Agent Server persists assistants, threads, runs, and cron jobs in PostgreSQL. A cron job takes a schedule, an assistant, and an input. Managed Agents schedules are labelled public beta, LangSmith Cloud US only — [LangChain docs: cron jobs](https://docs.langchain.com/langsmith/cron-jobs); [search summary of LangChain docs](https://docs.langchain.com/langsmith/python/managed-agents-schedules)

**MCP auth, gateways, and registries**
- MCP authorization spec (version 2025-11-25):
  - It is based on OAuth 2.1. MCP servers MUST implement Protected Resource Metadata (RFC 9728).
  - Clients SHOULD support Client ID Metadata Documents, and MAY use Dynamic Client Registration.
  - Clients MUST send RFC 8707 `resource` indicators naming the MCP server.
  - Servers MUST validate that tokens were issued for them, and token passthrough is "explicitly forbidden".
  - Runtime `insufficient_scope` (HTTP 403) triggers a step-up authorization flow.
  
  — [MCP spec: Authorization](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)
- Open-source option, agentic-community/mcp-gateway-registry (Apache-2.0, about 1.1k stars, release 1.40.0):
  - OIDC with Keycloak, Entra ID, Okta, Auth0, Cognito, and PingFederate.
  - Per-user egress OAuth for SaaS MCP servers, with tokens vaulted and injected at egress.
  - Fine-grained tool access by group and attributable audit logs with credential masking.
  - A registry of servers, agents, and `SKILL.md` skills (scanned at registration), plus A2A discovery.
  - Anonymous telemetry is on by default.
  
  — [GitHub](https://github.com/agentic-community/mcp-gateway-registry)
- Commercial gateway comparisons (vendor blogs, marketing-grade) claim per-user upstream OAuth is documented by TrueFoundry, Bifrost, Obot, and Cloudflare. They also say Docker's free MCP Gateway logs per token, with per-user audit reserved for the paid tier — [Obot comparison](https://obot.ai/blog/the-13-best-mcp-gateways-for-enterprise-teams/); [Arcade guide](https://www.arcade.dev/blog/mcp-gateways-runtimes-registries-guide/) (search-snippet level; not verified against each vendor's docs)
- The official MCP Registry launched in preview on 2025-09-08, and its API was frozen at v0.1 on 2025-10-24. Namespaces are verified via GitHub OAuth/OIDC or DNS/HTTP challenge, and it can be self-run as a Docker image with PostgreSQL. The README still says "preview" — [GitHub: modelcontextprotocol/registry](https://github.com/modelcontextprotocol/registry); [registry site](https://registry.modelcontextprotocol.io/)

**Sandboxes**
- E2B: on-demand Linux VMs with pause/resume that persists both filesystem and memory, plus templates for start environments — [E2B docs](https://docs.e2b.dev/)
  - Secondary sources say E2B uses Firecracker microVMs, with sessions up to 24h on Pro and BYOC on Enterprise — [search summary](https://www.spheron.network/blog/best-ai-agent-sandboxes-in-2026-e2b-daytona-modal-and-gpu-sa/)
- Daytona licensing risk: secondary sources report that core development moved to a private codebase in June 2026. AGPL-3.0 survives at the v0.190.0 tag, and a community fork ("Nightona") continues it. Sources conflict on the current repo LICENSE — [Nightona fork](https://github.com/nightona-co/nightona); [bex.co analysis](https://bex.co/blog/2026/10/14/daytona-sandbox-vendor-buy-vs-build)
- Modal sandboxes run on gVisor by default. One blog claims Modal costs about 41% more per vCPU than E2B/Daytona — [bex.co](https://bex.co/blog/2026/10/02/e2b-vs-modal-vs-daytona-agent-sandboxes-vs-app-deploys) (unverified pricing; check vendor pages)
- Cloudflare (30 Sep 2026):
  - Containers were rebuilt for agent sandboxes. A `durable_object` scheduling policy picks the image and instance type at runtime.
  - Median startup fell from about 4.05s to 648ms in ComputeSDK's benchmark.
  - Filesystem snapshots (public beta) enable persistent workspaces.
  - Sandbox SDK 1.0 became utilities for use inside your own Durable Object via `ctx.container`. Legacy classes get fixes only through 31 Dec 2026.
  
  — [Cloudflare blog](https://blog.cloudflare.com/faster-agent-sandboxes/); [changelog](https://developers.cloudflare.com/changelog/post/2026-09-30-sandbox-sdk-1-0/)

**Durable execution / agent runtime**
- Cloudflare Agents SDK:
  - "Agents are durable identities, not always-on processes."
  - State, SQLite, schedules (cron, delayed, interval), and fiber checkpoints survive hibernation. Agents wake on HTTP, WebSocket, RPC, alarm, or inbound email.
  - `keepAlive` "is for work measured in minutes, not hours". Workflows handle heavyweight multi-step jobs (up to 30 min per step) and include `waitForApproval()`.
  - A hibernated agent uses no compute. Example: 10,000 agents active 1% of the time means about 100 running at once.
  
  — [Cloudflare docs: long-running agents](https://developers.cloudflare.com/agents/concepts/agentic-patterns/long-running-agents/)
- Temporal + OpenAI Agents SDK (`temporalio-openai-agents`, now v2.x):
  - Each model call becomes an Activity, so it retries durably and is not repeated on replay.
  - Tools run as activities (`activity_as_tool`) or as deterministic workflow code. MCP operations run as activities via a durable proxy.
  - Human-in-the-loop: `on_approval_request` can wait on a Signal or Update.
  - Maturity: streaming is experimental, sandbox support is pre-release, and OTel is Public Preview.
  - Long chats need Continue-as-New. Python 3.11+ is required.
  
  — [Temporal docs](https://docs.temporal.io/develop/python/integrations/openai-agents)
- Inngest `step.waitForEvent` pauses a run until a matching event or a timeout, without keeping a process running. The canonical example is an approval waiting up to 7 days — [Inngest docs](https://www.inngest.com/docs/features/inngest-functions/steps-workflows/wait-for-event)
- Pydantic AI lists Temporal, DBOS, Prefect, Restate, and Hatchet among supported durable-execution engines — [Pydantic AI docs](https://pydantic.dev/docs/ai/capabilities/durable_execution/overview/) (via search summary)

**Observability**
- OpenTelemetry GenAI agent spans:
  - Operations: `create_agent` and `invoke_agent` (LLM-driven control flow), `invoke_workflow` (app-defined control flow such as a LangGraph StateGraph), and `plan`.
  - The agent span conventions are still at **Development** stability.
  - Content attributes (input/output messages, system instructions, tool definitions) are opt-in because they may contain sensitive data.
  
  — [OTel semconv GitHub](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-agent-spans.md)
- Langfuse: tracing, sessions, agent graphs, an AI gateway with per-user keys and spend analytics, prompt/skill management (skills in beta), evals, and annotation queues. It is built on OpenTelemetry — [Langfuse docs](https://langfuse.com/docs)
  - ClickHouse acquired Langfuse on 16 Jan 2026. Langfuse stays MIT except the `ee/` folders — [ClickHouse blog](https://clickhouse.com/blog/clickhouse-acquires-langfuse-open-source-llm-observability); [Langfuse handbook](https://langfuse.com/handbook/chapters/story) (via search summary)
- LangChain's persistent-agent stack names LangSmith Engine, Insights, Trajectories, Tool Gateway, LLM Gateway, and Agent Registry as the governance and observability components — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)

### Inferences
- A combined platform maps cleanly onto Uber's layering plus the always-on primitives:
  - **MCP gateway** (user identity, per-user OAuth, audit tags);
  - **Platform MCP server + skills** (create app, schema, staging, publish, schedule agent);
  - **Agent runtime** (inbox, timers, memory, credential proxy, outbox, running on Temporal, LangGraph Agent Server, or Cloudflare Agents);
  - **Sandboxes** for builds and tests;
  - **App hosting** with staging slots and graduation to git/CI.
- "Persistent agents" can be treated as just another artifact type on the platform, alongside apps. Each agent gets the same identity inheritance, private-by-default sharing, staging, versioning, and confirmation-gated destructive actions that Uber applies to apps.
- Identity inheritance through the MCP gateway is the most transferable decision. It avoids a parallel AI permission system. But for unattended agents you must decide whose identity a scheduled run uses. Claude's scheduled tasks act as the creating user, which suggests "owner's delegated identity, with scopes narrowed at creation."
- Runtime choice depends on the stack:
  - Cloudflare Agents (Durable Objects + Containers) gives the cheapest idle cost for many mostly-idle per-user agents.
  - Temporal gives the strongest guarantees for enterprise workflows already on Temporal.
  - LangSmith Agent Server / Managed Agents is quickest if you adopt LangGraph/Deep Agents.
  - Claude Managed Agents is the managed option on the Anthropic side.
- Sandbox licensing matters for self-hosting. Daytona's mid-2026 source closure is a real risk. E2B, Cloudflare Containers, and Modal are hosted options.

### Gaps
- Uber did not disclose Vibe's app runtime (container vs static vs serverless), its database technology, or how its MCP gateway enforces per-user scopes internally.
- The official MCP Registry's GA status as of Dec 2026 could not be confirmed. The README still reads "preview", which may be stale.
- No independent, verified benchmark of E2B, Modal, or Daytona pricing and cold starts was found. All figures are from vendor or secondary blogs.
- Secret-management specifics (Vault, AWS Secrets Manager, Infisical) for agent credential proxies were not researched in depth. The primary guidance found is architectural only: keep credentials out of the sandbox and inject them at egress through a proxy or vault.
- Restate and DBOS docs were not fetched directly.

## UI/UX patterns for agent platforms

### Takeaway
The mature UI vocabulary has five building blocks:
1. **Chat + live preview** for building apps.
2. **Session/run list + activity panel + diff/changes card** for background agents.
3. **Inbox/approval queue** for interrupts, with typed actions (accept, edit, respond, ignore).
4. **Run history per scheduled task**.
5. **Generative UI**, delivered through three now-standard layers: AI SDK tool parts, AG-UI events, and MCP Apps iframes.

### Cited Findings

**Background agent dashboards**
- Claude Code on the web: sessions run in the cloud and continue after the laptop closes, and they can be steered from browser, mobile, desktop, or terminal (`--cloud` and `--teleport` move them). Each session's cloud environment sets network access, environment variables, and setup scripts — [Claude Code docs](https://code.claude.com/docs/en/claude-code-on-the-web)
- Claude Code on the web UI details: a **Changes** card in the panel beside the chat shows +/- line counts and opens a diff view. Sessions can be shared by link and archived. Auto-fix for PRs is available — [Claude Code docs](https://code.claude.com/docs/en/claude-code-on-the-web)
- Claude Code cloud scheduled tasks (formerly "routines"; research preview):
  - A saved prompt + repos + connectors, with triggers on a schedule, an API POST with a bearer token, or GitHub events.
  - The detail page shows repos, connectors, prompt, schedule, API tokens, triggers, and a **History** of past runs, flagging those that errored. Each run opens as a full session that can be continued.
  - Runs act as the creating user's identity on connected services.
  - Intervals shorter than 1 hour are rejected.
  - An org-wide Owner toggle stops all scheduled tasks.
  
  — [Claude Code docs: scheduled tasks](https://code.claude.com/docs/en/routines)
- Cursor renamed background agents to "Cloud Agents". Cursor 3 (Apr 2026) added an Agents Window running up to 8 agents in parallel, plus a web dashboard at cursor.com/agents — [secondary summaries](https://agentmarketcap.ai/blog/2026/06/01/background-agent-execution-pattern-async-convergence) (not verified against Cursor docs)
- OpenAI Codex cloud tasks run in isolated containers and are reviewed like a PR (inspect diff, ask for changes, open PR). A user forum post complains that the new web UI dropped a compact task list showing dates, repos, PR status, and line counts — [OpenAI community](https://community.openai.com/t/codex-cloud-web-original-code-review-workflow-lost-legacy-task-history-disappearing/1416056) (single-user report)

**Inbox and approvals**
- LangChain Agent Inbox (MIT, about 1.1k stars):
  - A generic inbox UI for LangGraph interrupts, with per-interrupt actions Accept, Edit, Respond, and Ignore.
  - **Archived on 20 Sep 2026** (read-only). Use it as a pattern reference, not a dependency.
  
  — [GitHub: agent-inbox](https://github.com/langchain-ai/agent-inbox)
- LangChain's original HITL taxonomy has three types: notify, question, review — [LangChain X thread](https://x.com/LangChain/status/1879966220960907389)
- LangChain's Dec 2026 guidance:
  - Keep the experience consistent across Slack, email, and web.
  - Scope permissions per user even when an agent is shared.
  - Disable personal tools (such as email) in shared channels.
  - Use a dedicated bulk-review UI "when bulk work overwhelms chat-based approval".
  - OAuth connections pause the run and send the user an auth link.
  
  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- Anthropic's outbox guidance: deliver outcomes rather than live step-by-step streams, and have the agent "start quiet and then earn more of the user's attention over time". Use evals to tune message volume — [Claude article](https://claude.com/resources/articles/building-always-on-agents)
- Uber Vibe's destructive-action pattern: the agent can only *request* a delete or transfer. Vibe then DMs the user with Confirm/Cancel buttons, and the action expires after 30 minutes. The Vibe Console, a browser UI for managing apps, viewing metrics, discovering apps, and admin actions, "uses the same tools as the agents" — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Chat + live preview builders**
- Lovable:
  - Plan, Chat, and Build (formerly Agent) modes, and a preview toolbar (formerly "Visual Edits") for direct UI edits that do not consume AI credits.
  - The backend runs on Lovable Cloud (built on Supabase), and you can bring your own Supabase.
  - Preview and production deploys.
  
  — [Lovable docs: deployment/hosting](https://docs.lovable.dev/tips-tricks/deployment-hosting-ownership); [Lovable changelog](https://docs.lovable.dev/changelog) (naming details via secondary sources; verify)

**Generative UI protocols and libraries**
- MCP Apps (SEP-1865): status **Final** (Extensions Track; created 2025-11-21; spec version 2026-01-26).
  - Servers declare `ui://` HTML resources (`text/html;profile=mcp-app`) linked to tools.
  - The resources render in sandboxed iframes and talk to the host over logged JSON-RPC.
  - It unifies MCP-UI and the OpenAI Apps SDK.
  
  — [MCP SEP-1865](https://modelcontextprotocol.io/seps/1865-mcp-apps-interactive-user-interfaces-for-mcp); [ext-apps spec](https://github.com/modelcontextprotocol/ext-apps/blob/main/specification/2026-01-26/apps.mdx)
- AG-UI event categories:
  - Lifecycle (RunStarted/Finished/Error, Step*), Text Message, Tool Call, State (Snapshot/Delta, MessagesSnapshot), Activity, Reasoning, Subagent, Raw/Custom.
  - Interrupts are carried on `RunFinished` with `outcome: {type: "interrupt"}` and resumed via a `resume` array on the next run. These fields are still marked Draft.
  
  — [AG-UI events docs](https://docs.ag-ui.com/concepts/events)
- AG-UI positions itself as the agent-to-user layer, complementing MCP (agent-to-tools) and A2A (agent-to-agent). It integrates with LangChain, CrewAI, Microsoft Agent Framework, Google ADK, AWS Strands, Mastra, Pydantic AI, and (community) the Claude Agent SDK, OpenAI Agents SDK, and Cloudflare Agents — [AG-UI intro](https://docs.ag-ui.com/introduction)
- CopilotKit (MIT, about 39.3k stars) offers three generative-UI types:
  - Controlled: registered components via AG-UI.
  - Declarative: A2UI spec.
  - Open-ended: sandboxed MCP Apps.
  
  It also offers human-in-the-loop and shared agent/UI state. It supports AG-UI 1.0 and A2UI 1.0 — [GitHub: CopilotKit](https://github.com/CopilotKit/CopilotKit)
- Vercel AI SDK UI:
  - `useChat`, `useCompletion`, and `useObject` for React, Vue, Svelte, and Angular. The React package supports MCP Apps.
  - Tool parts have typed states (`input-streaming`, `approval-requested`, `output-available`, `output-denied`, and others).
  - Tool approval uses `toolApproval` + `addToolApprovalResponse`. `needsApproval` is deprecated.
  
  — [AI SDK UI overview](https://ai-sdk.dev/docs/ai-sdk-ui/overview); [AI SDK tool usage](https://ai-sdk.dev/docs/ai-sdk-ui/chatbot-tool-usage)
- assistant-ui is described as MIT, React, and shadcn/Tailwind-based chat primitives that can sit on AI SDK or a CopilotKit/AG-UI backend — [comparison blog](https://changegamer.ai/articles/choosing-a-generative-ui-framework) (secondary)

### Inferences
- A combined platform UI needs two primary modes:
  - a **Builder** (chat + live preview of a staging slot + spec.md + "publish" flow, à la Lovable and Vibe);
  - an **Agent Ops** view (session list, activity/timeline, changes/diff, run history, inbox).
- Claude Code's scheduled-task detail page (config + triggers + run history, with each run openable as a session) is a directly copyable layout for persistent agents.
- Approval UX should be out-of-band and typed: Slack/Teams DM or email with Confirm/Cancel and an expiry, as at Uber, plus an in-app inbox with Accept/Edit/Respond/Ignore. Bulk work needs a dedicated review screen, not chat.
- Recommended UI stack:
  - AI SDK UI or assistant-ui for chat and tool parts.
  - AG-UI (via CopilotKit or direct) as the streaming contract between agent backend and UI, so the runtime can be swapped.
  - MCP Apps for interactive widgets that enterprise MCP servers ship themselves (for example, an approval form or a data table rendered inside chat).

### Gaps
- No primary-source docs were fetched for Cursor Cloud Agents, Devin, Replit Agent, Bolt, or v0 UI specifics. Claims about them are from secondary summaries.
- No published usability research comparing inbox, chat, and dashboard approval UIs was found.

## Presenting persistent agents to non-technical users (schedules, triggers, memory visibility, budgets, kill switch, audit)

### Takeaway
The primary sources agree on a small set of user-visible controls:
- triggers (schedule / API or webhook / app event) with human-readable cadence;
- memory as editable files with user, agent, and org scopes;
- deferred approvals for consequential actions;
- per-run history;
- an org-level off switch.

Budget and cost controls are under-specified in primary sources and must be designed from gateway tagging (user, project, team) and per-run limits.

### Cited Findings
- Trigger taxonomy from LangChain:
  - real-world events (CRM lead, GitHub webhook, Slack message);
  - developer-set schedules;
  - agent-set schedules for its own follow-ups;
  - a "heartbeat" fixed-interval prompt.
  
  — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
- Anthropic's trigger and timer guidance:
  - Triggers include webhooks, schedules, background jobs, and user messages.
  - Timers are either recurring schedules or one-time follow-ups.
  - Pending events are batched into a single run.
  
  — [Claude article](https://claude.com/resources/articles/building-always-on-agents)
- Memory as files:
  - LangChain uses user, agent (shared), and org (usually read-only) scopes. "Dreaming" is a scheduled job that reviews traces and prunes or updates memory — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)
  - Anthropic keeps user instructions in their own file loaded every run, loads only an index by default, and holds that "memory should only hold what the agent can't look up again" — [Claude article](https://claude.com/resources/articles/building-always-on-agents)
- Claude Code scheduled tasks show user-facing patterns:
  - Preset cadences plus a "Custom" cron, with a minimum of 1 hour. A hint warns that runs exactly on the hour may start late.
  - A History list with Error flags.
  - Natural-language debugging ("`/schedule why did my nightly review do nothing this morning?`" reads run logs and explains them).
  - Actions run as the user's linked identities.
  - An Owner-level toggle that stops all existing tasks.
  
  — [Claude Code docs: scheduled tasks](https://code.claude.com/docs/en/routines)
- Uber Vibe governance patterns:
  - Apps are private by default, and owners grant access to people, groups, agents, or services.
  - Destructive actions need a confirmation within 30 minutes.
  - The support bot cannot perform admin actions.
  - Analytics separate human views from agent views.
  
  — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/); [ZenML summary](https://www.zenml.io/llmops-database/an-internal-platform-for-agent-built-applications)
- Uber tags every model call with project, user, and team for real-time spend tracing. It caps how many agent-generated diffs land on an engineer's Monday and schedules maintenance loops for Sundays when CI has spare capacity — [Port newsletter](https://newsletter.port.io/p/how-uber-built-a-software-factory)
- Langfuse's AI gateway provides per-user gateway keys and spend analytics, and its alerts go to Slack or webhooks — [Langfuse docs](https://langfuse.com/docs)
- Practitioner guidance (non-authoritative):
  - Enforce budgets before each model call, with an alert at 80%.
  - A kill switch must pause an agent, tool, or route "without a deployment", but it is an emergency brake, not a substitute for access control.
  - Use the loop intent → plan → approval → execution → audit trail.
  - Keep tamper-evident audit logs.
  
  — [agentpatterns.tech](https://www.agentpatterns.tech/en/governance/budget-controls); [moolstudio](https://www.moolstudio.com/blog/agentic-ai-ux-saas-approvals-undo-trust); [AgentSwarms](https://agentswarms.fyi/blog/ai-agent-governance-guide) (secondary)
- Cloudflare suggests a structured plan as an approval checkpoint before the agent proceeds — [Cloudflare docs](https://developers.cloudflare.com/agents/concepts/agentic-patterns/long-running-agents/)
- LangChain's per-person steering: the same person's follow-up steers the active run, while teammates' messages wait their turn — [LangChain blog](https://www.langchain.com/blog/building-persistent-agents)

### Inferences
- For non-technical users, an "Agent card" could expose:
  - **When it runs**: plain-language schedule plus event triggers.
  - **What it can touch**: the connectors and scopes inherited from the user, shown as a list.
  - **What it remembers**: memory files rendered as editable notes, by scope.
  - **What it needs from you**: the inbox.
  - **What it did**: run history, each run opening as a timeline or session.
  - **What it costs**: per-run and monthly spend from gateway tags, with a budget cap and 80% alert.
  - **Pause / stop**: per-agent pause, plus an admin global off switch like Claude's org toggle.
- "Start quiet" defaults (digest-style outbox, low notification volume) are consistent with both Anthropic's and Uber's approach and reduce alert fatigue.

### Gaps
- No primary vendor docs were found that specify budget caps or per-agent spend limits as a product feature in Claude Managed Agents, LangSmith Managed Agents, or Cloudflare Agents. The budget guidance above is from practitioner blogs.
- No user research on how non-technical users understand agent memory was found.

## Open-source starting points for building the UI quickly

### Takeaway
No single open-source project delivers the whole combined UI. The fastest path is to compose MIT-licensed pieces:
- **AI SDK UI** or **assistant-ui** for chat and tool parts;
- **CopilotKit/AG-UI** for agent-state streaming, HITL, and generative UI;
- **LangChain agent-chat-ui** if using LangGraph;
- pattern borrowing from the archived **Agent Inbox**;
- **bolt.diy** or **Dyad** as references for a chat + preview builder.

### Cited Findings
- LangChain agent-chat-ui:
  - MIT-licensed Next.js app that auto-renders tool calls and interrupts for any LangGraph agent.
  - Scaffold with `npx create-agent-chat-app`.
  - For production, use the API passthrough package so the LangSmith key stays server-side.
  
  — [LangChain docs: Agent Chat UI](https://docs.langchain.com/oss/python/langgraph/ui); [README](https://github.com/langchain-ai/agent-chat-ui/blob/main/README.md)
- LangChain Agent Inbox: MIT, but archived on 20 Sep 2026 — [GitHub](https://github.com/langchain-ai/agent-inbox)
- CopilotKit: MIT, about 39.3k stars, supports AG-UI 1.0, A2UI 1.0, and MCP Apps — [GitHub](https://github.com/CopilotKit/CopilotKit)
- AG-UI provides SDKs in many languages (Kotlin, Go, Dart, Java, Rust, Ruby, C++, .NET, and more) and client targets including React Native, Slack, and Teams — [AG-UI intro](https://docs.ag-ui.com/introduction)
- MCP Apps SDK: `@modelcontextprotocol/ext-apps` — [ext-apps GitHub](https://github.com/modelcontextprotocol/ext-apps/blob/main/specification/2026-01-26/apps.mdx); host support claims (Claude, ChatGPT, VS Code, Goose) come from secondary blogs — [mcp.so guide](https://mcp.so/blog/mcp-apps-guide)
- Vercel AI SDK UI: framework-agnostic hooks, with React MCP Apps support — [AI SDK docs](https://ai-sdk.dev/docs/ai-sdk-ui/overview)
- App-builder references (licenses from secondary sources; verify each LICENSE file):
  - bolt.diy: MIT, roughly 19.9k stars. Its WebContainers runtime may need a separate commercial license for production. Reportedly fixes-only, with no new features, as of Oct 2026.
  - Dyad: Apache-2.0 core, with pro code under a separate (FSL) license.
  - Firecrawl's open-lovable: MIT, but closer to a site-cloning demo.
  
  — [search summary of empyre.dev and others](https://www.empyre.dev/articles/open-source-lovable-alternatives); [Dyad blog](https://www.dyad.sh/blog/free-lovable-alternative)
- Cloudflare's "cloudflare-durable-agent" community template combines Agents SDK + AI Elements. Each agent is a Durable Object with SQLite, resumable streams, and mid-run human approvals — [GitHub](https://github.com/ShadowWalker2014/cloudflare-durable-agent) (community, not official)
- Gateway/registry backend: agentic-community/mcp-gateway-registry (Apache-2.0) — [GitHub](https://github.com/agentic-community/mcp-gateway-registry)
- Observability UI: Langfuse (MIT except `ee/`), self-hostable — [Langfuse docs](https://langfuse.com/docs)

### Inferences
- A pragmatic MVP stack:
  - **Frontend**: Next.js + shadcn + assistant-ui or AI Elements, with CopilotKit for AG-UI/HITL/MCP Apps rendering.
  - **Backend**: an agent runtime, either LangGraph Agent Server / Deep Agents (pairs with agent-chat-ui) or Cloudflare Agents + Containers.
  - **Gateway**: mcp-gateway-registry, or a commercial gateway.
  - **Observability**: Langfuse.
  - **Builder preview**: per-app staging URLs (an E2B or Cloudflare Container sandbox per staging slot).
- Treat Agent Inbox as a UX spec (typed actions per interrupt) to reimplement on top of AG-UI's interrupt outcome, rather than as a dependency, since it is archived.

### Gaps
- License and maintenance status for bolt.diy, Dyad, and assistant-ui were not verified against their repositories in this pass.
- No complete open-source "Vibe Console"-equivalent (app catalog + metrics + admin) was found.
