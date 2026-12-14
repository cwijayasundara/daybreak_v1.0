# Uber's "Vibe" internal app-building platform and comparable enterprise platforms

Research date: 2026-12-12. Method: web search plus direct fetches of Uber Engineering blog posts (primary) and secondary coverage. The X post itself could not be fetched (x.com returned HTTP 402); its title and link target were found in search-result metadata and in secondary coverage.

## 1. What the X post says and which Uber blog post it links to

### Takeaway
The UberEng X post (status 2131092922678608292) announces the Uber Engineering blog post "From Prompt to Solution: The Platform Behind 30,000 AI-Built Apps at Uber" (published 10 Dec 2026, by Jason Varbedian). It describes **Vibe**, an internal platform built on one MCP server plus a set of agent skills. Employees describe an app, and an agent specs it, builds it, tests it in a headless browser on a staging slot, publishes it and shares it. Every app runs behind employee identity, and data access goes through Uber's MCP Gateway as the identity of the person using the app.

### Cited Findings
**The post and its source**
- The X post could not be fetched directly (HTTP 402). Search indexing shows it is titled "From Prompt to Solution: The Platform Behind 30,000 AI-Built Apps at Uber" — [X post (search metadata)](https://x.com/UberEng/status/2131092922678608292)
- The linked blog post is dated December 10, 2026. Its author is Jason Varbedian, Sr Staff Engineer (Mobility Applied AI), and it sits in the Engineering / AI-ML category — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- A secondary X summary: "anyone at the company describes an app and an AI agent plans it, builds it, tests it in a headless browser on a staging copy, and deploys it. 30,000+ apps so far, and more than half the builders work outside engineering" — [Vishal Singh on X](https://x.com/vishalsingh2972/status/2131109397900501073)

**Scope**
- Vibe is Uber's internal platform for building apps and agentic workflows with AI agents. "Every app runs behind Uber's employee identity system", and none of it touches user-facing products — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Architecture**
- The core is the **Vibe MCP server**, which also serves as the web server, MCP router, skill host, test harness, observability system, access-control layer and utility host: "The Vibe MCP works as the web server, the MCP router, the skill host, the test harness…" — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Vibe is agent-agnostic: any agent that can load skills and call MCP tools can build an app, so Vibe works from all of Uber's agents — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/); [ZenML summary](https://www.zenml.io/llmops-database/an-internal-platform-for-agent-built-applications)
- Apps connect to data queries, Slack, Google Docs and other Uber MCP servers through the MCP Gateway — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Vibe exposes about **66 tools**. Agents were once confused by that many tools, but they now "know how to work around and figure out which to use". The most-called tool shown in a figure is `db_get` — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Storage, data pipelines and the console**
- Storage is Uber's **Terrablob** blob store. Each app has a `meta.json` (owner, name, visibility) and a `head.json` (pointers to the live version and to the staging slots) — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Data freshness came in stages. Early apps ran queries on page load and timed out. Uber then added a caching primitive, and later scheduled **Apache Airflow** pipelines. Users can request refresh schedules, and the agent chooses the SQL, joins, pipeline placement and storage — [ZenML summary](https://www.zenml.io/llmops-database/an-internal-platform-for-agent-built-applications); [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- The **Vibe Console** is a browser UI for app management, metrics, discovery and admin actions. It uses the same tools as the agents — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Auth, identity and permissions**
- "A Vibe app holds no credential for company data." Calls go through the MCP Gateway with the calling person's identity, and "Vibe refuses a call that carries no verified person." — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Two employees using the same app can see different data, depending on their own access — [ZenML summary](https://www.zenml.io/llmops-database/an-internal-platform-for-agent-built-applications)
- "All apps start as private." Owners and admins can grant access to people, groups, agents or services, either via MCP or in the Console — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Agents get no extra power. The support bot "acts with the permissions of the person who asked, and Vibe refuses it every admin action." — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Destructive actions (delete, transfer) need human confirmation. The agent can only request them. Vibe then sends a DM with Confirm and Cancel buttons, and the action runs only if confirmed within 30 minutes — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Skills, components and templates**
- Skills cover the path from prompt to spec to working app. Named skills cover database persistence and schema, frontend code, access controls, verification, triage and observability setup — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Skills "have gotten smaller" as models improved. The emphasis has moved to pointing agents at tools, context and examples — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- The post does not describe starter templates. It does list shared components (a sortable table, a chart, a metric card), style guides, and utilities for observability, alerts, access control and performance. Apps can count page views, clicks and custom events — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Build, verify and deploy pipeline**
- The workflow has six steps: **Spec → Build → Check → Browser → Publish → Share** — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Owners keep a `spec.md` that says what the app does and what to check — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- For verification, the agent pushes to a staging slot and runs end-to-end tests in a headless browser: it checks what loads, clicks buttons and reports problems. Failed checks loop back to Build — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Environments and versioning**
- Each app has **11 staging slots**, each with "its own URL and test data". Production is the live version that `head.json` points to — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Every publish creates a new version. Rollback restores an older version and republishes it as a new one. Vibe supports publish, compare, rollback and restore — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/); [ZenML summary](https://www.zenml.io/llmops-database/an-internal-platform-for-agent-built-applications)
- **Git graduation**: apps can sync with git so teammates can collaborate. Once an owner "graduates" an app, production changes only through "a release built from the main branch in git." — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Review and approval**
- Ungraduated apps can merge changes without review, "because any publish can be restored." Graduated apps follow the stricter git release path — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Every change to the Vibe platform itself is "triaged, implemented, reviewed and verified by agents", using an agents.md file, verification skills and the staging slots — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Operations and support**
- A support agent "watches for error logs and metrics to report and fix whatever comes up." A Slack support bot handles questions, and a second agent reviews past answers and runs evals to improve the bot — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Adoption metrics (self-reported by Uber)**
- 30,000+ apps created and 7,500+ used weekly. 25,000+ users since April 2026, with 83% team usage — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- App builders grew from 333 (May) to 6,181 (Nov 2026). App users grew from 3,152 (May) to 25,589 (Nov 2026) — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Apps used by 3+ people grew from 229 (May) to 1,825 (Nov). Repeat weekly usage rose from 58% to 67% — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- "More than half of the people who have built a Vibe app work outside the Engineering organization." — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Top app types by usage: database apps (~3,300), data warehouse queries (~1,200), and docs/sheets/email (~830) — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Owner surveys suggest "thousands of weeks" of time saved. Uber gives no precise figure — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Example apps**
- A supply-inventory app forecasts device shortages at least 180 days ahead and "draws on more database tables than a spreadsheet could handle" — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- A partner-certification app saves a support team about 100 hours a month (owner estimate) — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- A product-planning app links requests to problems, solutions, KPIs and priorities, and shows live engineering capacity — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Other app types include knowledge bases, runbook workflows, training games, and apps that dispatch agents to write code and open pull requests — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Platform migrations run by agents**
- Agents moved "all 15,000+ apps in under a week, 15,000 of them in one day" during a storage migration — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- A database migration moved "more than 25 million rows and 100 GB" in about two weeks. It used 30,000+ lines of temporary migration, dual-running and copy code, and some apps got "about 6x" faster — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Lessons stated by Uber**
- Give everyone access to tools. Build AI-native tooling so that everything runs from MCP tools. Shrink skills as models improve. Keep a visual Console for sanity checks. Cache first, then move to scheduled pipelines. End-to-end agent verification makes large migrations practical — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

**Future plans**
- External sharing with customers and contractors is only being scoped and needs cross-functional approval first — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Other plans: serverless backend functions, longer-running or scheduled or event-triggered agentic workflows built without an engineer, and real-time voice sessions in apps — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)

### Inferences
- The core design pattern has three parts. A single platform MCP server acts as the build-and-host surface. A thin, shrinking layer of skills encodes platform conventions. All data access is delegated to an existing enterprise MCP gateway that does identity passthrough. Because of the third part, the app platform never becomes a credential store or a policy engine of its own.
- Uber's governance model is "permissive by default for low-risk, reversible things, strict for irreversible things": private by default, instant rollback, no review for ungraduated apps, human confirmation for destructive actions, and a git release path for graduated apps. That is a deliberate way to avoid app sprawl becoming a security problem without slowing builders down.
- Vibe was built on top of years of prior infrastructure (MCP Gateway, agent identity/STS, Terrablob, Airflow, internal agents). A team copying it without an equivalent gateway and identity layer would need to build those first.
- The future-plans list (scheduled and event-triggered long-running agent workflows) is where Vibe meets the "persistent agents" idea. Uber had not shipped this as of the post.

### Gaps
- The X post text could not be fetched (x.com returns 402). Its title is known from search metadata only.
- The post does not describe the runtime sandbox (where agent-generated code executes during the build), the hosting stack beyond "served by the Vibe MCP web server", compute isolation between apps, or how backend logic runs today (serverless backends are listed as future work).
- There is no threat model, security review process, audit-retention policy, app-retirement or ownership-decay policy, or cost per app (also noted by the [ZenML summary](https://www.zenml.io/llmops-database/an-internal-platform-for-agent-built-applications)).
- Savings figures come from surveys and have not been independently verified.

## 2. Related Uber AI dev-tooling posts (MCP Gateway, agent identity, Software Factory)

### Takeaway
Vibe sits on three earlier Uber platform pieces:
- an **MCP Gateway and Registry**: 800+ servers and 5,000+ tools, auto-crawled from service IDLs, disabled by default, with tool-level ABAC authorization and PII redaction;
- an **agent identity layer**: per-hop short-lived JWTs from an STS, carrying an actor chain;
- a **"Software Factory"** cost and skills program: 3,600+ skills, code-mode CLI projection of MCP tools.

### Cited Findings
**MCP Gateway** ("Designing MCP Gateway", dated 1 Oct 2026 on the page; authors Alok Srivastava, Deepanshu Mehndiratta, Gaurav Gill)
- Scale: the gateway "is currently hosting over 800 MCP servers and over 5000 tools." — [Uber MCP Gateway](https://www.uber.com/us/en/blog/designing-mcp-gateway/)
- Two parts: an **MCP Registry** (control plane, the single source of truth for discovery, ownership and enablement) and a **Proxy Gateway** (data plane) — [Uber MCP Gateway](https://www.uber.com/us/en/blog/designing-mcp-gateway/)
- **AutoCrawler** is a Cadence workflow that subscribes to the IDL registry (Protobuf/Thrift). It creates a virtual MCP server per service, uses an LLM to generate agent-friendly tool descriptions, and registers the tools disabled by default. Native MCP servers built with MCPFx are found via heartbeats — [Uber MCP Gateway](https://www.uber.com/us/en/blog/designing-mcp-gateway/)
- "Discovery doesn't imply exposure" — "Every MCP server and tool starts in a disabled state and must be explicitly reviewed and enabled by the owning team." Every description change creates a config diff the owner must approve, and owners can roll back — [Uber MCP Gateway](https://www.uber.com/us/en/blog/designing-mcp-gateway/)
- Authorization and redaction apply at tool-level granularity through Uber's ABAC Access Control System. It applies charter policies to humans, services and agents, set per server with tool-level overrides. PII redaction on responses is built in — [Uber MCP Gateway](https://www.uber.com/us/en/blog/designing-mcp-gateway/)
- Third-party MCP servers (Jira, Google): the gateway relays the user token and exchanges it for a third-party token — [Uber MCP Gateway](https://www.uber.com/us/en/blog/designing-mcp-gateway/)
- Context optimization:
  - **Omni MCP** exposes 4 meta-tools: discover_server, discover_tools, get_tool_schema, invoke_tool.
  - **Response projection** is GraphQL-like field trimming.
  - **Code Mode (aifx CLI)**: "Code Mode is now the company default for MCP tool use in coding agents."
  — [Uber MCP Gateway](https://www.uber.com/us/en/blog/designing-mcp-gateway/)

**Agent identity** ("Solving the Identity Crisis for AI Agents", 21 May 2026)
- Components: an Agent Registry; an STS that mints short-lived, single-audience JWTs per hop (modeled on OAuth 2.0 Token Exchange, RFC 8693); and an `act_chain` claim recording [user, agent1, agent2…]. Workloads are attested with SPIRE SVIDs. The MCP Gateway is the policy enforcement point. An AI Gateway with "AI Guard" handles prompt-injection, jailbreak and PII protection — [Uber agent identity](https://www.uber.com/us/en/blog/solving-the-agent-identity-crisis/)
- Token TTL is "in the order of minutes". STS token exchange P99 latency is "below 40 milliseconds". Uber runs "thousands of internal agents" — [Uber agent identity](https://www.uber.com/us/en/blog/solving-the-agent-identity-crisis/)
- Uber has a code path (Python SDK on Michelangelo, deployed to Kubernetes) and a **no-code UI agent-authoring path**. Uber considered agentgateway but put provenance in its SDK instead — [Uber agent identity](https://www.uber.com/us/en/blog/solving-the-agent-identity-crisis/)

**Software Factory** (27 Aug 2026, Uday Kiran Medisetty, VP — also listed as a Vibe sponsor)
- 1,000+ MCP servers sit behind one gateway. Standard MCP schemas cost about 50K–70K tokens per session with 100+ tools. All 1K+ internal tools are projected as CLI commands — [Uber Software Factory](https://www.uber.com/us/en/blog/efficient-software-factory/)
- 3,600+ agent skills, 30K+ skill executions per day, and 25+ code-mode skills for the most-used MCP servers — [Uber Software Factory](https://www.uber.com/us/en/blog/efficient-software-factory/)
- More than 70% of PRs are attributed to agents. Code-mode saves 55–71% of tokens on typical queries — [Uber Software Factory](https://www.uber.com/us/en/blog/efficient-software-factory/)
- Cost governance: live cost counters, spend tiers with manager sign-off, Slack nudges at 50/80/100% of expected spend, and a dashboard that flags 16 anti-patterns — [Uber Software Factory](https://www.uber.com/us/en/blog/efficient-software-factory/)
- An AI Context Graph has 24M nodes and 80M edges drawn from 30+ systems. One query took 38s and was correct with the graph, versus 20m 09s and wrong without it — [Uber Software Factory](https://www.uber.com/us/en/blog/efficient-software-factory/)

### Inferences
- The gateway server count differs between posts: 800+ (Oct 2026, gateway post) versus 1,000+ (Aug 2026, Software Factory post). The dates as shown are inconsistent with growth, so they may count different things (e.g., including third-party servers). Treat both as order-of-magnitude figures.
- For a copycat platform, the minimum enterprise substrate is:
  - a registry with owner-approved enablement;
  - user-identity passthrough with token exchange;
  - tool-level policy and redaction at the gateway;
  - context-efficient tool discovery (meta-tools or a CLI/code mode).

### Gaps
- I did not find a public Uber post on "Minion" or "uReview" internals beyond the Software Factory mentions. uReview is described there only as AI code review on all PRs, with benchmarking.

## 3. Comparable internal and commercial platforms

### Takeaway
By late 2026, "internal Lovable" platforms are an established trend. Examples are Ramp (Glass/Ramplify), Stripe (Harbor) and Shopify (Quick plus MCP). Block (goose) shows the MCP-distribution side. Commercial vendors (Retool, Lovable, Databricks Apps) are converging on one pitch: governance enforced at the data/resource layer, inherited by any app however it was generated.

### Cited Findings
**Industry trend**
- Pragmatic Engineer (15 Oct 2026) calls building "internal vibe-coding apps" a new trend. Reasons companies give:
  - low cost;
  - data safety (it is safer to expose internal data to internal tools);
  - design-system consistency;
  - onboarding non-engineers;
  - avoiding vendor procurement and compliance delays.
  — [Pragmatic Engineer, The Pulse](https://blog.pragmaticengineer.com/the-pulse-new-trend-of-building-internal-vibe-coding-apps-at-tech-companies/)

**Ramp**
- Glass is a vibe-coding platform for non-engineers. Users connect internal systems as "connectors" for app data. Building a simple tool is part of new-hire onboarding. Glass is now also sold externally — [Pragmatic Engineer, The Pulse](https://blog.pragmaticengineer.com/the-pulse-new-trend-of-building-internal-vibe-coding-apps-at-tech-companies/)
- The later Pragmatic Engineer deep dive (1 Dec 2026) names **Ramplify** as the internal apps platform for non-engineers (part of onboarding), with **Glass** as a separate AI workspace and **Dojos** as a skills repository — [Pragmatic Engineer, Inside Ramp's AI Transformation](https://newsletter.pragmaticengineer.com/p/inside-ramps-ai-transformation)
- The two sources conflict on which product is the "internal Lovable". The October piece says Glass. The Digg summary of the December piece says Ramplify, built by "a security engineer and a staff engineer" — [Digg summary](https://digg.com/ai/f9lqk9mz)
- Other Ramp figures (self-reported, via secondary aggregation):
  - "1,500+ apps shipped on our internal platform in six weeks, from 800+ different builders";
  - 350+ skills shared in Dojo;
  - non-engineers authored 12% of human-initiated PRs via the Inspect agent.
  — [WebSearch aggregation of Ramp posts; e.g., jctkerr substack](https://jctkerr.substack.com/p/how-ramp-got-800-people-building)
- Ramp's supporting infrastructure:
  - **Laminar** managed agent harness: durable execution, sandboxed code execution, subagents, multiplayer sessions, MCP/API integrations, observability, human steering;
  - **Ramp Router** LLM gateway: cut AI spend about 30%;
  - "a human still clicks deploy".
  — [Pragmatic Engineer, Inside Ramp's AI Transformation](https://newsletter.pragmaticengineer.com/p/inside-ramps-ai-transformation)

**Stripe**
- **Harbor** is an "AI-assisted prototyping tool" for internal prototypes and tools. One engineer built v1 in about six weeks — [Pragmatic Engineer, The Pulse](https://blog.pragmaticengineer.com/the-pulse-new-trend-of-building-internal-vibe-coding-apps-at-tech-companies/)
- **Toolshed** is a shared internal MCP server with 400+ tools (later about 500). It gives agents "curated subsets" of tools — [Stripe Minions blog](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents) (as summarized in search; the about-15-tools-per-run figure is secondary only)

**Shopify** (Bessemer Atlas, 2 Apr 2026, interview with Farhan Thawar)
- **Quick**: drag and drop a JS/TS/HTML file, assign a URL, and you have an internal app anyone at the company can open. Sales, support and finance build "n-of-1" tools — [BVP Atlas](https://www.bvp.com/atlas/inside-shopifys-ai-first-engineering-playbook)
- Internal MCP servers cover the wiki, the GSD product tool and the data warehouse. Access uses "the same auth flow that you have" — [BVP Atlas](https://www.bvp.com/atlas/inside-shopifys-ai-first-engineering-playbook)
- A central LLM proxy is run by about 6 engineers. Alerts fire at more than $250 per person per day in tokens. Senior-engineer review is required for merged code — [BVP Atlas](https://www.bvp.com/atlas/inside-shopifys-ai-first-engineering-playbook)

**Block**
- goose was rewritten as an MCP client and distributed through the internal software center with auto-update. Over 100 internal MCP servers are bundled by default, with OAuth/SSO via the identity provider and dynamic enabling of servers per query — [All Things Open](https://allthingsopen.org/articles/block-scaled-mcp-12000-employees-15-job-functions)
- About 12,000 employees across 15 job functions adopted it in about 2 months — [All Things Open](https://allthingsopen.org/articles/block-scaled-mcp-12000-employees-15-job-functions)
- Lesson: non-technical users couldn't install MCP servers or handle API keys, and removing that friction drove adoption — [All Things Open](https://allthingsopen.org/articles/block-scaled-mcp-12000-employees-15-job-functions)
- Block enforces an MCP allow-list in the client — [dev.to](https://dev.to/conorbronsdon/allow-list-mcp-servers-before-a-company-wide-rollout-5c9a) (secondary)

**Retool** (press release, 17 Jun 2026)
- Governance is enforced at the data-source/resource layer. Apps built in Retool, Lovable, Replit, Cursor, Codex, Kiro or Claude Code (via MCP) inherit permissions, audit trails and resource policies — [Retool newsroom](https://retool.com/newsroom/retool-extends-enterprise-governance-to-vibe-coded-apps)
- The AI sees only schemas the builder may already use. Reads run automatically. Writes (insert, update, delete) need explicit human approval. Backend code is statically analyzed before saving. Deployment can be cloud, self-hosted or private cloud — [Retool: enterprise vibe coding](https://retool.com/resources/enterprise-vibe-coding)

**Lovable** (vendor post, 25 Feb 2026)
- Edit, approve and publish are separate permissions: "Publishing is gated by both explicit permission and approval state." Lovable offers SSO and role mapping, attributed and logged changes, and no ingress paths to customer production — [Lovable blog](https://lovable.dev/blog/security-for-non-technical-teams)
- Later enterprise features include an Organizations console (SSO/SCIM), publishing policies with approval flows, audit log export, and deployment into the customer's own AWS/Azure — [Hamidun News](https://news.hamidun.com/en/news/13232/lovable-launches-enterprise-bundle-deployment-to-a-customer) (secondary)

**Databricks Apps**
- Apps inherit Unity Catalog grants, row filters and column masks "regardless of who built the app". End-user identity is preserved through to the query, and MCP servers can be registered as Unity Catalog securables. "Unity Gateway" governs agent access to LLMs and MCP, with every request logged to system tables — [Databricks answers](https://answers.databricks.com/practices-deploying-internal-ai-apps-data-governance); [Databricks blog](https://www.databricks.com/blog/ai-gateway-governance-layer-agentic-ai) (vendor material)

**Snowflake**
- Snowflake is named as a Retool ecosystem partner for prompt-to-app (Snowflake Apps) — [Retool newsroom](https://retool.com/newsroom/retool-extends-enterprise-governance-to-vibe-coded-apps)
- I found no primary Snowflake source in this pass.

### Inferences
- Common architecture across the comparables:
  - **identity passthrough** to existing data permissions (Uber, Shopify, Databricks, Retool), never per-app service credentials;
  - a **curated, allow-listed MCP/tool catalog** (Uber, Stripe, Block);
  - a **hosted internal URL behind SSO** (Uber, Shopify Quick, Ramp);
  - a **stricter path for writes and production-grade apps** (Uber graduation, Retool write approval, Lovable publish approval).
- Build versus buy: companies with an existing agent harness and gateway (Uber, Ramp, Stripe, Shopify) built thin internal platforms with 1–4 engineers. Companies without that substrate tend to adopt Retool, Lovable Enterprise or Databricks Apps, whose value is mainly governance inheritance.

### Gaps
- No primary details on Airbnb or LinkedIn internal vibe platforms, Vercel v0 Enterprise, Replit Enterprise, Bolt, or Snowflake governance in this pass. These were out of the tool-call budget.
- Ramp's architecture and governance for Ramplify/Glass is paywalled or undisclosed.
- Stripe's Harbor post was not fetched.

## 4. Known risks and how they were mitigated

### Takeaway
The main risks are:
- shadow IT and lack of visibility;
- data leakage and credential sprawl;
- destructive or unreviewed changes;
- agent overreach;
- app sprawl and "ownership decay";
- runaway AI cost.

Uber's main answers are identity passthrough (no stored credentials), private-by-default sharing, versioning with instant rollback, human confirmation for destructive actions, git graduation for important apps, and gateway-level tool enablement, ABAC and redaction. App retirement and ownership are not publicly addressed by Uber.

### Cited Findings
**Industry survey** (Retool's 2026 State of AI Governance, 307 CTOs/CIOs/CISOs; vendor-sourced)
- 93% are concerned about vibe-coded tools in production, and 38% call them a top operational risk.
- Only 5% are "very confident" they can see all production internal tools. 8% rate their governance "strong".
- 22% confirmed at least one AI-tool incident, 59% can't say whether they have had one, and only 19% could say no incident occurred.
- Respondents described "ownership decay" in quickly built tools.
— [Retool newsroom](https://retool.com/newsroom/retool-extends-enterprise-governance-to-vibe-coded-apps)

**Public exposure**
- About 380,000 publicly accessible vibe-coded assets were found, about 5,000 of them leaking sensitive data (cited via Axios) — [Retool: enterprise vibe coding](https://retool.com/resources/enterprise-vibe-coding) (secondary, unverified)

**Uber's mitigations**
- Data leakage and credentials: apps hold no credentials, calls carry the verified person's identity, and unauthenticated calls are refused — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Exposure: apps are private by default, with explicit grants — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Destructive actions: a DM confirmation with a 30-minute window — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Agent overreach: the support bot cannot take admin actions — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Bad deploys: versioning, rollback, staging slots and headless-browser verification. Graduated apps need a git main-branch release — [Uber blog](https://www.uber.com/us/en/blog/ai-vibe-coding/)
- Tool exposure: tools are disabled by default with owner review, and the gateway enforces tool-level ABAC and PII redaction — [Uber MCP Gateway](https://www.uber.com/us/en/blog/designing-mcp-gateway/)
- Delegation provenance: per-hop JWTs with `act_chain`, plus audit dashboards — [Uber agent identity](https://www.uber.com/us/en/blog/solving-the-agent-identity-crisis/)
- Cost: spend tiers, 50/80/100% nudges and session anti-pattern detection — [Uber Software Factory](https://www.uber.com/us/en/blog/efficient-software-factory/)

**Other companies**
- Shopify: a $250/day token alert and mandatory senior review for merged code. Named risks are "comprehension debt" and the review bottleneck — [BVP Atlas](https://www.bvp.com/atlas/inside-shopifys-ai-first-engineering-playbook)
- Block: an MCP allow-list enforced in the client, and in-house servers built for security and control — [All Things Open](https://allthingsopen.org/articles/block-scaled-mcp-12000-employees-15-job-functions); [dev.to](https://dev.to/conorbronsdon/allow-list-mcp-servers-before-a-company-wide-rollout-5c9a)
- Retool: writes require human approval, and backend code is statically analyzed — [Retool: enterprise vibe coding](https://retool.com/resources/enterprise-vibe-coding)
- Lovable: separate publish/approve permissions and an external-sharing kill switch — [Lovable blog](https://lovable.dev/blog/security-for-non-technical-teams)
- A CISO argues that enterprises should provide approved AI development environments that enforce controls, rather than ban vibe coding — [International Security Journal](https://internationalsecurityjournal.com/vibe-coding-tricentis-it-cisos/)

### Inferences
- Uber's design lets sprawl happen but makes it harmless. 30,000 apps exist, but only about 7,500 are used weekly and 1,825 have 3+ users. Private-by-default plus identity passthrough means an abandoned app cannot leak more than its viewer could already see.
- That model does not cover:
  - apps that write data;
  - scheduled/Airflow pipelines that materialize data into app storage (whose identity runs the refresh?);
  - long-running agents acting with no human present.
  A persistent-agent extension would need Uber-style delegated identity (`act_chain`, short-lived tokens) and explicit owner and expiry policies.

### Gaps
- No public Uber data on incidents, data-leak events, app retirement/TTL policies, ownership transfer when employees leave, or security review of generated code.
- How Uber handles the identity used by scheduled data refreshes is not stated.
