"""Stage a draft: snapshot it as a version, check it, open it in a browser, review it, put it in a slot."""
import shutil
import tempfile
from pathlib import Path

from daybreak.appstore import IGNORED, AppStore
from daybreak.browser_check import BrowserChecker
from daybreak.catalogue import Catalogue, load_catalogue
from daybreak.checks import run_checks
from daybreak.config import load_settings
from daybreak.judge import Judge
from daybreak.recipe import Recipe


async def stage(store: AppStore, judge: Judge, app_id: str, slot: int, note: str,
                browser: BrowserChecker | None = None, src: Path | None = None, recipe: dict | None = None,
                catalogue: Catalogue | None = None) -> dict:
    """src is the folder to stage (the builder's scratch workspace); by default, the committed draft.
    recipe is the app's recipe as JSON; None means a legacy app. catalogue is loaded from settings when a recipe
    needs it and none is given."""
    if src is None:
        with store.checkout(app_id) as draft:
            return await stage(store, judge, app_id, slot, note, browser, draft, recipe, catalogue)

    with tempfile.TemporaryDirectory(dir=store.scratch) as tmp:
        # Check and upload one frozen copy, so the version is exactly what the gate saw.
        vdir, shots = Path(tmp) / "version", Path(tmp) / "shots"
        shutil.copytree(src, vdir, ignore=IGNORED)
        n = store.snapshot(app_id, note, vdir, recipe=recipe)
        if recipe is not None and catalogue is None:
            settings = load_settings()
            catalogue = load_catalogue(settings.catalogue_dir, settings.skills_dir)
        checks = run_checks(vdir, recipe, catalogue)
        if checks["passed"] and browser is not None:
            owner = store.get_app(app_id)["owner"]
            result = await browser.run(vdir, owner, shots, recipe=Recipe.from_json(recipe) if recipe else None)
            checks["browser"] = result
            checks["issues"] += result["issues"]
            checks["passed"] = not any(i["severity"] == "error" for i in checks["issues"])
            for png in sorted(shots.glob("*.png")) if shots.exists() else []:
                store.put_check_artifact(app_id, n, png.name, png.read_bytes())
        store.record_checks(app_id, n, checks)
        store.set_slot(app_id, slot, n)
        if checks["passed"]:
            verdict = await judge.evaluate(vdir, checks, shots, recipe=recipe)
        else:
            verdict = {"pass": False, "score": 0.0, "issues": [],
                       "summary": "Not reviewed: fix the platform check errors first."}
        store.record_verdict(app_id, n, verdict)
    return {"version": n, "slot": slot, "preview_url": f"/apps/{app_id}/slot/{slot}/",
            "checks": _for_agent(checks), "verdict": verdict}


def _for_agent(checks: dict) -> dict:
    """What the builder sees: issues plus a short browser summary (no screenshot paths, trimmed text)."""
    out = {k: v for k, v in checks.items() if k != "browser"}
    b = checks.get("browser")
    if b and b.get("ran"):
        out["browser"] = {
            run: {"visible_text": b[run]["visible_text"][:600], "data_calls": len(b[run]["data_calls"]),
                  "page_errors": b[run]["page_errors"][:3]}
            for run in ("owner", "restricted", "denied")
        }
        out["browser"]["restricted_viewer"] = b["restricted_viewer"]
    return out
