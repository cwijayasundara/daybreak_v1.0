"""Deterministic platform checks a version must pass before the judge sees it."""
import re
import shutil
import subprocess
from pathlib import Path

MAX_BYTES = 2_000_000
MAX_FILES = 60
TEXT_SUFFIXES = {".html", ".js", ".css", ".md", ".json", ".svg", ".txt"}
SECRET = re.compile(r"(sk-[A-Za-z0-9]{16,}|api[_-]?key\s*[:=]\s*['\"][^'\"]{8,}|password\s*[:=]\s*['\"][^'\"]+)", re.I)
EXTERNAL_ASSET = re.compile(r"<(script|link|img|iframe)[^>]+(src|href)\s*=\s*['\"](https?:)?//", re.I)
EXTERNAL_FETCH = re.compile(r"(fetch|XMLHttpRequest|WebSocket|EventSource)\s*\(\s*['\"`](https?:|wss?:)?//", re.I)


def run_checks(version_dir: Path) -> dict:
    issues: list[dict] = []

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
