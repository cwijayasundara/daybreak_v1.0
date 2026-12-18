"""The independent pre-publish judge (gpt-6.1-terra by default).

It sees only the evidence: the spec, the app's files and the platform check results,
never the builder's conversation. Errors fail closed.
"""
import asyncio
import base64
from pathlib import Path
from typing import Protocol

from openevals.llm import create_llm_as_judge

from daybreak.checks import TEXT_SUFFIXES
from daybreak.config import Settings
from daybreak.models import make_model

PASS_SCORE = 0.7
MAX_REVIEW_CHARS = 400_000     # spec and files together, about 100,000 tokens
CHARS_PER_CONTEXT_TOKEN = 2    # a local judge: files may fill about half the context; the rest is for the evidence


def max_review_chars(settings: Settings) -> int:
    """The most app text the judge can read in one review. Ollama drops what does not fit without saying so."""
    if settings.judge_model.startswith("ollama:"):
        return min(MAX_REVIEW_CHARS, settings.ollama_num_ctx * CHARS_PER_CONTEXT_TOKEN)
    return MAX_REVIEW_CHARS


VERDICT_SCHEMA = {
    "title": "verdict",
    "description": "Pre-publish review of an internal app.",
    "type": "object",
    "properties": {
        "pass": {"type": "boolean", "description": "true only if there are no blocker issues and score >= 0.7"},
        "score": {"type": "number", "description": "0 to 1"},
        "summary": {"type": "string", "description": "two sentences a non-engineer can read"},
        "issues": {"type": "array", "items": {"type": "object", "properties": {
            "severity": {"type": "string", "enum": ["blocker", "major", "minor"]},
            "message": {"type": "string"}}, "required": ["severity", "message"]}},
    },
    "required": ["pass", "score", "summary", "issues"],
}

_INTRO = """You are the independent pre-publish reviewer for an internal app platform. Employees build
small web apps on enterprise data with an AI builder; you decide whether a version may go live.
You see only the evidence below, not the builder's reasoning.

The platform SDK (/sdk/daybreak.js, provided by the platform, not part of the app's files):
- daybreak.me() -> {{id, name, title, groups, regions}}
"""
_SDK_DATA = """- daybreak.datasets(), daybreak.describe(dataset)
- daybreak.query(dataset, {{filters, groupBy, metrics, orderBy, limit}}) -> {{columns, rows, row_count, row_filter}}.
  rows are arrays in columns order; row_filter is a plain string such as "region in ['EMEA']";
  it throws an Error with .status (403 = no access) on failure. limit is capped at 1000.
"""
_SDK_CALL = """- daybreak.call(server, tool, args) -> the tool's JSON; throws with .status (403 not allowed or no access, 503 not connected)
"""
_SDK_CHART = """- daybreak.barChart(container, labels, values, opts) where opts {{format, color}} is optional, draws a horizontal bar chart with a zero axis;
  negative values are drawn to the left of the axis in a different colour.

Rules every app must follow:
"""
_NO_HARDCODED = "  The platform applies the viewer's own permissions, so data must never be hard-coded or embedded in files.\n"
_RULE_DATA = ("- It reads data only through the platform SDK (window.daybreak.query / describe / datasets / me from "
              "/sdk/daybreak.js).\n" + _NO_HARDCODED)
_RULE_DATA_AND_CALL = ("- It reads data only through the platform SDK (window.daybreak.query / describe / datasets / me, "
                       "and daybreak.call for its recipe's servers, from /sdk/daybreak.js).\n" + _NO_HARDCODED)
_RULE_CALL_ONLY = ("- It reads data only through daybreak.call (and daybreak.me) from /sdk/daybreak.js. Its recipe has no\n"
                   "  enterprise datasets, so it must not use daybreak.query, describe or datasets.\n" + _NO_HARDCODED)
_RULE_STATIC = ("- It is a static app with no data: its recipe has no servers, so it makes no data calls (no daybreak.query,\n"
                "  describe, datasets or call; daybreak.me is allowed). Company data must never be hard-coded or\n"
                "  embedded in files, and made-up figures must not be presented as real data.\n")
_RULE_SAFE = "- No credentials, no calls to outside sites, no external scripts or fonts.\n"
_RULE_STATES = "- It handles loading, empty results and permission errors ({thrower} throws) with a readable message.\n"
_RULE_RECIPE = "- It uses only the servers and tools in its recipe.\n"
_RULE_RECIPE_CALL = ("- It uses only the servers and tools in its recipe, and results from daybreak.call get loading, empty "
                     "and error states like queries.\n")
_OUTRO = """- It does what spec.md says, for the audience spec.md names, and meets each acceptance check in spec.md.
- Nothing misleading: labels, totals and chart axes must match the query that produced them.

Grade it. Mark something a blocker if it breaks a rule above or fails an acceptance check.
pass is true only if there are no blockers and score >= 0.7.

<spec_and_checks>
{inputs}
</spec_and_checks>

<app_files>
{outputs}
</app_files>

Screenshots from the headless browser check follow: as the owner, as a viewer with the owner's groups but
fewer regions (one region, or none, so results may be partial or empty), and with all data access denied.
For the restricted viewer, totals and lists must change to match their access; an informative empty state is
correct when they can see no regions.
Judge what a viewer actually sees. Use the visible text in browser_evidence when an image is unclear.
{attachments}
"""


def render_prompt(recipe: dict | None) -> str:
    """The judge's prompt template for a recipe: it describes only the SDK calls the recipe allows.
    query/describe/datasets need enterprise-data; daybreak.call needs another server; no servers is a static app.
    None (a legacy app) keeps the original text, which describes every SDK call."""
    if recipe is None:
        has_data = has_call = True
    else:
        servers = recipe.get("servers") or {}
        has_data = "enterprise-data" in servers
        has_call = any(s != "enterprise-data" for s in servers)
    sdk = _INTRO + (_SDK_DATA if has_data else "") + (_SDK_CALL if has_call else "") + _SDK_CHART
    if recipe is None:
        rules = (_RULE_DATA + _RULE_SAFE + _RULE_STATES.format(thrower="daybreak.query") + _RULE_RECIPE_CALL)
    elif has_data:
        rules = ((_RULE_DATA_AND_CALL if has_call else _RULE_DATA) + _RULE_SAFE
                 + _RULE_STATES.format(thrower="daybreak.query") + (_RULE_RECIPE_CALL if has_call else _RULE_RECIPE))
    elif has_call:
        rules = _RULE_CALL_ONLY + _RULE_SAFE + _RULE_STATES.format(thrower="daybreak.call") + _RULE_RECIPE
    else:
        rules = _RULE_STATIC + _RULE_SAFE
    return sdk + rules + _OUTRO


PROMPT = render_prompt(None)  # the legacy prompt


class Judge(Protocol):
    async def evaluate(self, version_dir: Path, checks: dict, shots_dir: Path | None = None,
                       recipe: dict | None = None) -> dict: ...


def _browser_evidence(checks: dict) -> str:
    b = checks.get("browser")
    if not b or not b.get("ran"):
        return "(browser check did not run)"
    parts = []
    restricted = b.get("restricted_viewer", {})
    for run, label in (("owner", "as the owner"),
                       ("restricted", f"as a viewer limited to regions {restricted.get('regions')}"),
                       ("denied", "with all data access denied (403)")):
        if run not in b:
            continue
        r = b[run]
        calls = ", ".join(f"{c['path']} -> {c['status']}" for c in r["data_calls"][:12]) or "none"
        parts.append(f'<run name="{run}" description="{label}">\n'
                     f"data calls: {calls}\nuncaught errors: {r['page_errors'][:3] or 'none'}\n"
                     f"visible text:\n{r['visible_text'][:2000]}\n</run>")
    return "\n".join(parts)


def _screenshots(shots_dir: Path | None) -> list:
    out = []
    for name in ("owner.png", "restricted.png", "denied.png"):
        p = shots_dir / name if shots_dir else None
        if p and p.exists():
            data = base64.b64encode(p.read_bytes()).decode()
            out.append({"mime_type": "image/png", "data": f"data:image/png;base64,{data}"})
    return out or [{"type": "text", "text": "(no screenshots)"}]


def _render_files(version_dir: Path) -> tuple[str, str]:
    """The spec, and every other file in full. Nothing is shortened or left out: what the judge is not shown,
    it cannot refuse. A file that is not text is listed by name and size."""
    spec_path = version_dir / "spec.md"
    spec = spec_path.read_text(errors="replace") if spec_path.exists() else "(no spec.md)"
    parts = []
    for p in sorted(version_dir.rglob("*")):
        if not p.is_file() or p == spec_path:
            continue
        data = p.read_bytes()
        try:
            text = data.decode()
        except UnicodeDecodeError:
            text = (data.decode(errors="replace") if p.suffix.lower() in TEXT_SUFFIXES
                    else f"(not text: {len(data)} bytes, contents not shown)")
        parts.append(f'<file path="{p.relative_to(version_dir)}">\n{text}\n</file>')
    return spec, "\n".join(parts) or "(no files)"


def _render_recipe(recipe: dict | None) -> str:
    if not recipe:
        return "legacy"
    servers = "; ".join(f"{s}: {', '.join(tools) or '(no tools)'}" for s, tools in (recipe.get("servers") or {}).items())
    return (f"servers: {servers or 'none'}\nskills: {', '.join(recipe.get('skills') or []) or 'none'}\n"
            f"prompt: {recipe.get('prompt') or 'plain'}")


def render_inputs(version_dir: Path, checks: dict, recipe: dict | None) -> str:
    spec, _ = _render_files(version_dir)
    summary = {k: v for k, v in checks.items() if k != "browser"}
    return (f"<spec>\n{spec}\n</spec>\n<recipe>\n{_render_recipe(recipe)}\n</recipe>\n"
            f"<platform_checks>\n{summary}\n</platform_checks>\n"
            f"<browser_evidence>\n{_browser_evidence(checks)}\n</browser_evidence>")


class LLMJudge:
    def __init__(self, settings: Settings):
        self.model_name = settings.judge_model
        self.max_chars = max_review_chars(settings)
        self._model = make_model(settings.judge_model, settings)
        self._evaluators: dict[str, object] = {}  # one evaluator per prompt variant

    def _evaluator(self, recipe: dict | None):
        prompt = render_prompt(recipe)
        if prompt not in self._evaluators:
            self._evaluators[prompt] = create_llm_as_judge(
                prompt=prompt, judge=self._model, output_schema=VERDICT_SCHEMA, feedback_key="publish_review")
        return self._evaluators[prompt]

    async def evaluate(self, version_dir: Path, checks: dict, shots_dir: Path | None = None,
                       recipe: dict | None = None) -> dict:
        spec, files = _render_files(version_dir)
        if (size := len(spec) + len(files)) > self.max_chars:     # fail closed, rather than review part of it
            message = (f"This app is too large to review in full: {size:,} characters of spec and files, and the "
                       f"limit is {self.max_chars:,}. Make it smaller, e.g. remove embedded data or unused code.")
            return {"pass": False, "score": 0.0, "summary": message, "judge_model": self.model_name,
                    "issues": [{"severity": "blocker", "message": message}]}
        inputs = render_inputs(version_dir, checks, recipe)
        try:
            raw = await asyncio.to_thread(self._evaluator(recipe), inputs=inputs, outputs=files,
                                          attachments=_screenshots(shots_dir))
            verdict = dict(raw) if isinstance(raw, dict) else dict(getattr(raw, "__dict__", {}))
            blockers = [i for i in verdict.get("issues", []) if i.get("severity") == "blocker"]
            verdict["pass"] = bool(verdict.get("pass")) and not blockers and float(verdict.get("score", 0)) >= PASS_SCORE
        except Exception as e:  # fail closed: an unreviewed version cannot go live
            verdict = {"pass": False, "score": 0.0, "summary": f"Review could not run: {e}", "issues": []}
        verdict["judge_model"] = self.model_name
        return verdict
