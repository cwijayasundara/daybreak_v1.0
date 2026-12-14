# Daybreak app builder: catalogue, loadout and recipe graph

Date: 2026-12-14 · Status: approved by the user (2026-12-14)

## Why

Today "New app" asks for a name, and the builder always runs with the same fixed system prompt, two skills and the
enterprise-data MCP server. The user wants builders to start from ready-made parts (templates, MCP servers, tools,
skills and system prompts), choose them explicitly, and see what the builder will work with. The UI should feel
distinctive, and the "context graph" should be visible.

This diverges on purpose from Uber's Vibe, where the agent picks skills itself and users only write a prompt. Daybreak
shows the parts, the user's picks really configure the builder, and the agent can only *suggest* more.

## Decisions (made with the user)

1. **Picks configure the builder.** They are not hints pasted into the prompt. The chosen parts are saved as the
   app's **recipe**, and the builder agent is assembled from that recipe: only those skills, MCP servers, tools and
   that system prompt.
2. **UI: the loadout flow with a constellation preview.** One screen: on the left, *1 Template → 2 Loadout →
   3 Describe*; on the right, a live **recipe graph** with the app at the centre and each part as a node around it.
3. **The platform team curates the catalogue.** There is no authoring UI. Catalogue entries are files in the repo and
   ship with releases.
4. **Picked MCP servers are usable by the running app**, as the viewer, **read-only first**. Writes and actions
   (posting to Slack, saving app data) come later, behind a confirm step.
5. **Launch catalogue** (accepted by the user):
   - Templates: Dashboard · Weekly report page · Lookup/search · Blank
   - MCP servers: enterprise-data (existing) · people-directory (new) · slack-read (new)
   - Tools: whatever each picked server exposes; each one can be unticked separately
   - Skills: daybreak-app 🔒 · data-access 🔒 · charts · tables-and-filters · report-layout
   - System prompts: Plain (default) · Exec brief · Analyst · Ops watch

## Goals

- A new app starts from a template, the user adjusts the loadout, describes the app, and the build begins, all on one
  screen.
- The recipe graph redraws on every pick, shows the agent's suggestions as dashed nodes, and shows an approximate
  context-token cost and whether the reviewer is on.
- The builder sees and uses only what the recipe contains.
- The running app can call read-only tools on the MCP servers in its recipe, as the viewer, through `window.daybreak`.
- Every version records the recipe it was built with. Platform checks and the reviewer verify that the app uses only
  what its recipe allows.

## Non-goals (this release)

- Users authoring or publishing catalogue entries, or writing custom system prompts.
- Runtime writes or side-effecting actions, and templates that need them (Tracker, Approval form).
- A node-by-node agent designer. The graph is a *view* of the recipe plus suggestion acceptance; it is not an editor
  for wiring.
- Lanterns using the catalogue. Lanterns keep their own templates.
- Real OAuth per user for external systems.

## Anti-goals (a failure even if it "works")

- A part in the catalogue or the graph that does nothing when picked.
- A system prompt from the catalogue that weakens platform rules (no hard-coded data, no secrets, no outside calls,
  review before publish).
- An app reaching a server or tool outside its recipe, or a viewer seeing data their own identity can't see.
- Breaking existing apps or the `window.vibe` alias.

## Approaches considered

| | Approach | Trade-off | Outcome |
|---|---|---|---|
| 1 | Picks configure the builder (recipe) | Most backend work; real, reproducible, checkable | **Chosen** |
| 2 | Picks pasted into the prompt as text | Cheap, but the builder may ignore them, so the screen over-promises | Rejected |
| 3 | Full visual agent designer (wire nodes) | Flexible; too much for non-engineers; a separate product | Rejected |

UI directions were also compared visually: A Constellation, B Loadout, C Living prompt. The user chose **B with A as
the live preview**. The mockups are in `.superpowers/brainstorm/`.

## Design

### Catalogue (files, curated)

New folder `backend/catalogue/`:

```
backend/catalogue/
  templates/<id>.yaml      name, icon, description, preselected parts, starter hints for spec.md
  prompts/<id>.md          frontmatter: name, description; body: the "voice and priorities" block
  servers/<id>.yaml        name, description, python module, tools [{name, readonly, runtime}],
                           requires (e.g. setting slack_bot_token), locked (bool)
```

Skills stay in `backend/skills/<name>/SKILL.md`. Their frontmatter gains an optional `locked: true`
(daybreak-app and data-access). New skills: `charts`, `tables-and-filters` and `report-layout`. They are
short, like the existing two. `charts` documents `daybreak.barChart` and any new SDK chart helpers.

A catalogue loader reads and validates everything at startup. Unknown references, a tool missing from its server, or
a duplicate id are startup errors. `GET /api/catalogue` returns all entries, each with `available` and a reason
when it is not available (for example "slack-read: not connected, no bot token"). An unavailable entry is shown
greyed out and can't be picked. Each entry carries a content hash, so a recipe records exactly what it used.

**Locked parts:** the daybreak-app and data-access skills, plus the platform system prompt. They are always in the
recipe and can't be unticked. enterprise-data is *not* locked, but every launch template except Blank preselects it.

### Recipe

A recipe is JSON:

```json
{ "template": "dashboard",
  "servers": { "enterprise-data": ["list_datasets", "describe_dataset", "query_dataset", "whoami"],
               "people-directory": ["list_people"] },
  "skills": ["daybreak-app", "data-access", "charts"],
  "prompt": "exec-brief",
  "hashes": { "skill:charts": "…", "prompt:exec-brief": "…", "server:people-directory": "…" } }
```

- **The draft recipe lives on the app record** (new `recipe` column, JSON). The owner can edit it in the New app
  screen and later in a **Loadout** tab of the existing builder view. Edits apply to the next builder run.
- **Each version stores a frozen copy** in a new `recipe` column on the versions table. This is not an app file,
  so viewers never see it. Rollback and publish use the version's own recipe at runtime.
- **Existing apps get a default "legacy" recipe:** enterprise-data with all its tools, the two locked skills, and the
  Plain prompt. This matches today's behaviour exactly.
- **The server validates every recipe** against the catalogue on save: known ids, available entries, tools that
  belong to their server, and locked parts present.

### Builder assembly (`backend/src/daybreak/builder.py`)

`make_builder` takes the recipe:

- **System prompt** = today's `SYSTEM_PROMPT` (the platform rules, unchanged) + a "Your parts" section listing the
  recipe + the chosen prompt's body under a "Voice and priorities" heading. The platform rules come first and say
  they take precedence.
- **Skills:** the `/skills/` route exposes only the recipe's skills. The agent must not be able to read an
  unselected skill.
- **MCP:** a `MultiServerMCPClient` entry for each recipe server (stdio, acting as the owner, as
  `data_tools` does today). Tools are filtered to the recipe's list.
- **New tool `suggest_part(kind, id, reason)`:** records a pending suggestion on the app (it is not added to the
  recipe) and emits an SSE event `{"type":"suggestion", ...}`. The UI draws it as a dashed node. Accepting it
  updates the draft recipe. The builder is told suggestions take effect on the next run, and that it should mention
  them in its reply.
- **`stage_preview`** freezes the current draft recipe onto the new version.

### Runtime calls from the running app

- **SDK** (`backend/src/daybreak/sdk/daybreak.js`): add `daybreak.call(server, tool, args)`, which returns
  the tool's JSON result and throws with `.status` like `query` does. The SDK works out which app and version it
  is serving from `location.pathname` (`/apps/<id>/live/`, `/slot/<n>/`, `/v/<n>/`) and sends that with
  the call.
- **Route:** `POST /api/apps/{app_id}/call` with body `{where: "live"|"slot"|"v", n, server, tool, args}`. It:
  1. checks that the viewer can see that app and version (`live` for anyone the app is shared with; `slot` and
     `v` for the owner only, as today's file routes do)
  2. resolves the version's frozen recipe and refuses (403) any server or tool not in it, or any tool not marked
     `readonly` and `runtime`
  3. runs the tool **as the viewer**, in-process (no subprocess per call), with a timeout, and returns its result
- **The recipe gate scopes the app, not the user.** A viewer calling the route by hand still gets only their own data,
  because every tool acts as the viewer. Log every call to the audit trail with counts only, no arguments or results.
- **The existing `/api/data/*` routes stay** as they are, for back-compat with published apps. New apps can use
  either. The daybreak-app skill tells the builder to keep using `daybreak.query` for enterprise data.

### New MCP servers

Each catalogue server is a Python module exposing `create(acting_user, settings) -> FastMCP`. The builder runs it
over stdio (like `daybreak.mcp_server`), and the runtime route calls the same tools in-process.

- **people-directory** is built from the user directory in `enterprise_data.USERS`.
  - `list_people(group?, region?)` returns `{id, name, title, groups, regions}` for people who share a group
    with the viewer.
  - `get_person(id)` returns the same, or 404.
  - Emails are not returned.
  - The synthetic "restricted-viewer" used by the browser check sees only themselves.
- **slack-read** uses the existing `slack_bot_token`, `slack_api_url` and the `slack_users` directory
  (`delivery.py`).
  - `list_my_channels()` returns public channels the viewer's mapped Slack member belongs to.
  - `channel_history(channel, limit<=50)` returns recent messages, only if the viewer is a member, with
    `{ts, user_name, text}`, plain text and no files.
  - A viewer with no Slack mapping gets 403 "your Daybreak account isn't linked to Slack".
  - If no token is set, the server is `available: false`.
  - Responses are cached per viewer for 60 seconds to respect Slack rate limits.

### Checks and review

- **Deterministic check** (`checks.py`, given the recipe): find `daybreak.call("server", "tool"` literals in
  `.js` files. A server or tool outside the recipe is an **error**. A non-literal call target is a **warning**
  ("the reviewer can't verify this call").
- **Judge prompt:** add `daybreak.call` to the SDK description and pass the recipe as evidence. A new rule: "uses
  only the servers and tools in its recipe; results from them get loading, empty and error states like queries do."
- **Browser check:** unchanged runs (owner, restricted, denied). The new servers must give sensible results for the
  synthetic restricted viewer and a clear 403 in the denied run.

### UI (`web/src`)

- **"New app"** opens a full-width composer in the main area, replacing the name-only form.
  - **Left column:**
    1. Template cards (icon, name, one line). Picking one preselects its parts. Blank preselects only the locked
       parts.
    2. **Loadout:** grouped rows for MCP servers (tools nested under each picked server as small toggles), Skills
       and System prompt (single choice). Locked parts show 🔒 and can't be toggled. Unavailable parts are greyed
       out, with the reason in a tooltip.
    3. **Describe:** app name and a textarea. "Build with this loadout" creates the app with the recipe and sends the
       description as the first builder message.
  - **Right column, the recipe graph:** an SVG radial layout with the app node at the centre, one ring for servers
    (their tools as small satellite nodes), skills and the prompt. It animates when parts are added or removed.
    Footer: approximate context tokens (characters ÷ 4 across the prompt, skill bodies and tool schemas) and
    "reviewer on".
- **In the builder view, a "Loadout" tab** shows the same editor and graph for an existing app. Pending
  suggestions appear as dashed nodes; click to accept, × to dismiss.
- **Keep it within the current stack** (React + plain CSS in `styles.css`), with no graph library unless the
  builder finds the radial layout unworkable without one.

## Constraints

- Stack: FastAPI backend, Deep Agents builder (`openai:gpt-6-luna`), judge `openai:gpt-6.1-terra`,
  Postgres/SQLite via `db.py`, S3/local objects, React + Vite UI. Don't default to Claude models.
- Keep the `window.vibe` alias and the `vibe` infra names.
- Schema changes must work on both SQLite and Postgres, and existing rows must get the legacy recipe.
- Tests use the existing `backend/tests` style. The fake Slack API is set through `slack_api_url`.

## Calls made after the builder check (Claude's calls; the user can overrule)

- **The recipe also gates enterprise data at runtime.** `daybreak.query`, `describe` and `datasets` send the
  same app and version context as `daybreak.call`. When that context names an app whose version has a non-legacy
  recipe without enterprise-data (or without the matching tool: `query_dataset` for `query`,
  `describe_dataset` for `describe`, `list_datasets` for `datasets`), `/api/data/*` returns 403.
  Legacy apps, and calls with no context, behave as today. `checks.py` treats a `daybreak.query`, `describe`
  or `datasets` call in an app without the matching tool as an error.
- **data-access is tied to enterprise-data.** It is locked *on whenever enterprise-data is picked*, and absent
  otherwise. Only daybreak-app is always locked. Step 1 of the platform rules becomes "find your data with the tools
  of the servers in your recipe". The rest of `SYSTEM_PROMPT` is unchanged. The judge prompt describes only the
  SDK calls the recipe allows. A Blank app with no servers is a valid static app. The browser check's "no data calls"
  stays a warning.
- **Catalogue drift:** a version's recipe hashes are kept for the record. Runtime calls are checked against the
  *current* catalogue as well as the frozen recipe: a tool that was removed, or is no longer `readonly` and
  `runtime`, returns 403. A server that is now unavailable returns 503 "not connected". The owner sees a "stale
  part" badge on that node and in the app list. A draft recipe containing a stale part can still be edited and saved,
  but a build is blocked until the stale part is removed or replaced. Publishing or rolling back a version with a
  stale part is allowed, with a warning.
- **Slack in the browser check uses fixtures (decided by the user).** During the gate's three browser runs,
  slack-read answers from a small canned dataset, never from real Slack. The owner sees two channels, the restricted
  viewer sees one, and the denied run gets 403. So no real messages reach screenshots or the reviewer model, and runs
  are repeatable. Previews the owner opens themselves, and live apps, use real Slack.
- **External MCP clients** (`app_mcp.py`): their apps get the legacy recipe, which is frozen at staging. The
  builder-side recipe isn't enforced there, because the client brings its own tools. Runtime gating still applies.
- **people-directory is a company directory:** every signed-in person can list everyone, with name, title, groups
  and regions, but not emails. The synthetic restricted-viewer sees the same list.

## Left to the builder

- Exact YAML field names and loader structure.
- How the `/skills/` route is limited to the recipe (a filtered backend or a per-run copy).
- In-process tool invocation mechanics for runtime calls.
- Graph layout maths and animation details.
- Wording of the three new skills and four prompts. Keep each short.
