# Daybreak

An internal app platform with persistent agents (background research in `reports/`). Two halves:

- **Apps.** People describe an app in a web UI; a Deep Agents builder writes a spec and the app on enterprise
  data, stages it in one of 11 preview slots, and an independent reviewer model must pass it before it can go
  live. Owners publish, share with people or groups, and roll back. Apps hold no credentials: every data call
  runs as the person viewing the app.
- **Lanterns** (persistent agents). A Lantern works for one person while they are away: it wakes on a schedule,
  when its owner messages it, or when their apps change; reads company data as its owner; keeps its own
  long-term memory; reports to its owner's inbox; and asks before anything that reaches other people or changes
  what they see.

Daybreak is the fast lane; the Daylight factory (`learning_101/daylight_v1.0`) is the graduated lane apps move to
when they need git-release-only production.

| Role | Default | Setting |
|---|---|---|
| Builder (Deep Agents) | `openai:gpt-6-luna` | `DAYBREAK_MAIN_MODEL` (e.g. `ollama:qwen4:35b-a3b`) |
| Lanterns (Deep Agents) | same as the builder | `DAYBREAK_LANTERN_MODEL` |
| Pre-publish reviewer (openevals judge) | `openai:gpt-6.1-terra` | `DAYBREAK_JUDGE_MODEL` |

`OPENAI_API_KEY` is read from `.env` at the project root. `backend/.env` holds local, non-secret settings such as
`DAYBREAK_DATABASE_URL`. For Ollama, `DAYBREAK_OLLAMA_NUM_CTX` (default 65536)
and `DAYBREAK_OLLAMA_THINK=1` apply.

Renamed from "vibe" (the working name): apps published before the rename load `/sdk/vibe.js` and use
`window.vibe`, both still served as aliases. Infrastructure names (the `vibe` Postgres database and user, the
`vibe-apps` bucket, Docker volumes) and the builder-memory namespace keep the old name so no data moves.

## Getting started

You need Docker (running), [uv](https://docs.astral.sh/uv/), Node.js 20+ with npm, and an OpenAI API key, on a
macOS or Linux shell. Three scripts run everything:

| # | Script | Run it | What it does |
|---|---|---|---|
| 1 | `scripts/setup.sh` | once, and after pulling changes (safe to re-run) | Sets up the infrastructure and dependencies (details below). |
| 2 | `scripts/start-backend.sh` | terminal 1, keep it open | Starts the backend: the API **and the Lanterns (persistent agents)**, on http://127.0.0.1:8010. |
| 3 | `scripts/start-frontend.sh` | terminal 2, keep it open | Starts the UI with hot reload on http://127.0.0.1:5173. |

### First run

```bash
cp .env.example .env               # then put your key in it: OPENAI_API_KEY=sk-...
scripts/setup.sh                   # 1. infrastructure + dependencies (a few minutes the first time)
scripts/start-backend.sh           # 2. terminal 1: API + Lanterns
scripts/start-frontend.sh          # 3. terminal 2: UI
```

Open http://127.0.0.1:5173 and sign in as **Alice** (all regions), **Bob** (EMEA sales) or **Carol** (support).
Then, for example:
- **Apps:** "New app", describe it ("a dashboard of closed sales by region"), wait for the review card, publish.
- **Lanterns:** "New Lantern", pick a template, "Run now". Its notes arrive in **Inbox**.
- **Email:** in Inbox → Notifications, turn on email. Copies appear in Mailpit at http://127.0.0.1:8025
  (a local mail catcher: nothing leaves your machine).

The backend also serves a built copy of the UI at http://127.0.0.1:8010, so step 3 is optional if you are not
changing the UI (re-run `cd web && npm run build` after UI changes to refresh that copy).

### 1. `scripts/setup.sh`: infrastructure and dependencies

- Checks for Docker, uv, Node and npm, and that Docker is running.
- Creates `backend/.env` (from `backend/.env.example`) and `.env` (from `.env.example`) if missing, and adds a
  generated `DAYBREAK_SECRET_KEY` to `.env`. Warns if `OPENAI_API_KEY` is empty.
- Starts the containers in `docker-compose.yml` and waits until they are ready:

  | Service | Port | Used for |
  |---|---|---|
  | Postgres 16 | 5433 | platform records, agent conversations and memory, Lantern state (test database `vibe_test`) |
  | SeaweedFS (S3 API) | 8333 | app files, versions and review screenshots (buckets `vibe-apps`, `vibe-test`) |
  | Mailpit | 1025 (SMTP), 8025 (web) | catches Lantern emails locally |

- Installs Python dependencies and Playwright's Chromium (used by the review gate), creates the database tables
  and buckets, installs the UI dependencies and builds the UI.
- `--migrate` also moves data from the older local setup (SQLite files, local app folders) into Postgres and S3.

### 2. `scripts/start-backend.sh`: API and Lanterns

One process runs everything server-side: the HTTP API, the app builder and review gate, and the **Lantern
scheduler**, which wakes Lanterns on their schedules, messages, app changes, webhooks and data watches, and sends
email and Slack copies (with digests and quiet hours). On start it prints what it is running:

```text
Daybreak is up
  builder model     openai:gpt-6-luna
  reviewer model    openai:gpt-6.1-terra
  Lanterns          running here, checking every 15s (model openai:gpt-6-luna)
  state             Postgres; app files in S3 bucket vibe-apps
  email delivery    SMTP 127.0.0.1:1025 (Mailpit: http://127.0.0.1:8025)
  Slack delivery    off (no bot token)
  signed webhooks   available
```

- It refuses to start, with the fix, if Postgres or S3 is down or the port is taken.
- Options: `--reload` (restart on Python changes), `--no-lanterns` (API only, for a second server while another
  one runs the Lanterns), `DAYBREAK_PORT=8020` to use another port.
- Lanterns are safe to run on several servers at once (leases in Postgres), so `--no-lanterns` is a choice, not a
  requirement.

### 3. `scripts/start-frontend.sh`: the UI

Starts the Vite dev server on http://127.0.0.1:5173 with hot reload, proxying `/api`, `/apps` and `/sdk` to the
backend. It installs UI dependencies if needed and warns if the backend is not running. `WEB_PORT` changes its
port; if the backend runs on another port, pass the same `DAYBREAK_PORT` to both scripts.

### Stopping, restarting, resetting

| To | Do |
|---|---|
| stop the backend or UI | Ctrl+C in its terminal |
| stop the containers, keep the data | `docker compose stop` |
| start them again (no need to re-run setup) | `docker compose start`, then scripts 2 and 3 |
| wipe all data and start over | `docker compose down -v`, then `scripts/setup.sh` |

### Troubleshooting

| Message | Fix |
|---|---|
| "Docker is not running" | start Docker Desktop (or the Docker daemon), re-run setup |
| "Postgres is not running on :5433" / "S3 is not running on :8333" | `docker compose start` |
| "Port 8010 is already in use" | stop what is using it, or `DAYBREAK_PORT=8020` for both start scripts |
| "OPENAI_API_KEY is not set" | add it to `.env` at the project root, restart the backend |
| UI shows no data | the backend is not running, or is on another port than the UI proxies to |
| emails "waiting and retrying" | `docker compose start mail` (Mailpit) |

### Configuration

- `.env` (project root, never committed; secrets): `OPENAI_API_KEY`, `DAYBREAK_SECRET_KEY` (added by setup), and
  optionally `DAYBREAK_SLACK_BOT_TOKEN`, `DAYBREAK_SLACK_SIGNING_SECRET`, `DAYBREAK_SMTP_PASSWORD`.
- `backend/.env` (local, non-secret): models, `DAYBREAK_DATABASE_URL`, `DAYBREAK_S3_*`, SMTP and Slack directory
  settings, test settings. Unset `DAYBREAK_DATABASE_URL` or `DAYBREAK_S3_BUCKET` to fall back to SQLite or a local
  folder for that part. Both files list every option with comments (see the `.env.example` files).

### Tests

`cd backend && uv run pytest`. The Postgres and S3 variants use `DAYBREAK_TEST_DATABASE_URL` and
`DAYBREAK_TEST_S3_BUCKET` (created by setup.sh), each test in a throwaway schema and key prefix, and are skipped
if those services are not running. No test calls a model or sends real email or Slack messages.

### Other tools

The enterprise data MCP server also works with any MCP client, acting as one user:
`cd backend && DAYBREAK_ACTING_USER=bob uv run daybreak-mcp`.

### Build from an MCP client

For local development, register `uv` as a stdio command in your MCP client. Set `DAYBREAK_ACTING_USER`
to the same demo user on both servers and replace `/absolute/path/to/backend` with your checkout's backend path.

| MCP server | Arguments |
|---|---|
| `daybreak-apps` | `--directory /absolute/path/to/backend run python -m daybreak.app_mcp` |
| `enterprise-data` | `--directory /absolute/path/to/backend run daybreak-mcp` |

Ask the client to read `daybreak://skills/daybreak-app`, explore its datasets, create an app, and call
`stage_preview` with the complete set of UTF-8 source files, including `spec.md` and `index.html`. The result
includes the preview path, platform checks, and reviewer verdict. Open the preview in Daybreak as the same
demo user, then publish and share from the web UI. The MCP server uses the same database and object storage
settings as the web backend. Source sent through MCP belongs to the staged version. The web builder has a
separate draft. `DAYBREAK_ACTING_USER` is developer-selected local identity, so this is a trusted local process.

### Rotating the server secret key

`DAYBREAK_SECRET_KEY` encrypts stored webhook signing secrets. `DAYBREAK_SECRET_KEY_FALLBACKS` (comma-separated)
lists extra keys that can decrypt but never encrypt, which is what lets a rotation happen without breaking signed
webhooks.

- **One host:** stop the backend, run `scripts/rotate-secret-key.sh`, start the backend again. It stages a new
  key, makes it current, re-encrypts every stored secret, drops the old key, and shows a before/after count.
  `scripts/rotate-secret-key.sh --status` only reports. It refuses to run while a backend is up.
- **Several servers:** run the steps yourself from `backend/` with `uv run daybreak-secret-key <step>`, restarting
  every server after `stage` and after `promote` so no server writes with a key another cannot read:
  `stage` → restart all → `promote` → restart all → `reencrypt` → `finish` → restart all.
- `finish` refuses while any stored secret still needs an old key; `--force` drops such secrets (their owners
  must then issue new ones). Keys are never printed, only 8-character fingerprints; `.env` is edited atomically
  and keeps its permissions. Re-encryption and finish are written to the audit log.
- With keys in a secret manager instead of `.env`, set the same two variables there and use `status`,
  `reencrypt` and `finish` (pass `--env-file` pointing at a file with the current values, or edit the manager).

## How it fits together

- `backend/src/daybreak/builder.py`: `create_deep_agent` with the app workspace as its filesystem, read-only
  skills at `/skills/`, the enterprise MCP tools (acting as the app owner) and a `stage_preview` tool.
  Conversations persist per app in the LangGraph checkpointer. `/memories/` is a `StoreBackend` route on the
  LangGraph store, namespaced per person, so the builder remembers lasting preferences across all of that person's
  apps (`/memories/AGENTS.md` is loaded into its prompt). People can view and clear it in the UI.
- `persistence.py`: Postgres (`AsyncPostgresSaver` + `AsyncPostgresStore` on one psycopg pool) when
  `DAYBREAK_DATABASE_URL` is set, otherwise SQLite files in the data directory. `migrate.py` copies SQLite threads over.
- `staging.py`: snapshot workspace → version, deterministic checks (`checks.py`), a headless browser check
  (`browser_check.py`), then the judge (`judge.py`), then load into a slot. Each step must pass before the next runs.
  The judge sees only the spec, files, check results, browser text and screenshots, never the builder's
  conversation, and fails closed.
- `browser_check.py`: Playwright Chromium opens the version three times behind the production CSP: as the
  owner (real, row-filtered data); as a restricted viewer with the owner's groups but fewer regions (one region,
  or none for a single-region owner, which exercises the empty state); and with every data call answered 403.
  It fails on uncaught errors, blank pages, rejected or refused queries, outside requests or CSP violations, and
  warns when the restricted view looks identical to the owner's or names regions the viewer cannot see (signs of
  hard-coded data). Screenshots go to `checks/<n>/` (never served as app files). `DAYBREAK_BROWSER_CHECK=required|optional|off` (default required: no browser means no publish).
  Needs `uv run playwright install chromium` once.
- `appstore.py` / `db.py`: versions, slots, publish rules, rollback, sharing and the audit trail. Records live in
  Postgres when `DAYBREAK_DATABASE_URL` is set (SQLite `platform.db` otherwise; `DAYBREAK_REGISTRY_SCHEMA` optionally puts
  them in their own schema).
- `objects.py`: app files in S3-compatible object storage when `DAYBREAK_S3_BUCKET` is set (local `objects/` folder
  otherwise): `apps/<id>/workspace/` (the draft), `apps/<id>/versions/<n>/` (immutable, served to viewers, cached in
  memory), `apps/<id>/checks/<n>/` (gate screenshots, never served as app files). Each builder run checks the draft
  out to a scratch folder and commits it back, even on failure; staging uploads the exact files the gate checked.
  The data directory now only holds scratch folders.
- One builder run per app across all servers: a lease row in `run_leases` (taken atomically, renewed every 30 s,
  expiring after 120 s so a crashed server cannot block an app). The UI's "building" state reads the same lease.
  Publish needs passed checks and a passed review; a private app's owner may override a failed review, but a
  shared app may only run reviewed versions, and sharing requires a reviewed live version.
- `enterprise_data.py` / `mcp_server.py`: demo datasets with group access and per-region row filtering,
  exposed over MCP to the builder and, as the viewer, to running apps through their runtime API.
- `server.py`: FastAPI API, SSE chat stream, app hosting (staging slots and versions owner-only; live for
  shared viewers) with a strict Content-Security-Policy, and the built UI.
- `app_sandbox.py`: keeps running apps apart from the platform. `/apps/<id>/live/` (also `slot/<n>/`, `v/<n>/`) is a
  platform page that checks the viewer and holds a sandboxed iframe. The app's files load from `/apps/run/<token>/f/`
  under a CSP `sandbox` without `allow-same-origin`, so app code has no platform cookie, storage or API access, even
  when opened in its own tab. Its one credential is that token: one viewer, one app, read-only runtime calls under
  `/apps/run/<token>/api/`, 12 hours or until sign-out, with access re-checked on every call. Tokens appear in
  request paths, so treat access logs as sensitive.
- `sign_in.py`: sign-in sessions. The cookie is a random token (stored hashed, 12 hours, ended by sign-out). The
  password-free picker works only while `DAYBREAK_HOST` is this machine (the default); `DAYBREAK_DEV_LOGIN=on|off`
  overrides that. Leave it off on any server, proxy or tunnel other people can reach.
- **Data reads are audited** as `app_data` (from an app) or `data_read` (signed-in API): person, dataset and status,
  never filters or rows. They stay in the `audit` table and out of an app's activity list.
- `web/`: React UI: app list, builder chat, slot preview with review card, versions with publish/rollback,
  sharing, activity log.

## Catalogue and loadouts

Each app is built from a **recipe**: which data servers (and which of their tools), skills and voice prompt the
builder gets. People pick a template or tune the parts in the app's Loadout tab; apps created before this existed
have no recipe and behave as the **legacy** recipe (all enterprise-data tools, the `daybreak-app` and
`data-access` skills, prompt `plain`). `daybreak-app` is always included, and `data-access` exactly when
`enterprise-data` is. The platform rules come first in the builder prompt; a catalogue prompt is appended under
"Voice and priorities".

- **Where the parts live:** `backend/catalogue/servers/*.yaml` (data servers and their tools),
  `backend/catalogue/prompts/*.md` (voices), `backend/catalogue/templates/*.yaml` (starting recipes). Skills are the
  folders in `backend/skills/`. `GET /api/catalogue` lists everything with token costs.
- **Add a part:**
  - *Prompt or template:* drop a file in the matching folder (a prompt has `name` and `description` front matter).
  - *Skill:* add `backend/skills/<name>/SKILL.md` with `name` and `description` front matter.
  - *Server:* add `backend/catalogue/servers/<id>.yaml` with `name`, `description`, `module` (a module under
    `backend/src/daybreak/servers/`), `requires` (settings it needs, such as `slack_bot_token`) and a `tools`
    list. Each tool says `readonly` and `runtime`.
  - Restart the backend. A part whose file changes shows as stale in recipes that use it until it is replaced or
    re-saved.
- **`daybreak.call(server, tool, args)`:** how a running app reads from a catalogue server beyond the datasets
  (`daybreak.query` and friends), for example `daybreak.call("slack-read", "list_my_channels", {})`. It goes
  through the app's runtime API and runs as the person viewing the app. The runtime is read-only: a tool is callable only
  if its YAML marks it `readonly: true` and `runtime: true` and it is in the version's recipe. Each call is
  audited as `app_call` with server, tool and status, never the arguments.
- **Safety rules:** people-directory returns no email addresses; slack-read caps `limit` at 50 and caches per
  viewer for 60 s; during the review gate's browser check slack-read answers from fixtures, never real Slack.

## Lanterns (persistent agents)

- `lanterns.py`: definitions, schedules, the event inbox, runs, messages and approvals, all in the platform
  database (tables `lanterns`, `lantern_runs`, `lantern_events`, `lantern_messages`, `lantern_approvals`).
  - **Schedule:** manual, every N minutes (5 or more), or daily at HH:MM in a time zone (DST-safe).
  - **Triggers:** owner messages, app events (publish, rollback, share by a person), webhooks, and data watches.
  - **Each run** claims the pending events, gets them plus its last 5 run summaries in its prompt, and records a
    summary and a compact tool-call log. Runs fail closed: errors and timeouts (`DAYBREAK_LANTERN_TIMEOUT`,
    default 300 s) are recorded and never stop the scheduler.
  - **Failed runs give their events back.** They are tried again after 1 minute, then 5; after 3 failed runs they are
    dropped and the Lantern's notice says so. Runs cut short by a crash are closed and recovered by any server. A
    retry is a new run, so a message sent before the failure may be sent again.
  - **Budgets:** a daily run budget per Lantern (over budget: the slot is skipped, events are kept, the UI says
    why); at most 5 messages and 3 approval requests per run.
  - **One run per Lantern across all servers,** via the same lease table as builder runs; the scheduler re-checks
    under the lease. Resuming a paused Lantern schedules the next slot from now, not a burst of missed runs.
  - **Scheduler:** a loop in each server (`DAYBREAK_LANTERNS=on|off`, tick `DAYBREAK_LANTERN_TICK`, default 15 s);
    "Run now" and messages wake it immediately.
- `lantern_agent.py`: the agent for one run. `create_deep_agent` with the enterprise data tools (MCP, acting as
  the owner), Lantern tools, and memory at `/memories/` (LangGraph store, namespace
  `("daybreak", "lanterns", <id>, "memories")`, private to that Lantern). Each run is its own thread
  (`lantern:<id>:run:<n>`) in the checkpointer.
- **What a Lantern can do:**
  - *freely:* read data, notify its owner, list its owner's apps.
  - *only with the owner's approval:* message another person or group, publish a reviewed version, share a live
    app. Approvals wait in the owner's inbox for 72 h, then expire. Approving re-checks access at that moment
    (the publish gate still applies, the owner must still own the app), runs the action once, and tells the
    Lantern the outcome on its next run.
- **Webhooks** let outside systems (CI, a CRM, monitoring, Zapier) wake a Lantern.
  - **Endpoint:** `POST /api/hooks/lanterns/<id>`. The body is JSON or text, up to 64 KB. Optional
    `X-Daybreak-Source` and `Idempotency-Key` headers; a repeated key within 24 h is accepted once.
  - **Two ways to authenticate,** chosen per Lantern on its Webhook tab (which also switches the trigger on and
    off). Issuing one mode closes the other.
    - **Signed payloads** (recommended): the sender sends `X-Daybreak-Timestamp: <unix seconds>` and
      `X-Daybreak-Signature: v1=<hex>`, the HMAC-SHA256 of `"<timestamp>.<raw body>"` with the signing secret.
      Deliveries more than 5 minutes off, altered or replayed are refused (a replay of an accepted delivery is
      answered as a duplicate). Rotating keeps the previous secret valid for 24 h; senders may send both
      signatures meanwhile (`v1=old, v1=new`). The UI shows working shell (openssl) and Python examples.
    - **Bearer token:** `Authorization: Bearer <token>`.
  - **How credentials are kept:** each is shown once. A token is stored as a SHA-256 hash. A signing secret must
    be readable by the server, so it is stored encrypted (Fernet) under `DAYBREAK_SECRET_KEY`: a server key in
    the root `.env`, generated by `scripts/setup.sh`, shared by all servers. Without it, signed mode is
    unavailable. Losing it makes existing signing secrets unusable (owners issue new ones); to change it, rotate
    it (below).
  - **Answers:** 202 accepted; 401 for any bad credential (token, signature, timestamp) or an unknown Lantern (one
    answer, so nothing can be probed);
    409 paused; 413 too large; 400 bad JSON; 429 for more than 60 deliveries an hour or 100 undelivered.
  - **Untrusted input:** payloads reach the agent inside `<untrusted_webhook_payload>`, with instructions to treat
    them as data and never act on instructions inside them. For the message reviewer they count as evidence of
    what was received, not of what is true. Everything consequential still needs the owner's approval.
- `lantern_watches.py`: **data watches**, which wake a Lantern when the answer to a query changes.
  - **What a watch is:** a saved query over company data (the same shape as `query_dataset`, up to 500 rows), run as
    the owner every N minutes (5 or more) by the scheduler, with no model call. The first result is the baseline.
  - **What a change sends:** one `data_changed` event with a diff (rows added, removed and changed; rows matched on
    the `group_by` columns or the first column), on any change or only when rows are added (`rows_added`).
  - **Backlog:** changes that pile up while the Lantern is busy, paused or over budget stay one up-to-date event
    per watch, and a change that reverts before the Lantern looks is dropped. The baseline moves forward when a
    run that was given the event succeeds.
  - **Who sets them up:** the owner, on the Data watches tab, or the Lantern itself (`add_watch`, `list_watches`,
    `remove_watch`). At most 5 per Lantern.
  - **Safety:** each check is claimed atomically, so several servers never double-report. A watch whose query stops
    working (for example, the owner lost access) is marked broken with the error. Adding a watch whose result
    fills its row limit returns a warning, since changes beyond the limit are invisible.
- `lanterns_api.py`: `/api/lanterns` (create, update, pause/resume/retire, run now, message, runs, activity,
  memory), `/api/inbox` (messages to you or your groups, approvals waiting for you), `/api/approvals/{id}/decide`.
- UI (`web/src/Lanterns.tsx`): Lanterns list with status, create form with three templates, a page per Lantern
  (message box, run history with tool calls, messages and approvals, memory, settings), and an Inbox with
  approve/reject.

- `delivery.py`: **email and Slack delivery** of Lantern messages and approval requests.
  - **Copies, not a new home:** the inbox stays the record and approvals are only decided in Daybreak. Each person
    opts in per channel under Inbox > Notifications, and can choose whether approval requests notify them too.
  - **Addresses come from the directory,** never from users: `email` on each user (demo: `@example.com`), Slack
    member IDs from `DAYBREAK_SLACK_USERS`. Messages to a group reach each opted-in member.
  - **Outbox:** a `deliveries` row per person and channel, queued when the message or approval is created, claimed
    atomically by any server's scheduler (a stuck claim is retried after 2 minutes), retried with backoff (1 min,
    5 min, 30 min, 2 h; 5 attempts). Permanent errors (unknown Slack user, revoked token, refused address) fail at
    once. Just before sending it re-checks: still opted in, still a member, approval still pending.
  - **Plain and safe formatting:** email is text/plain with headers stripped of line breaks; Slack text has
    `& < >` escaped, so a message cannot ping `@channel`, mention people or disguise a link, and link previews are
    off. `DAYBREAK_DELIVERY_CONTENT=link` sends only a pointer, never message text.
  - **Digests and quiet hours,** per person: each message right away, an hourly digest, or a daily digest at a
    chosen time, in the person's time zone; and an optional quiet window (it may cross midnight). Digested
    messages wait as `held` rows and go out as one email and one Slack message per person, each item re-checked
    just before sending; a batch retries together. Anything due during quiet hours, digests included, waits for
    the window to end (waiting is not counted as an attempt), and turning quiet hours off releases it at once.
    Approval requests are never bundled, because they need a decision, but they do respect quiet hours. Changing
    the digest setting moves already-held messages to the new time (or releases them when digests are turned off).
  - **Per-Lantern "right away":** a recipient can exempt particular Lanterns from their own digest (on the
    Lantern's Settings tab, or "send right away" on a message in the inbox). It is the recipient's choice, never
    the owner's, so nobody's Lantern can get around someone else's digest. Allowed for your own Lanterns and those
    that have messaged you (directly or through a group). Quiet hours still apply. Turning it on releases that
    Lantern's messages already waiting in the digest.
  - **Approve from Slack** (`slack_interactions.py`): with `DAYBREAK_SLACK_SIGNING_SECRET` set, approval requests in
    Slack carry Approve (with a confirm step) and Reject buttons. Slack posts clicks to `/api/slack/interactions`
    (set it as the app's Interactivity Request URL: `<DAYBREAK_PUBLIC_URL>/api/slack/interactions`, which must be
    reachable by Slack; locally use a tunnel). Each click is checked against Slack's signature (5-minute window),
    optionally the workspace (`DAYBREAK_SLACK_TEAM_ID`); the Slack member is mapped to a Daybreak user through the
    directory and must own the Lantern. The decision goes through the same path as the UI (atomic, re-checked,
    audited with `via: slack`), so replays and double clicks change nothing. Message approvals only get buttons
    when the message text is shown (not in `link` mode). Whenever a request is decided anywhere, or expires, its
    Slack copies are updated to show the outcome. Without a signing secret the endpoint returns 404.
  - **Settings:** SMTP in `backend/.env` (`DAYBREAK_SMTP_HOST/PORT/SECURITY/FROM/USER`), secrets in the root `.env`
    (`DAYBREAK_SMTP_PASSWORD`, `DAYBREAK_SLACK_BOT_TOKEN` for a bot with `chat:write` and `im:write`,
    `DAYBREAK_SLACK_SIGNING_SECRET`),
    `DAYBREAK_PUBLIC_URL` for links. Locally, Mailpit (docker-compose) catches all mail: http://127.0.0.1:8025.

## Not done yet (next steps)

Before real users:
- Real sign-in (OIDC/SSO) instead of the password-free user picker. Sessions themselves are ready for it
  (`sign_in.py`).
- Real enterprise data behind an MCP gateway with per-user token exchange, instead of the demo database.
- Blocking database and S3 calls inside async handlers should move to worker threads before high load.
- Secrets in a vault, a container image for the server, CI, TLS, backups and bucket lifecycle rules.

Quality and safety:
- Judge calibration against human-labelled versions (gpt-6.1-terra vs gpt-6.1-sol vs a non-OpenAI judge).
- Cost controls: token metering and per-person budgets across builder and Lantern runs (today: a daily run
  budget per Lantern and per-run caps), rate limits.
- Tracing (LangSmith or Langfuse).
- App lifecycle: delete and transfer with confirmation, ownership when people leave, version retention.
- The Ollama qwen4:35b-a3b builder path is wired but untested.

Lanterns, next:
- Calibrate the message reviewer on human-labelled messages, as for the app judge; consider reviewing owner
  notifications too (today only messages to others are reviewed).
- Data watches today poll (cheap SQL, no model); with a real warehouse, use change feeds or CDC instead.
- Ownership changes: pause a person's Lanterns automatically when they leave or lose access.
- Background runs on LangSmith Agent Server (or Managed Agents) instead of the in-server scheduler.

Next product steps:
- The graduated, Daylight-style lane for apps that need git-release-only production.
