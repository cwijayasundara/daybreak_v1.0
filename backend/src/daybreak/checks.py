"""Deterministic platform checks a version must pass before the judge sees it."""
import re
import shutil
import subprocess
from pathlib import Path

from daybreak.catalogue import Catalogue
from daybreak.recipe import Recipe, runtime_allows

MAX_BYTES = 2_000_000
MAX_FILES = 60
TEXT_SUFFIXES = {".html", ".js", ".css", ".md", ".json", ".svg", ".txt"}
SECRET = re.compile(r"(sk-[A-Za-z0-9]{16,}|api[_-]?key\s*[:=]\s*['\"][^'\"]{8,}|password\s*[:=]\s*['\"][^'\"]+)", re.I)
EXTERNAL_ASSET = re.compile(r"<(script|link|img|iframe)[^>]+(src|href)\s*=\s*['\"](https?:)?//", re.I)
EXTERNAL_FETCH = re.compile(r"(fetch|XMLHttpRequest|WebSocket|EventSource)\s*\(\s*['\"`](https?:|wss?:)?//", re.I)

# window.vibe is the SDK's old name for window.daybreak (apps built before the rename), so both are checked.
CALL_START = re.compile(r"(?:daybreak|vibe)\.call\(")
CALL = re.compile(r"(?:daybreak|vibe)\.call\(\s*(['\"`])([^'\"`]+)\1\s*,\s*(['\"`])([^'\"`]+)\3")
DATA_CALL = re.compile(r"(?:daybreak|vibe)\.(query|describe|datasets)\(")
_DATA_TOOL = {"query": "query_dataset", "describe": "describe_dataset", "datasets": "list_datasets"}
# A string literal naming a platform API path: a raw fetch there would skip the recipe gate the SDK goes through.
PLATFORM_API = re.compile(r"""(['"`])[^'"`\n]*/api/(?:data|apps)/""")


def _check_recipe_use(text: str, recipe: Recipe, catalogue: Catalogue | None, name: str, issue) -> None:
    if PLATFORM_API.search(text):
        issue("error", "calls a platform API directly; use the daybreak SDK", name)
    literal = {m.start() for m in CALL.finditer(text)}
    for m in CALL_START.finditer(text):
        if m.start() not in literal:
            issue("warning", "daybreak.call has a non-literal server or tool, so the reviewer can't verify this call", name)
    for m in CALL.finditer(text):
        server, tool = m.group(2), m.group(4)
        problem = f"calls {server}.{tool}, which is not in this app's recipe"
        if tool not in recipe.servers.get(server, ()):
            issue("error", problem, name)
        elif catalogue is not None and (why := runtime_allows(catalogue, recipe, server, tool)):
            issue("error", f"calls {why}", name)
    data_tools = recipe.servers.get("enterprise-data", ())
    for fn in sorted({m.group(1) for m in DATA_CALL.finditer(text)}):
        if _DATA_TOOL[fn] not in data_tools:
            issue("error", f"uses daybreak.{fn}() but this app's recipe has no enterprise-data {_DATA_TOOL[fn]} tool", name)


def run_checks(version_dir: Path, recipe: dict | None = None, catalogue: Catalogue | None = None) -> dict:
    issues: list[dict] = []
    parsed = Recipe.from_json(recipe) if recipe is not None else None

    def issue(severity: str, message: str, file: str | None = None) -> None:
        issues.append({"severity": severity, "message": message, "file": file})

    files = [p for p in version_dir.rglob("*") if p.is_file()]
    rel = {str(p.relative_to(version_dir)): p for p in files}
    if "index.html" not in rel:
        issue("error", "index.html is missing at the app root")
    if "spec.md" not in rel:
        issue("error", "spec.md is missing; write the spec before building")
    if len(files) > MAX_FILES:
        issue("error", f"{len(files)} files; the limit is {MAX_FILES}")
    total = sum(p.stat().st_size for p in files)
    if total > MAX_BYTES:
        issue("error", f"app is {total} bytes; the limit is {MAX_BYTES}")

    for name, path in rel.items():
        if path.suffix not in TEXT_SUFFIXES:
            continue
        text = path.read_text(errors="replace")
        if SECRET.search(text):
            issue("error", "looks like a hard-coded credential; apps must never hold secrets", name)
        if path.suffix in {".html", ".js"}:
            if EXTERNAL_ASSET.search(text):
                issue("error", "loads an asset from another site; apps must be self-contained", name)
            if EXTERNAL_FETCH.search(text):
                issue("error", "calls an outside URL; read data only through /sdk/daybreak.js", name)
            if parsed is not None:
                _check_recipe_use(text, parsed, catalogue, name, issue)
        if path.suffix == ".html" and "/sdk/daybreak.js" not in text and name == "index.html":
            issue("warning", "index.html does not load /sdk/daybreak.js, so the app cannot read data", name)

    node = shutil.which("node")
    if node:
        for name, path in rel.items():
            if path.suffix == ".js":
                r = subprocess.run([node, "--check", str(path)], capture_output=True, text=True, timeout=20)
                if r.returncode != 0:
                    issue("error", "JavaScript syntax error: " + (r.stderr.strip().splitlines() or ["?"])[-1][:300], name)

    return {"passed": not any(i["severity"] == "error" for i in issues), "issues": issues,
            "files": sorted(rel), "bytes": total}
