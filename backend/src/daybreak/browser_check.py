"""Headless browser check: open a staged version the way viewers would, three times.

Pass 1 ("owner") runs as the app owner against the real data layer. Pass 2 ("restricted") runs against real
data as a viewer with the owner's groups but fewer regions (one region, or none for a single-region owner), to
show the app respects narrower access and handles partial or empty results. Pass 3 ("denied") answers every
data call with 403, to prove the app explains the problem instead of crashing or going blank. All passes run
behind the production Content-Security-Policy, sandbox included. Everything is served through request interception, so no
server needs to be running.
"""
import json
from pathlib import Path
from urllib.parse import unquote, urlparse

from daybreak.app_sandbox import APP_CSP
from daybreak.catalogue import Catalogue
from daybreak.enterprise_data import USERS, AccessDenied, BadQuery, EnterpriseData
from daybreak.recipe import Recipe, legacy_recipe
from daybreak.runtime_calls import RuntimeCaller, data_gate

ALL_REGIONS = sorted({r for u in USERS.values() for r in u["regions"]})
RUNS = (("owner", "as the owner"), ("restricted", "as a viewer with less access"), ("denied", "with data access denied"))

ORIGIN = "http://daybreak.check"
RUN = "/apps/run/check"           # what a viewer's frame loads: files under /f/, the runtime API under /api/
APP_PREFIX = f"{RUN}/f/"
SDK = Path(__file__).parent / "sdk" / "daybreak.js"
LOAD_TIMEOUT_MS = 15_000
IDLE_TIMEOUT_MS = 8_000
SETTLE_MS = 800
MIN_VISIBLE_CHARS = 1  # "blank" means no visible text at all
TEXT_EXCERPT = 3_000


CALL_PATH = "/api/call"
CORS = {"Access-Control-Allow-Origin": "*"}   # a sandboxed page has no origin of its own


class _Env:
    """What the passes share: the data layer and, for recipe-aware checks, the caller, catalogue and recipe."""

    def __init__(self, data, caller=None, catalogue=None, recipe=None):
        self.data, self.caller, self.catalogue, self.recipe = data, caller, catalogue, recipe


async def _api(env: _Env, user_id: "str | dict", deny: bool, method: str, path: str, body: str | None) -> tuple[int, "dict | list"]:
    data = env.data
    if path == "/api/me":
        return 200, EnterpriseData.user(user_id)
    denied = {"detail": f"{EnterpriseData.user(user_id)['id']} has no access to this data (browser check: access-denied pass)"}
    if path == CALL_PATH and method == "POST":
        if deny:
            return 403, denied
        if env.caller is None or env.catalogue is None:
            return 404, {"detail": "not found"}
        try:
            q = json.loads(body or "{}")
            server, tool = str(q["server"]), str(q["tool"])
        except (ValueError, KeyError, TypeError):
            return 400, {"detail": "server and tool are required"}
        recipe = env.recipe or legacy_recipe(env.catalogue)
        viewer = user_id if isinstance(user_id, dict) else EnterpriseData.user(user_id)
        return await env.caller.call(viewer, recipe, server, tool, q.get("args") or {}, fixtures=True)
    if not path.startswith("/api/data/"):
        return 404, {"detail": "not found"}
    if deny:
        return 403, denied
    if env.recipe is not None and env.catalogue is not None:
        reason = data_gate(env.catalogue, env.recipe, path)
        if reason:
            return 403, {"detail": reason}
    try:
        if path == "/api/data/datasets":
            return 200, data.list_datasets(user_id)
        if path.startswith("/api/data/describe/"):
            return 200, data.describe(user_id, path.rsplit("/", 1)[1])
        if path == "/api/data/query" and method == "POST":
            q = json.loads(body or "{}")
            return 200, data.query(user_id, q.get("dataset", ""), q.get("filters"), q.get("groupBy"),
                                   q.get("metrics"), q.get("orderBy"), q.get("limit", 200))
    except AccessDenied as e:
        return 403, {"detail": str(e)}
    except (BadQuery, ValueError, TypeError) as e:
        return 400, {"detail": str(e)}
    return 404, {"detail": "not found"}


async def _visit(browser, version_dir: Path, env: _Env, user_id: "str | dict", deny: bool, shot: Path) -> dict:
    root = version_dir.resolve()
    seen = {"console_errors": [], "page_errors": [], "external_requests": [], "data_calls": [], "load_error": None}
    context = await browser.new_context(viewport={"width": 1280, "height": 900})
    page = await context.new_page()
    page.on("console", lambda m: seen["console_errors"].append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: seen["page_errors"].append(str(e)))

    async def handle(route):
        req = route.request
        url = urlparse(req.url)
        if f"{url.scheme}://{url.netloc}" != ORIGIN:
            seen["external_requests"].append(req.url)
            return await route.abort()
        path = unquote(url.path)
        if path == "/favicon.ico":
            return await route.fulfill(status=204)
        if path in ("/sdk/daybreak.js", "/sdk/vibe.js"):
            return await route.fulfill(path=str(SDK), content_type="text/javascript", headers=CORS)
        if path.startswith(f"{RUN}/api/"):
            path = path.removeprefix(RUN)
            status, payload = await _api(env, user_id, deny, req.method, path, req.post_data)
            recorded = path
            if path == CALL_PATH:
                try:
                    q = json.loads(req.post_data or "{}")
                    recorded = f"/api/call/{q.get('server')}/{q.get('tool')}"
                except (ValueError, TypeError, AttributeError):
                    recorded = "/api/call/?/?"
            if path.startswith("/api/data/") or path == CALL_PATH:
                seen["data_calls"].append({"path": recorded, "status": status,
                                           "detail": payload.get("detail") if isinstance(payload, dict) else None})
            return await route.fulfill(status=status, json=payload, headers=CORS)
        if path.startswith(APP_PREFIX):
            rel = path[len(APP_PREFIX):] or "index.html"
            target = (root / rel).resolve()
            if target.is_dir():
                target = target / "index.html"
            if target.is_relative_to(root) and target.is_file():
                return await route.fulfill(path=str(target), headers={"Content-Security-Policy": APP_CSP, **CORS})
        return await route.fulfill(status=404, body="not found")

    await context.route("**/*", handle)
    text = ""
    try:
        await page.goto(ORIGIN + APP_PREFIX, wait_until="load", timeout=LOAD_TIMEOUT_MS)
        try:
            await page.wait_for_load_state("networkidle", timeout=IDLE_TIMEOUT_MS)
        except Exception:
            pass  # a page that keeps polling is not an error by itself
        await page.wait_for_timeout(SETTLE_MS)
        text = (await page.inner_text("body")).strip()
        shot.parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(shot), full_page=True)
    except Exception as e:
        seen["load_error"] = f"{type(e).__name__}: {e}"
    finally:
        await context.close()
    seen["visible_text"] = text[:TEXT_EXCERPT]
    seen["visible_chars"] = len(text)
    seen["screenshot"] = shot.name if shot.exists() else None
    return seen


def _issues(owner: dict, restricted: dict, denied: dict, restricted_regions: list[str]) -> list[dict]:
    out: list[dict] = []
    runs = {"owner": owner, "restricted": restricted, "denied": denied}

    def add(severity: str, message: str) -> None:
        out.append({"severity": severity, "message": message, "file": "browser"})

    for key, label in RUNS:
        run = runs[key]
        if run["load_error"]:
            add("error", f"page did not load {label}: {run['load_error'][:300]}")
            continue
        for err in run["page_errors"][:3]:
            add("error", f"uncaught error {label}: {err[:300]}")
        for msg in run["console_errors"]:
            if "Uncaught" in msg and not run["page_errors"]:
                add("error", f"uncaught error {label}: {msg[:300]}")
            elif "Content Security Policy" in msg or "Content-Security-Policy" in msg:
                add("error", f"blocked by the security policy {label}: {msg[:300]}")
        if run["external_requests"]:
            add("error", f"tried to reach outside sites {label}: {', '.join(run['external_requests'][:3])}")
        if run["visible_chars"] < MIN_VISIBLE_CHARS:
            hint = {"denied": " (it should explain that the viewer has no access)",
                    "restricted": " (it should show the viewer's own, possibly empty, results)"}.get(key, "")
            add("error", f"page is blank {label}{hint}")

    for key, label in RUNS[:2]:
        for call in runs[key]["data_calls"]:
            if call["status"] == 400:
                add("error", f"a data query was rejected {label}: {call['detail']}")
            elif call["status"] == 403 and "not in this app's recipe" in (call["detail"] or ""):
                add("error", f"calls a part outside its recipe {label}: {call['detail']}")
            elif call["status"] == 403:
                add("error", f"a data call was refused {label}, although that viewer has access: {call['detail']}")
            elif call["status"] >= 500:
                add("error", f"a data call failed {label} with {call['status']}")

    if not restricted["load_error"] and restricted["visible_chars"] and restricted["data_calls"]:
        if restricted["visible_text"] == owner["visible_text"]:
            add("warning", "the page looks the same for a viewer with less access; numbers may be hard-coded or cached")
        hidden = [r for r in ALL_REGIONS if r not in restricted_regions and r in restricted["visible_text"]]
        if hidden:
            add("warning", f"a viewer limited to {restricted_regions or 'no regions'} still sees the region names "
                           f"{hidden}; check nothing outside their access is shown")
    if not owner["load_error"] and not owner["data_calls"]:
        add("warning", "the app made no data calls when opened")
    if not denied["load_error"] and denied["data_calls"] and denied["visible_chars"] >= MIN_VISIBLE_CHARS:
        if denied["visible_text"] == owner["visible_text"]:
            add("warning", "the page looks the same when data access is denied; it may hide the error")
    return out


class BrowserChecker:
    """Runs the three passes and returns {"ran", "issues", "owner", "restricted", "denied", "restricted_viewer"}."""

    def __init__(self, data: EnterpriseData, required: bool = True, caller: RuntimeCaller | None = None,
                 catalogue: Catalogue | None = None):
        self.data = data
        self.required = required
        self.caller = caller
        self.catalogue = catalogue

    async def run(self, version_dir: Path, user_id: str, shots_dir: Path, recipe: Recipe | None = None) -> dict:
        """recipe None means a legacy app: all data tools, no other servers gated."""
        env = _Env(self.data, self.caller, self.catalogue, recipe)
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return self._unavailable("Playwright is not installed")
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch()
                try:
                    viewer = EnterpriseData.restricted_viewer(user_id)
                    owner = await _visit(browser, version_dir, env, user_id, False, shots_dir / "owner.png")
                    restricted = await _visit(browser, version_dir, env, viewer, False,
                                              shots_dir / "restricted.png")
                    denied = await _visit(browser, version_dir, env, user_id, True, shots_dir / "denied.png")
                finally:
                    await browser.close()
        except Exception as e:
            return self._unavailable(f"browser could not start: {type(e).__name__}: {e}")
        return {"ran": True, "issues": _issues(owner, restricted, denied, viewer["regions"]),
                "owner": owner, "restricted": restricted, "denied": denied,
                "restricted_viewer": {"groups": viewer["groups"], "regions": viewer["regions"]}}

    def _unavailable(self, why: str) -> dict:
        severity = "error" if self.required else "warning"
        return {"ran": False, "issues": [{"severity": severity, "file": "browser",
                                          "message": f"browser check did not run: {why}"}]}
