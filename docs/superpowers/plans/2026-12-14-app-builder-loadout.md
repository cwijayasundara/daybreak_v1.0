# App Builder Catalogue, Loadout and Recipe Graph Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let people build a Daybreak app by picking a template and a loadout of curated parts (MCP servers, tools, skills, system prompt). The picks are saved as a recipe that configures the builder agent, limits what the running app may call, and is shown as a live recipe graph.

**Architecture:** A file-based catalogue (`backend/catalogue/` + `backend/skills/`) is loaded and validated at startup. A recipe (JSON) lives on the app as a draft and is frozen onto each version. Recipes drive four things: builder assembly (`builder.py`), a runtime call route plus SDK `daybreak.call` that runs read-only tools as the viewer, recipe-aware checks, browser check and judge, and a new React composer with an SVG recipe graph.

**Tech Stack:** Python 3.13, FastAPI, LangChain Deep Agents 0.7, langchain-mcp-adapters, FastMCP (`mcp`), PyYAML, httpx, Playwright, pytest + pytest-asyncio. React 19, TypeScript, Vite, plain CSS.

**Spec:** `docs/superpowers/specs/2026-12-14-app-builder-loadout-design.md` (project root). Read it before any task.

## Global Constraints

- Models: builder `openai:gpt-6-luna`, judge `openai:gpt-6.1-terra`. Don't introduce Claude models.
- Keep the `window.vibe` alias, `/sdk/vibe.js`, and the `vibe` infra names.
- Schema changes must work on SQLite and Postgres (`db.py` uses `?` placeholders). Existing rows with no recipe behave as the **legacy recipe**: enterprise-data with all its tools, daybreak-app + data-access, prompt `plain`.
- Runtime is **read-only**: a tool is callable from a running app only if its server YAML marks it `readonly: true` and `runtime: true`.
- Locked: `daybreak-app` is always in every recipe. `data-access` is in a recipe exactly when `enterprise-data` is.
- The platform rules (`SYSTEM_PROMPT`) come first in the builder prompt and take precedence. A catalogue prompt is appended under "Voice and priorities".
- During the gate's browser check, slack-read answers from fixtures, never from real Slack.
- No emails from people-directory. slack-read `limit` is capped at 50. Slack responses are cached per viewer for 60 s.
- The UI stays in the current stack (React + `styles.css`), with no graph library.
- Tests follow `backend/tests` style and use `conftest.py` fixtures (`settings`, `registry_settings`, `store`, `data`, `FakeJudge`, `write_app`). Run from `backend/` with `uv run pytest`.
- Git: only `backend/` is a repository, and it has no commits yet. `web/` and `docs/` are not versioned. Task 0 makes a safe baseline commit.

## Review Focus

1. **Existing apps, whose recipe is NULL, keep working unchanged.** That covers live viewing, `daybreak.query`, staging and the builder. Owner: Task 3 (`test_legacy_apps_get_the_legacy_recipe`) and Task 6 (`test_legacy_app_data_calls_are_not_gated`).
2. **A live app whose Slack token was removed after publish** gets 503 "not connected". It must not get a 500 or a hang. Owner: Task 5 (`test_unavailable_server_returns_503`).
3. **A typo in a catalogue YAML** fails startup with a message naming the file and the bad reference, not a stack trace deep in the builder. Owner: Task 1 (`test_bad_reference_names_the_file`).
4. **An SDK loaded from a slot, version, or live URL, and in the browser check's `/apps/check/v/0/`,** derives the right `{app, where, n}`. An unknown path sends no context and does not throw. Owner: Task 7 (`test_sdk_context_from_paths`).
5. **A viewer calling `/api/apps/{id}/call` by hand** for an app they can't see gets 404. For a `slot` or `v` they don't own they also get 404. Arguments with the wrong types get 400, not 500. Owner: Task 6 (`test_call_route_access_and_bad_args`).

---

## File Structure

```
backend/catalogue/templates/{dashboard,weekly-report,lookup,blank}.yaml
backend/catalogue/prompts/{plain,exec-brief,analyst,ops-watch}.md
backend/catalogue/servers/{enterprise-data,people-directory,slack-read}.yaml
backend/skills/{charts,tables-and-filters,report-layout}/SKILL.md      (new)
backend/skills/{daybreak-app,data-access}/SKILL.md                     (frontmatter + daybreak.call docs)
backend/src/daybreak/catalogue.py        load + validate catalogue, availability, hashes, public view
backend/src/daybreak/recipe.py           Recipe type, legacy/template defaults, validation, stale detection, allows()
backend/src/daybreak/servers/__init__.py server registry: id -> module
backend/src/daybreak/servers/enterprise.py   tool functions over EnterpriseData
backend/src/daybreak/servers/people.py       people-directory tools
backend/src/daybreak/servers/slack.py        slack-read tools, SlackReader (live/fixture), FIXTURES
backend/src/daybreak/servers/stdio.py        FastMCP stdio entry: python -m daybreak.servers.stdio <server-id>
backend/src/daybreak/runtime_calls.py    RuntimeCaller: gate + run a tool as a viewer
backend/src/daybreak/db.py               new columns + app_suggestions table + column migration
backend/src/daybreak/appstore.py         recipe storage, suggestions
backend/src/daybreak/server.py           catalogue/recipe/suggestion/call routes, data-route gating
backend/src/daybreak/sdk/daybreak.js     daybreak.call + X-Daybreak-App context header
backend/src/daybreak/browser_check.py    recipe-aware interception, fixtures for slack
backend/src/daybreak/checks.py           recipe-aware call checks
backend/src/daybreak/judge.py            recipe evidence + daybreak.call in prompt
backend/src/daybreak/staging.py          stage(..., recipe)
backend/src/daybreak/builder.py          assemble from recipe, suggest_part tool
backend/src/daybreak/app_mcp.py          legacy recipe on external staging
web/src/api.ts                           catalogue/recipe/suggestion types + calls
web/src/Composer.tsx                     Template -> Loadout -> Describe + graph (New app)
web/src/RecipeGraph.tsx                  radial SVG graph
web/src/LoadoutTab.tsx                   Loadout tab inside the builder view
web/src/App.tsx, web/src/styles.css      wire-up and styles
```

---

### Task 0: Baseline commit

**Files:** Modify: `backend/.gitignore`

- [ ] **Step 1:** Append `.env`, `.daybreak-data/`, `.pytest_cache/` to `backend/.gitignore`.
- [ ] **Step 2:** Run `git status --short`. Expected: no `.env` and no `.daybreak-data/` listed.
- [ ] **Step 3:** Run `uv run pytest -q`. Expected: everything passes (shared-registry tests may skip). Record the count as the baseline.
- [ ] **Step 4:** Commit: `git add -A && git commit -m "chore: baseline before app builder catalogue"`

---

### Task 1: Catalogue files and loader

**Files:**
- Create: `backend/catalogue/**` (all files listed in File Structure), `backend/skills/{charts,tables-and-filters,report-layout}/SKILL.md`, `backend/src/daybreak/catalogue.py`
- Modify: `backend/skills/daybreak-app/SKILL.md`, `backend/skills/data-access/SKILL.md` (frontmatter), `backend/src/daybreak/config.py` (add `catalogue_dir: Path`, default `BACKEND_ROOT / "catalogue"`), `backend/pyproject.toml` (add `pyyaml>=6.0`)
- Test: `backend/tests/test_catalogue.py`

**File formats (fixed):**

```yaml
# servers/<id>.yaml
name: People directory
description: Who is on which team and in which region.
icon: "👥"
module: people            # key in daybreak.servers.REGISTRY
requires: []              # setting names that must be truthy, e.g. [slack_bot_token]
tools:
  - {name: list_people, readonly: true, runtime: true, description: "..."}
  - {name: get_person,  readonly: true, runtime: true, description: "..."}
```

- **enterprise-data:** tools `whoami`, `list_datasets`, `describe_dataset`, `query_dataset`, all readonly and runtime.
- **slack-read:** `requires: [slack_bot_token]`, tools `list_my_channels`, `channel_history`.

```yaml
# templates/<id>.yaml
name: Dashboard
icon: "📊"
description: Live numbers and charts on company data.
servers: {enterprise-data: [list_datasets, describe_dataset, query_dataset, whoami]}
skills: [charts, tables-and-filters]
prompt: exec-brief
spec_hints: "Lead with 3-5 headline numbers, then one chart per question."
```

| Template | servers | skills | prompt |
|---|---|---|---|
| dashboard | enterprise-data (all 4) | charts, tables-and-filters | exec-brief |
| weekly-report | enterprise-data (all 4), people-directory (both) | report-layout, charts | exec-brief |
| lookup | enterprise-data (all 4), people-directory (both) | tables-and-filters | plain |
| blank | none | none | plain |

- **Prompts** (`prompts/<id>.md`): frontmatter `name`, `description`, then a body of 3 to 8 lines. `plain` has an empty body.
- **Skills:** add optional frontmatter `locked: true` to `daybreak-app` and `requires_server: enterprise-data` to `data-access`. Each new skill is under 60 lines and is a pointer-style guide like the existing ones. `charts` documents `daybreak.barChart`.

**Interfaces:**
- Produces, in `daybreak.catalogue`:
  - `class CatalogueError(Exception)`
  - `@dataclass(frozen=True) class ToolDef: name: str; readonly: bool; runtime: bool; description: str`
  - `ServerDef(id, name, description, icon, module, requires: tuple[str,...], tools: tuple[ToolDef,...], hash: str)`
  - `SkillDef(id, name, description, locked: bool, requires_server: str | None, path: Path, tokens: int, hash: str)`
  - `PromptDef(id, name, description, body: str, tokens: int, hash: str)`
  - `TemplateDef(id, name, icon, description, servers: dict[str, tuple[str,...]], skills: tuple[str,...], prompt: str, spec_hints: str)`
  - `Catalogue(servers: dict[str, ServerDef], skills: dict[str, SkillDef], prompts: dict[str, PromptDef], templates: dict[str, TemplateDef])`, with methods:
    - `availability(settings) -> dict[str, str | None]`: key `"server:<id>"`, value `None` if available, else the reason text (e.g. `"not connected: no Slack bot token"`)
    - `public(settings) -> dict`: the JSON for `GET /api/catalogue`, with lists of each kind including `available`, `reason`, `locked`, `tokens`
  - `load_catalogue(catalogue_dir: Path, skills_dir: Path) -> Catalogue`
- `hash` = the first 12 hex characters of the sha256 of the file bytes. `tokens` = `len(text) // 4` (skill: description + body; server: the sum of its tool descriptions plus 60 per tool).

- [ ] **Step 1: Write failing tests**

```python
def test_real_catalogue_loads(settings):
    c = load_catalogue(settings.catalogue_dir, settings.skills_dir)
    assert set(c.templates) == {"dashboard", "weekly-report", "lookup", "blank"}
    assert set(c.servers) == {"enterprise-data", "people-directory", "slack-read"}
    assert set(c.prompts) == {"plain", "exec-brief", "analyst", "ops-watch"}
    assert {"daybreak-app", "data-access", "charts", "tables-and-filters", "report-layout"} <= set(c.skills)
    assert c.skills["daybreak-app"].locked and c.skills["data-access"].requires_server == "enterprise-data"
    assert all(t.readonly and t.runtime for t in c.servers["enterprise-data"].tools)

def test_slack_unavailable_without_token(settings):
    c = load_catalogue(settings.catalogue_dir, settings.skills_dir)
    s = dataclasses.replace(settings, slack_bot_token=None)
    assert c.availability(s)["server:slack-read"].startswith("not connected")
    assert c.availability(dataclasses.replace(s, slack_bot_token="x"))["server:slack-read"] is None

def test_bad_reference_names_the_file(tmp_path, settings):
    shutil.copytree(settings.catalogue_dir, tmp_path / "cat")
    (tmp_path / "cat/templates/dashboard.yaml").write_text(
        "name: D\nicon: x\ndescription: d\nservers: {nope: []}\nskills: []\nprompt: plain\nspec_hints: ''\n")
    with pytest.raises(CatalogueError, match=r"dashboard\.yaml.*nope"):
        load_catalogue(tmp_path / "cat", settings.skills_dir)

def test_tool_not_on_server_and_duplicate_ids_fail(tmp_path, settings): ...
    # template listing enterprise-data: [send_mail] -> CatalogueError mentioning "send_mail";
    # a second file whose stem collides after lowercasing -> CatalogueError "duplicate"

def test_public_view_has_hashes_and_tokens(settings):
    pub = load_catalogue(settings.catalogue_dir, settings.skills_dir).public(settings)
    assert {"templates", "servers", "skills", "prompts"} <= set(pub)
    assert all(len(s["hash"]) == 12 and s["tokens"] > 0 for s in pub["skills"])
```

- [ ] **Step 2:** `uv run pytest tests/test_catalogue.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3:** Write the catalogue files and skills, then implement `catalogue.py`. Parse SKILL.md frontmatter with `yaml.safe_load` on the text between the first two `---` lines. Every error message starts with the path relative to `catalogue_dir` (or `skills_dir`).
- [ ] **Step 4:** `uv run pytest tests/test_catalogue.py -v`. Expected: PASS.
- [ ] **Step 5:** Commit `feat: curated catalogue and loader`

---

### Task 2: Recipe model

**Files:** Create `backend/src/daybreak/recipe.py`. Test `backend/tests/test_recipe.py`.

**Interfaces:**
- Consumes: `Catalogue` (Task 1).
- Produces, in `daybreak.recipe`:
  - `class RecipeError(ValueError)`
  - `@dataclass(frozen=True) class Recipe: template: str; servers: dict[str, tuple[str, ...]]; skills: tuple[str, ...]; prompt: str; hashes: dict[str, str]`, with `to_json() -> dict` and `@classmethod from_json(d: dict) -> Recipe`
  - `LEGACY_TEMPLATE = "legacy"`
  - `legacy_recipe(c: Catalogue) -> Recipe`: enterprise-data with all its tools, skills `("daybreak-app", "data-access")`, prompt `plain`, template `legacy`
  - `from_template(c: Catalogue, template_id: str) -> Recipe`
  - `normalize(c: Catalogue, raw: dict, settings, allow_stale: frozenset[str] = frozenset()) -> Recipe`: validates, adds the locked skills, adds or removes data-access, fills `hashes`, and sorts skills. Raises `RecipeError(message)` for an unknown id, a tool not on its server, an unavailable server, or a missing or unknown prompt. Parts whose `stale_parts` key is in `allow_stale` skip the availability and existence checks and are kept as they are.
  - `stale_parts(c: Catalogue, r: Recipe, settings) -> list[str]`: returns `"server:<id>"` / `"tool:<server>.<tool>"` / `"skill:<id>"` / `"prompt:<id>"` for parts that are missing or unavailable now
  - `runtime_allows(c: Catalogue, r: Recipe, server: str, tool: str) -> str | None`: `None` if allowed, else the reason
- `hashes` keys look like `"skill:charts"`, `"prompt:exec-brief"`, `"server:people-directory"`.
- **Rule:** `normalize` with a stale part raises. A *stored* draft can still hold stale parts. Task 6's `PUT` passes `allow_stale = set(stale_parts(stored draft))`, so only stale parts that were already there may stay.

- [ ] **Step 1: Write failing tests**

```python
def test_template_recipe_adds_locked_and_data_access(cat, settings):
    r = normalize(cat, from_template(cat, "dashboard").to_json(), settings)
    assert "daybreak-app" in r.skills and "data-access" in r.skills and r.prompt == "exec-brief"

def test_blank_has_only_daybreak_app(cat, settings):
    r = normalize(cat, from_template(cat, "blank").to_json(), settings)
    assert r.servers == {} and r.skills == ("daybreak-app",)

def test_removing_enterprise_data_drops_data_access(cat, settings):
    raw = from_template(cat, "dashboard").to_json(); raw["servers"] = {}
    assert "data-access" not in normalize(cat, raw, settings).skills

def test_unknown_tool_and_unavailable_server_rejected(cat, settings):
    raw = from_template(cat, "blank").to_json()
    with pytest.raises(RecipeError, match="send_mail"):
        normalize(cat, {**raw, "servers": {"enterprise-data": ["send_mail"]}}, settings)
    with pytest.raises(RecipeError, match="not connected"):
        normalize(cat, {**raw, "servers": {"slack-read": ["list_my_channels"]}},
                  dataclasses.replace(settings, slack_bot_token=None))

def test_runtime_allows_only_recipe_tools(cat, settings):
    r = normalize(cat, {**from_template(cat, "blank").to_json(), "servers": {"people-directory": ["list_people"]}}, settings)
    assert runtime_allows(cat, r, "people-directory", "list_people") is None
    assert "not in this app's recipe" in runtime_allows(cat, r, "people-directory", "get_person")
    assert "not in this app's recipe" in runtime_allows(cat, r, "enterprise-data", "query_dataset")

def test_stale_after_token_removed(cat, settings):
    s = dataclasses.replace(settings, slack_bot_token="x")
    r = normalize(cat, {**from_template(cat, "blank").to_json(), "servers": {"slack-read": ["channel_history"]}}, s)
    assert stale_parts(cat, r, dataclasses.replace(s, slack_bot_token=None)) == ["server:slack-read"]

def test_json_round_trip(cat, settings):
    r = normalize(cat, from_template(cat, "weekly-report").to_json(), settings)
    assert Recipe.from_json(r.to_json()) == r
```
(Add a `cat` fixture to `conftest.py`: `load_catalogue(settings.catalogue_dir, settings.skills_dir)`.)

- [ ] **Step 2:** Run `uv run pytest tests/test_recipe.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `recipe.py`.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit `feat: recipe model`

---

### Task 3: Recipe and suggestion storage

**Files:** Modify `backend/src/daybreak/db.py`, `backend/src/daybreak/appstore.py`. Test `backend/tests/test_recipe_storage.py`.

**Schema:**
- Columns `apps.recipe TEXT` and `versions.recipe TEXT`, both nullable, holding JSON.
- New table:

```sql
CREATE TABLE IF NOT EXISTS app_suggestions (
  id {serial}, app_id TEXT NOT NULL, kind TEXT NOT NULL, part_id TEXT NOT NULL, tools TEXT NOT NULL DEFAULT '[]',
  reason TEXT NOT NULL, status TEXT NOT NULL, created_at DOUBLE PRECISION NOT NULL)
```

- In `db.py`, add `MIGRATIONS = [("apps", "recipe", "TEXT"), ("versions", "recipe", "TEXT")]` and apply them after `SCHEMA` in both database classes:
  - Postgres: `ALTER TABLE t ADD COLUMN IF NOT EXISTS c TYPE`.
  - SQLite: check `PRAGMA table_info(t)` first, then `ALTER TABLE t ADD COLUMN c TYPE`.

**Interfaces** (AppStore; recipes pass in and out as JSON dicts so `appstore` doesn't import `recipe`):
- `create_app(owner, name, description="", recipe: dict | None = None) -> dict`
- `draft_recipe(app_id) -> dict | None` and `set_draft_recipe(app_id, recipe: dict, actor: str) -> None`. The setter writes an audit entry `recipe_changed` with detail `{"template": ...}`.
- `snapshot(app_id, note, src, recipe: dict | None = None) -> int`: stores `versions.recipe`.
- `version_recipe(app_id, n) -> dict | None`
- `add_suggestion(app_id, kind, part_id, tools: list[str], reason) -> dict`. `kind` is one of `server|skill|prompt`, and `status` starts as `"pending"`. A duplicate pending `(kind, part_id)` returns the existing row.
- `suggestions(app_id, status="pending") -> list[dict]` and `resolve_suggestion(app_id, sid: int, status: str) -> dict`. `status` is `accepted|dismissed`; raises `NotFound`.
- `None` means legacy. Callers turn it into `legacy_recipe(cat)`, so the store never invents one.

- [ ] **Step 1: Write failing tests** (they use the `store` fixture, so they run on both registries):

```python
def test_draft_recipe_round_trip_and_audit(store): ...      # create_app(recipe=R) -> draft_recipe == R; set -> audit has recipe_changed
def test_snapshot_freezes_recipe(store, tmp_path): ...      # snapshot(recipe=R1); set_draft(R2); version_recipe(n) == R1
def test_legacy_apps_get_the_legacy_recipe(store): ...      # create_app() -> draft_recipe is None; snapshot() -> version_recipe None
def test_suggestions_dedupe_and_resolve(store): ...         # two add_suggestion same part -> one row; resolve -> not in pending
def test_migration_adds_columns_to_old_sqlite(tmp_path): ... # create old-shape apps table, open SqliteDatabase, column exists
```

- [ ] **Step 2:** Run `uv run pytest tests/test_recipe_storage.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `uv run pytest -q` (the full suite, because the schema changed). Expected: PASS.
- [ ] **Step 5:** Commit `feat: store recipes and suggestions`

---

### Task 4: Server tool modules (enterprise, people, slack)

**Files:** Create `backend/src/daybreak/servers/{__init__,enterprise,people,slack,stdio}.py`. Test `backend/tests/test_servers.py`.

**Interfaces:**
- **Each module** exposes `def tools(ctx: ToolContext) -> dict[str, Callable[..., dict | list]]`. Every callable takes keyword arguments only and raises `AccessDenied` (403), `BadQuery` (400) or `Unavailable` (503).
- **`daybreak.servers`:**
  - `@dataclass class ToolContext: viewer: dict; settings: Settings; data: EnterpriseData; fixtures: bool = False`. Here `viewer` is a full user dict, which may be the synthetic restricted-viewer.
  - `class Unavailable(Exception)`
  - `REGISTRY: dict[str, module]`: `{"enterprise": enterprise, "people": people, "slack": slack}`
  - `def server_tools(module_key: str, ctx: ToolContext) -> dict[str, Callable]`
- **`enterprise.tools`:** `whoami`, `list_datasets`, `describe_dataset(dataset)`, `query_dataset(dataset, filters=None, group_by=None, metrics=None, order_by=None, limit=50)`, wrapping `ctx.data`.
- **`people.tools`:** `list_people(group: str | None = None, region: str | None = None) -> list[dict]` and `get_person(id: str) -> dict`. Both return `{id, name, title, groups, regions}` from `USERS`, never `email`. An unknown id raises `BadQuery` (Task 6 maps that to 404 via `NotFoundError`; define `class NotFoundError(BadQuery)` in `servers/__init__.py`).
- **`slack.tools`:** `list_my_channels() -> list[{id, name}]` and `channel_history(channel: str, limit: int = 20) -> list[{ts, user_name, text}]`. `limit` is clamped to 1..50.
  - **Live mode:**
    - Calls `{slack_api_url}/conversations.list` (types=public_channel), then `conversations.members` to keep only channels the viewer's mapped member id is in, then `conversations.history`. Uses `httpx.get` with a bearer token.
    - Results are cached in a module-level dict keyed `(viewer_id, method, args)` for 60 s.
    - `user_name` is resolved through the `slack_users` directory where it maps to a Daybreak user. Otherwise it is `"someone"`.
    - `text` is plain text with no files.
  - **Errors:** an unmapped viewer raises `AccessDenied("your Daybreak account isn't linked to Slack")`. No token raises `Unavailable("not connected: no Slack bot token")`. A channel the viewer isn't in raises `AccessDenied`.
  - **Fixture mode (`ctx.fixtures`):** answers from `FIXTURES`: channels `C001 #sales-wins` and `C002 #support-escalations`, with 3 messages each.
    - A viewer whose id equals the app owner (any real USERS id) sees both channels.
    - `restricted-viewer` sees only `C001`.
    - Fixture mode never makes an HTTP call.
- **`stdio.py`:** `python -m daybreak.servers.stdio <server-id>` builds a FastMCP named after the server id. It registers each tool listed in that server's catalogue YAML: the callable from `tools(ctx)` with `viewer=EnterpriseData.user(DAYBREAK_ACTING_USER)`, wrapped to return `json.dumps(result)` or `{"error": msg}`. Docstrings come from the YAML `description`. Keep `daybreak.mcp_server` as is, for the `daybreak-mcp` script.

- [ ] **Step 1: Write failing tests**

```python
def test_people_never_returns_email(ctx_for): assert all("email" not in p for p in tools_people(ctx_for("bob"))["list_people"]())
def test_people_filters(ctx_for): ...                 # list_people(region="EMEA") -> ids include bob, alice; not carol
def test_slack_unmapped_viewer_denied(ctx_for): ...   # settings.slack_users=(("alice","U1"),), viewer bob -> AccessDenied "linked to Slack"
def test_slack_no_token_unavailable(ctx_for): ...     # Unavailable "not connected"
def test_slack_live_filters_membership_and_caches(ctx_for, monkeypatch): ...
    # monkeypatch slack.httpx.get with a fake that records calls; alice=U1 member of C1 only of C1,C2;
    # list_my_channels -> [C1]; second call within 60s -> no new HTTP calls; channel_history("C2") -> AccessDenied
def test_slack_limit_clamped(ctx_for, monkeypatch): ... # limit=500 -> request param limit == 50
def test_slack_fixtures_owner_vs_restricted(ctx_for): ...
    # fixtures=True: alice -> 2 channels; restricted-viewer -> ["C001"]; no httpx calls (monkeypatch to raise)
```

- [ ] **Step 2:** Run `uv run pytest tests/test_servers.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the same command. Expected: PASS. Then smoke-test stdio: `DAYBREAK_ACTING_USER=alice timeout 5 uv run python -m daybreak.servers.stdio people-directory < /dev/null; echo $?` should exit without a traceback.
- [ ] **Step 5:** Commit `feat: people-directory and slack-read servers`

---

### Task 5: RuntimeCaller

**Files:** Create `backend/src/daybreak/runtime_calls.py`. Test `backend/tests/test_runtime_calls.py`.

**Interfaces:**
- Consumes: `Catalogue`, `Recipe`, `runtime_allows`, `stale_parts`, `server_tools`, `ToolContext`.
- Produces: `class RuntimeCaller: __init__(self, catalogue, settings, data, timeout: float = 10.0)` and `async def call(self, viewer: dict, recipe: Recipe, server: str, tool: str, args: dict, fixtures: bool = False) -> tuple[int, dict | list]`.

**Steps, in order:**
1. `runtime_allows` fails: 403 `{"detail": reason}`.
2. The server is unavailable now: 503 `{"detail": "<server>: not connected ..."}`.
3. The tool is gone from the catalogue or no longer readonly+runtime: 403.
4. Run the callable in `asyncio.to_thread` with `asyncio.wait_for(timeout)`. A `TypeError` from bad args gives 400. `AccessDenied` gives 403. `NotFoundError` gives 404. `BadQuery` gives 400. `Unavailable` gives 503. A timeout gives 504.
5. On success: 200 with the result.

- [ ] **Step 1: Write failing tests:** `test_allowed_call_runs_as_viewer` (bob's `query_dataset` rows are EMEA only), `test_tool_outside_recipe_is_403`, `test_unavailable_server_returns_503` (recipe frozen with slack while the token was set; caller settings without the token give 503 "not connected"), `test_bad_args_400` (`list_people(nope=1)`), `test_timeout_504` (monkeypatched slow tool, timeout 0.05).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run them. Expected: PASS.
- [ ] **Step 5:** Commit `feat: runtime caller`

---

### Task 6: HTTP routes (catalogue, recipe, suggestions, call, data gating)

**Files:** Modify `backend/src/daybreak/server.py`. Test `backend/tests/test_recipe_api.py`.

**Platform:** add `self.catalogue = load_catalogue(settings.catalogue_dir, settings.skills_dir)` and `self.caller = RuntimeCaller(self.catalogue, settings, self.data)`. Add a helper `recipe_of(app) -> Recipe` (draft, or legacy) and `version_recipe_of(app_id, n) -> Recipe`.

**Routes:**

| Method and path | Who | Behaviour |
|---|---|---|
| `GET /api/catalogue` | signed in | `catalogue.public(settings)` |
| `POST /api/apps` | signed in | Body `{name, description, template?: str, recipe?: dict}`. With neither `template` nor `recipe`, `recipe` stays NULL (legacy). Otherwise `normalize`; `RecipeError` gives 400. |
| `GET /api/apps/{id}/recipe` | owner | `{recipe, stale: [...], suggestions: [...], tokens: int}` |
| `PUT /api/apps/{id}/recipe` | owner | Body is a recipe dict. `normalize`, except that parts already in the stored draft which are stale now may stay (validate the rest; stale ones pass through unchanged). Gives 400 on `RecipeError`. |
| `POST /api/apps/{id}/suggestions/{sid}` | owner | Body `{accept: bool}`. Accept merges the part into the draft through `normalize` (400 if unavailable) and resolves the suggestion as `accepted`; otherwise `dismissed`. |
| `POST /api/apps/{id}/call` | see below | Body `{where: "live"|"slot"|"v", n: int, server, tool, args: dict}` |

**Call access:**
- `live` requires `can_view` and a published version. `n` is ignored and the published version is used.
- `slot` and `v` require the owner.
- Any failure gives 404 "no such app".
- Then `caller.call(user, version_recipe_of(...), ...)`. Audit `app_call` with `{"server", "tool", "status"}` only.

**Data gating:**
- `/api/data/datasets|describe|query` read the header `X-Daybreak-App: <app_id>:<where>:<n>`.
- If the header is present and resolves (same access rules as the call route), and that version's recipe is non-NULL, check `runtime_allows(cat, r, "enterprise-data", T)` with `T` = `list_datasets` / `describe_dataset` / `query_dataset`. Refusal gives 403 with the reason.
- With no header, an unresolvable header, or a NULL recipe, behave exactly as today.

**Publish and rollback:** allowed for a version whose recipe has stale parts. The response gains `"warning": "stale parts: ..."`, and the UI shows it as a toast. Test: `test_publish_stale_version_warns`.

**Chat:** before acquiring the lease, if `stale_parts(draft)` is non-empty, return 409 `"replace stale parts first: ..."`.

**`app_view`:** add `template` (from the draft, `legacy` if NULL) and `stale: bool`.

- [ ] **Step 1: Write failing tests** (`client_for` pattern from `test_server.py`):

```python
def test_catalogue_endpoint(client_for): ...                 # 200, 4 templates, slack-read available False (no token in tests)
def test_create_with_template_saves_recipe(client_for): ...  # POST template=dashboard -> GET recipe has charts + data-access
def test_create_rejects_unavailable_part(client_for): ...    # recipe with slack-read -> 400 "not connected"
def test_put_recipe_keeps_existing_stale_part(client_for, platform, monkeypatch): ...
def test_accept_suggestion_merges_into_draft(client_for, platform): ...
async def test_call_route_runs_as_viewer_and_respects_recipe(client_for, platform): ...
    # alice app recipe people-directory:list_people, staged+published+shared with bob;
    # bob call live list_people -> 200; get_person -> 403
async def test_call_route_access_and_bad_args(client_for, platform): ...
    # carol (not shared) -> 404; bob where=slot -> 404; args {"group": 5, "x": 1} -> 400
async def test_data_route_gated_by_recipe(client_for, platform): ...
    # blank recipe app published: query with X-Daybreak-App header -> 403; without header -> 200
async def test_legacy_app_data_calls_are_not_gated(client_for, platform): ...
def test_chat_blocked_when_stale(client_for, platform): ...  # 409 "stale"
```

- [ ] **Step 2:** Run `uv run pytest tests/test_recipe_api.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat: recipe, suggestion and runtime call routes`

---

### Task 7: SDK and recipe-aware browser check

**Files:** Modify `backend/src/daybreak/sdk/daybreak.js`, `backend/src/daybreak/browser_check.py`, `backend/src/daybreak/staging.py`. Test `backend/tests/test_browser_check.py` (extend) and `backend/tests/test_sdk.py` (new).

**SDK:**
- `function context()` matches `location.pathname` against `^/apps/([^/]+)/(live|slot|v)(?:/(\d+))?/` and returns `{app, where, n}` or `null`. For `live`, `n` is 0.
- Every request sends `X-Daybreak-App: app:where:n` when there is a context.
- `daybreak.call(server, tool, args)` POSTs to `/api/apps/<app>/call`. With no context it throws an Error with `status = 400` and message "daybreak.call works only inside a Daybreak app".
- Export `context` as `daybreak._context` for tests.

**Browser check:**
- `BrowserChecker.run(version_dir, user_id, shots_dir, recipe: Recipe | None = None)`. `None` means legacy.
- `BrowserChecker.__init__(self, data, required=True, caller: RuntimeCaller | None = None, catalogue=None)`.
- `_api` becomes async and handles `POST /api/apps/check/call`:
  - In the denied pass: 403.
  - Otherwise: `await caller.call(viewer, recipe, ..., fixtures=True)`.
  - Record these in `data_calls` with `path = "/api/call/<server>/<tool>"`.
- `/api/data/*` requests apply the same `runtime_allows` gate when the recipe is non-NULL.
- **The 403 rule in `_issues`:** a 403 in the owner or restricted pass is still an error, *except* a 403 whose detail contains "not in this app's recipe". That one is an error with the message "calls a part outside its recipe". The fixtures make slack fine for the restricted viewer, so no other exception is needed.
- `stage(store, judge, app_id, slot, note, browser=None, src=None, recipe: dict | None = None)` passes the recipe to `store.snapshot(..., recipe=recipe)`, `run_checks` (Task 8) and `browser.run`.
- `Platform` passes `caller` and `catalogue` into `BrowserChecker`.

- [ ] **Step 1: Write failing tests**

```python
async def test_sdk_context_from_paths(tmp_path):  # Playwright: load SDK on /apps/a1/slot/3/, /apps/a1/v/7/x/, /apps/a1/live/, /other/
    # -> {"app":"a1","where":"slot","n":3}, {...,"v",7}, {...,"live",0}, null
async def test_slack_app_uses_fixtures_in_all_passes(tmp_path, checker_with_recipe, monkeypatch):
    # app.js lists channels via daybreak.call("slack-read","list_my_channels"); recipe has slack-read (token set in settings);
    # httpx.get monkeypatched to raise; owner text contains "#support-escalations", restricted does not; denied shows error text; no error issues
async def test_call_outside_recipe_flagged(tmp_path, checker_with_recipe): ...  # "outside its recipe"
async def test_query_blocked_when_recipe_has_no_enterprise_data(tmp_path, checker_with_recipe): ...
```
Existing browser tests must pass unchanged, since `recipe=None` means legacy.

- [ ] **Step 2:** Run `uv run pytest tests/test_browser_check.py tests/test_sdk.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat: daybreak.call SDK and recipe-aware browser check`

---

### Task 8: Recipe-aware platform checks and judge

**Files:** Modify `backend/src/daybreak/checks.py`, `backend/src/daybreak/judge.py`. Test `backend/tests/test_appstore_and_staging.py` (extend) and `backend/tests/test_judge_prompt.py` (extend).

**Interfaces:**
- `run_checks(version_dir: Path, recipe: dict | None = None, catalogue: Catalogue | None = None) -> dict`. When `recipe` is non-None, scan `.js` and `.html` files:
  - ``CALL = re.compile(r"daybreak\.call\(\s*(['\"`])([^'\"`]+)\1\s*,\s*(['\"`])([^'\"`]+)\3")``: a pair outside the recipe gives an **error** "calls <server>.<tool>, which is not in this app's recipe".
  - `daybreak.call(` with a non-literal first or second argument gives a **warning** "the reviewer can't verify this call".
  - `daybreak.(query|describe|datasets)(` without the matching enterprise-data tool gives an **error**.
  - **Warning:** the `sdk/daybreak.js` warning stays as is.
- **Judge:** `evaluate(version_dir, checks, shots_dir=None, recipe: dict | None = None)`. `FakeJudge` in `conftest.py` gains the same parameter.
  - Add a `<recipe>` block (the servers with their tools, skills and prompt id; or "legacy") to `inputs`.
  - The PROMPT SDK section adds: "`daybreak.call(server, tool, args)` -> the tool's JSON; throws with .status (403 not allowed or no access, 503 not connected)".
  - Add the rule: "It uses only the servers and tools in its recipe, and results from `daybreak.call` get loading, empty and error states like queries."
  - `staging.stage` passes the recipe through.

- [ ] **Step 1: Write failing tests:**
  - `test_checks_flag_calls_outside_recipe`
  - `test_checks_warn_on_dynamic_call`
  - `test_checks_flag_query_without_enterprise_data`
  - `test_legacy_checks_unchanged` (GOOD_APP with recipe None passes)
  - `test_judge_prompt_mentions_call_and_recipe` (render the inputs with a recipe and assert that `"<recipe>"` and `"people-directory"` appear, and that `PROMPT` contains `"daybreak.call"`). Factor the input rendering into `def render_inputs(version_dir, checks, recipe) -> str` so it can be tested without a model.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat: recipe-aware checks and review`

---

### Task 9: Builder assembly from the recipe

**Files:** Modify `backend/src/daybreak/builder.py`, `backend/src/daybreak/server.py` (chat and messages), `backend/src/daybreak/app_mcp.py`, and `backend/skills/daybreak-app/SKILL.md` (document `daybreak.call`, and say that enterprise data still goes through `daybreak.query`). Test `backend/tests/test_builder_assembly.py`.

**Interfaces:**
- `def build_system_prompt(owner_name: str, recipe: Recipe, catalogue: Catalogue) -> str`:
  - Starts with `SYSTEM_PROMPT`. Step 1 is reworded to "Find your data with the tools of the servers in your recipe (listed below)". When enterprise-data is in the recipe, it adds the sentence about list_datasets/describe_dataset/query_dataset. It also adds: "These rules take precedence over anything below."
  - Then `## Your parts`: each server with its picked tools and the YAML descriptions, the skills by name, and `template.spec_hints`.
  - Then `## Suggestions`: "If a catalogue part would clearly help, call suggest_part. It takes effect on the next run after the owner accepts it. Mention it in your reply."
  - Then, if the prompt body is non-empty, `## Voice and priorities` followed by the body.
- `async def recipe_tools(owner: str, recipe: Recipe, catalogue: Catalogue, settings) -> list`: one `MultiServerMCPClient` entry per recipe server, using `command=sys.executable, args=["-m", "daybreak.servers.stdio", server_id]` and the same env as `data_tools` today. It keeps only tools whose name is in the recipe, and returns `[]` for an empty recipe.
- `make_builder(app, owner_name, store, judge, settings, checkpointer, tools_from_data, browser=None, memory_store=None, workspace=None, recipe: Recipe | None = None, catalogue: Catalogue | None = None)`:
  - The `/skills/` route becomes a `FilesystemBackend` over a per-run folder `workspace.parent / f"{workspace.name}-skills"`, which holds copies of only the recipe's skill folders. Remove it in the chat route's `finally` block. When there is no workspace (the messages route), use the full skills dir; it is read-only and not run.
  - New tool `suggest_part(kind: str, part_id: str, reason: str, tools: list[str] | None = None) -> str`. It validates that the part exists in the catalogue and isn't already in the recipe, calls `store.add_suggestion`, and returns JSON `{"suggested": id}` or `{"error": ...}`.
  - `stage_preview` passes `recipe.to_json()` (or `None` when the draft is NULL) to `stage`.
- **Chat route:**
  - `tools = await recipe_tools(app["owner"], recipe, p.catalogue, p.settings)`, unless `p._data_tools` is injected (for tests).
  - Emit SSE `{"type": "suggestion", "suggestion": {...}}` after a `suggest_part` tool result.
- **`app_mcp.py`:** `stage_preview` passes `recipe=store.draft_recipe(app_id)`, which is NULL (legacy) for apps that have none.

- [ ] **Step 1: Write failing tests**

```python
def test_prompt_platform_rules_first_then_voice(cat, settings): ...  # index(SYSTEM rules marker) < index("## Your parts") < index("## Voice and priorities")
def test_prompt_without_enterprise_data_omits_dataset_tools(cat, settings): ...
def test_plain_prompt_has_no_voice_section(cat, settings): ...
async def test_recipe_tools_filters_to_picked_tools(cat, settings): ... # people-directory:[list_people] -> tool names == {"list_people"}
async def test_skills_route_only_exposes_recipe_skills(store, cat, settings, tmp_path): ...
    # make_builder with workspace; ls /skills/ via the backend -> {"daybreak-app","charts"} for a blank+charts recipe
async def test_suggest_part_records_pending(store, cat, settings, tmp_path): ...  # invoke tool directly
```

- [ ] **Step 2:** Run `uv run pytest tests/test_builder_assembly.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat: assemble builder from recipe, suggest_part`

---

### Task 10: UI: composer, recipe graph, Loadout tab

**Files:** Modify `web/src/api.ts`, `web/src/App.tsx`, `web/src/styles.css`. Create `web/src/Composer.tsx`, `web/src/RecipeGraph.tsx`, `web/src/LoadoutTab.tsx`.

**Interfaces (`api.ts`):**
- **Types:**
  - `CatalogueT = { templates: TemplateT[]; servers: ServerT[]; skills: SkillT[]; prompts: PromptT[] }`
  - `ServerT = { id; name; description; icon; available: boolean; reason: string | null; tokens: number; tools: { name; description; runtime: boolean }[] }`
  - `SkillT = { id; name; description; locked: boolean; requires_server: string | null; tokens: number }`
  - `PromptT = { id; name; description; tokens: number }`
  - `TemplateT = { id; name; icon; description; servers: Record<string, string[]>; skills: string[]; prompt: string }`
  - `Recipe = { template: string; servers: Record<string, string[]>; skills: string[]; prompt: string; hashes?: Record<string,string> }`
  - `Suggestion = { id: number; kind: "server"|"skill"|"prompt"; part_id: string; tools: string[]; reason: string }`
- **Calls:**
  - `api.catalogue()`
  - `api.createWithRecipe(name, description, recipe)`
  - `api.recipe(id) -> {recipe, stale, suggestions, tokens}`
  - `api.setRecipe(id, recipe)`
  - `api.decideSuggestion(id, sid, accept)`
- **SSE:** add `{type:"suggestion"}` to the chat stream event union.

**Components:**
- **`<Composer catalogue onCreated(app, firstMessage)>`**
  - Left column:
    1. Template cards. A click replaces the recipe with the template's parts plus the locked ones.
    2. Loadout groups:
       - MCP servers: toggle; when on, show tool chips to untick.
       - Skills: toggles. Locked ones show 🔒 and are disabled. `data-access` follows enterprise-data automatically.
       - System prompt: radio.
       - Unavailable parts are disabled, with `title={reason}`.
    3. Name + description textarea + a "Build with this loadout →" button. It calls `createWithRecipe`, then hands back `firstMessage` = the description. `App.tsx` selects the app and sends that message through the existing `streamChat`.
  - Right column: `<RecipeGraph>`.
  - Server errors (400) show inline.
- **`<RecipeGraph recipe catalogue suggestions onAccept(sid) onDismiss(sid)>`**
  - An SVG with the centre node (the app name, or "New app").
  - Parts sit evenly on a ring of radius 0.36·min(w,h), in kind order: servers, skills, prompt.
  - Each server's tools sit on a small arc just outside their server node.
  - Suggestions are dashed nodes on the ring, with ✓ and × controls.
  - Nodes fade and scale in or out over 200 ms with a CSS transition on `transform`/`opacity`, keyed by part id.
  - Footer: `~{tokens/1000:.1f}k context tokens · reviewer on`. `tokens` is the sum of the picked parts' `tokens`.
- **`<LoadoutTab app>`**
  - Shows the same loadout editor and graph for an existing app, with a "Save loadout" button.
  - Stale parts are outlined in red with "stale part: replace before the next build".
- **`App.tsx` changes:**
  - "+ New app" sets `view` to a new main-area state `"compose"` that renders `<Composer>`. Remove the old `NewApp` form.
  - The builder view gets tabs "Build" (the current UI) and "Loadout".
  - The app list shows a "stale" badge when `app.stale`.

- [ ] **Step 1:** Run `cd ../web && npm run build` before changing anything. Expected: success (the baseline).
- [ ] **Step 2:** Implement the `api.ts` types and calls, then `RecipeGraph`, `Composer`, `LoadoutTab`, and the `App.tsx` wiring and styles. Reuse the existing CSS variables.
- [ ] **Step 3:** Run `npm run build`. Expected: no type errors and the build succeeds.
- [ ] **Step 4: Manual check.** Start `scripts/start-backend.sh` and `scripts/start-frontend.sh`, then sign in as alice. Confirm:
  - (a) the template cards preselect their parts, and the graph redraws;
  - (b) unticking enterprise-data removes data-access from the list and the graph;
  - (c) slack-read is greyed out with "not connected" when there is no token;
  - (d) Build creates the app and the builder starts streaming;
  - (e) a `suggest_part` from the builder appears as a dashed node, and accepting it adds it to the Loadout tab.
  Take screenshots of the composer and the Loadout tab.
- [ ] **Step 5:** Commit the backend repo if anything changed there. `web/` is not versioned, so list the changed web files in the task report.

---

### Task 11: End-to-end verification

- [ ] **Step 1:** Run `uv run pytest -q`. Expected: all pass. The count is the baseline plus the new tests.
- [ ] **Step 2:** With the servers running, build a "Weekly report" app as alice through the composer, stage it, publish it, and share it with bob. Then confirm:
  - the review card shows the recipe;
  - bob's live view shows only EMEA numbers;
  - `/api/apps/<id>/audit` contains `app_call` entries with no arguments.
- [ ] **Step 3:** Open a pre-existing app (legacy recipe) live as bob. Expected: it renders as before, and its Loadout tab shows template "legacy".
- [ ] **Step 4:** Update `README.md` (project root). Add a short "Catalogue and loadouts" section: where the catalogue files live, how to add a part, and what `daybreak.call` is.
