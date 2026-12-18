"""Apps, versions, staging slots, publishing, sharing and the audit trail."""
import json
import mimetypes
import posixpath
import re
import shutil
import time
import uuid
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Iterator

from daybreak.db import Database, SqliteDatabase
from daybreak.objects import LocalObjectStore, ObjectStore

IGNORED = shutil.ignore_patterns(".*", "__pycache__")



class Blocked(Exception):
    """An action the platform refuses, with the reason shown to the user."""


class NotFound(Exception):
    pass


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (s or "app")[:40]


def _dump(recipe: dict | None) -> str | None:
    return None if recipe is None else json.dumps(recipe)


def _load(text: str | None) -> dict | None:
    return json.loads(text) if text else None


class AppStore:
    """Records live in the database; app files live in object storage:

    apps/<id>/workspace/...     the draft the builder edits (checked out to a scratch folder per run)
    apps/<id>/versions/<n>/...  immutable snapshots, served to viewers
    apps/<id>/checks/<n>/...    gate artifacts (screenshots), never served as app files

    data_dir holds only scratch folders, so any number of servers can share one database and bucket.
    """

    def __init__(self, data_dir: Path, slots: int = 11, db: Database | None = None,
                 objects: ObjectStore | None = None):
        self.root = data_dir
        self.slots = slots
        self.scratch = data_dir / "scratch"
        (self.scratch / "empty").mkdir(parents=True, exist_ok=True)
        self.db = db or SqliteDatabase(data_dir / "platform.db")
        self.objects = objects or LocalObjectStore(data_dir / "objects")
        # Versions are immutable, so their files can be cached forever (by app, version and path).
        self._version_file = lru_cache(maxsize=1024)(self._read_version_file)

    def _x(self, sql: str, args: tuple = ()) -> list[dict]:
        return self.db.execute(sql, args)

    # object keys
    @staticmethod
    def _ws(app_id: str) -> str:
        return f"apps/{app_id}/workspace/"

    @staticmethod
    def _ver(app_id: str, n: int) -> str:
        return f"apps/{app_id}/versions/{n}/"

    @staticmethod
    def _chk(app_id: str, n: int) -> str:
        return f"apps/{app_id}/checks/{n}/"

    def _upload_dir(self, src: Path, prefix: str) -> list[str]:
        keys = []
        for p in sorted(src.rglob("*")):
            rel = p.relative_to(src)
            if not p.is_file() or any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
                continue
            key = prefix + rel.as_posix()
            self.objects.put(key, p.read_bytes(), mimetypes.guess_type(p.name)[0])
            keys.append(key)
        return keys

    def _download_prefix(self, prefix: str, dest: Path) -> None:
        dest.mkdir(parents=True, exist_ok=True)
        for key in self.objects.list(prefix):
            data = self.objects.get(key)
            if data is None:
                continue
            target = dest / key[len(prefix):]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

    # drafts
    @contextmanager
    def checkout(self, app_id: str) -> Iterator[Path]:
        """A scratch copy of the app's draft. Call commit_workspace to save changes back."""
        self.get_app(app_id)
        d = self.scratch / f"{app_id}-{uuid.uuid4().hex[:8]}"
        try:
            self._download_prefix(self._ws(app_id), d)
            yield d
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def commit_workspace(self, app_id: str, src: Path) -> None:
        prefix = self._ws(app_id)
        before = set(self.objects.list(prefix))
        after = set(self._upload_dir(src, prefix))
        self.objects.delete(sorted(before - after))

    def write_draft(self, app_id: str, files: dict[str, str]) -> None:
        """Replace the draft with these files (used by tests and imports)."""
        with self.checkout(app_id) as d:
            shutil.rmtree(d)
            d.mkdir()
            for name, text in files.items():
                (d / name).parent.mkdir(parents=True, exist_ok=True)
                (d / name).write_text(text)
            self.commit_workspace(app_id, d)

    # versions: files
    def _read_version_file(self, app_id: str, n: int, rel: str) -> bytes | None:
        return self.objects.get(self._ver(app_id, n) + rel)

    def read_version_file(self, app_id: str, n: int, path: str) -> tuple[str, bytes] | None:
        """(resolved path, bytes) for a file in a version, with index.html for directories; None if missing."""
        rel = posixpath.normpath(path.strip("/")) if path.strip("/") else "index.html"
        if rel.startswith("..") or rel.startswith("/"):
            return None
        for candidate in (rel, posixpath.join(rel, "index.html")):
            data = self._version_file(app_id, n, candidate)
            if data is not None:
                return candidate, data
        return None

    def version_files(self, app_id: str, n: int) -> list[str]:
        prefix = self._ver(app_id, n)
        return [k[len(prefix):] for k in self.objects.list(prefix)]

    @contextmanager
    def materialize_version(self, app_id: str, n: int) -> Iterator[Path]:
        d = self.scratch / f"{app_id}-v{n}-{uuid.uuid4().hex[:8]}"
        try:
            self._download_prefix(self._ver(app_id, n), d)
            yield d
        finally:
            shutil.rmtree(d, ignore_errors=True)

    # builder run lock: one run per app across every server, as a lease in the database
    LEASE_SECONDS = 120.0

    def acquire_run(self, app_id: str, holder: str, ttl: float | None = None) -> bool:
        """Take the app's run lease if it is free or expired. Atomic in both SQLite and Postgres."""
        now = time.time()
        rows = self._x(
            "INSERT INTO run_leases (app_id, holder, expires_at) VALUES (?,?,?) "
            "ON CONFLICT (app_id) DO UPDATE SET holder = excluded.holder, expires_at = excluded.expires_at "
            "WHERE run_leases.expires_at < ? RETURNING holder",
            (app_id, holder, now + (ttl or self.LEASE_SECONDS), now))
        return bool(rows) and rows[0]["holder"] == holder

    def renew_run(self, app_id: str, holder: str, ttl: float | None = None) -> bool:
        rows = self._x("UPDATE run_leases SET expires_at = ? WHERE app_id = ? AND holder = ? RETURNING app_id",
                       (time.time() + (ttl or self.LEASE_SECONDS), app_id, holder))
        return bool(rows)

    def release_run(self, app_id: str, holder: str) -> None:
        self._x("DELETE FROM run_leases WHERE app_id = ? AND holder = ?", (app_id, holder))

    def run_active(self, app_id: str) -> bool:
        return bool(self._x("SELECT 1 AS x FROM run_leases WHERE app_id = ? AND expires_at >= ?", (app_id, time.time())))

    # gate artifacts
    def put_check_artifact(self, app_id: str, n: int, name: str, data: bytes) -> None:
        self.objects.put(self._chk(app_id, n) + name, data, mimetypes.guess_type(name)[0])

    def get_check_artifact(self, app_id: str, n: int, name: str) -> bytes | None:
        return self.objects.get(self._chk(app_id, n) + name)

    # apps
    def create_app(self, owner: str, name: str, description: str = "", recipe: dict | None = None) -> dict:
        name = name.strip()
        if not name:
            raise Blocked("an app needs a name")
        app_id = f"{_slug(name)}-{uuid.uuid4().hex[:6]}"
        self._x("INSERT INTO apps (id, name, description, owner, created_at, recipe) VALUES (?,?,?,?,?,?)",
                (app_id, name, description.strip(), owner, time.time(), _dump(recipe)))
        self.audit(owner, app_id, "create", {"name": name})
        return self.get_app(app_id)

    def get_app(self, app_id: str) -> dict:
        rows = self._x("SELECT * FROM apps WHERE id = ?", (app_id,))
        if not rows:
            raise NotFound(app_id)
        app = dict(rows[0])
        app["recipe"] = _load(app["recipe"])
        app["shares"] = self.shares(app_id)
        return app

    def list_apps(self) -> list[dict]:
        return [self.get_app(r["id"]) for r in self._x("SELECT id FROM apps ORDER BY created_at DESC")]

    def draft_recipe(self, app_id: str) -> dict | None:
        """The draft's recipe as a JSON dict; None means a legacy app (the caller supplies the legacy recipe)."""
        return self.get_app(app_id)["recipe"]

    def set_draft_recipe(self, app_id: str, recipe: dict, actor: str) -> None:
        self.get_app(app_id)
        self._x("UPDATE apps SET recipe = ? WHERE id = ?", (_dump(recipe), app_id))
        self.audit(actor, app_id, "recipe_changed", {"template": recipe.get("template")})

    def can_view(self, app: dict, user: str, groups: list[str]) -> bool:
        return app["owner"] == user or bool(set(app["shares"]) & {user, *groups})

    # versions and slots
    def snapshot(self, app_id: str, note: str, src: Path, recipe: dict | None = None) -> int:
        """Upload the files in src as the next immutable version and record it."""
        self.get_app(app_id)
        n = (self._x("SELECT COALESCE(MAX(n), 0) AS m FROM versions WHERE app_id = ?", (app_id,))[0]["m"]) + 1
        self._x("INSERT INTO versions (app_id, n, created_at, note, recipe) VALUES (?,?,?,?,?)",
                (app_id, n, time.time(), note, _dump(recipe)))
        self._upload_dir(src, self._ver(app_id, n))
        return n

    def versions(self, app_id: str) -> list[dict]:
        out = []
        for r in self._x("SELECT * FROM versions WHERE app_id = ? ORDER BY n DESC", (app_id,)):
            v = dict(r)
            v["checks"] = json.loads(v["checks"]) if v["checks"] else None
            v["verdict"] = json.loads(v["verdict"]) if v["verdict"] else None
            v["was_published"] = bool(v["was_published"])
            v["recipe"] = _load(v["recipe"])
            out.append(v)
        return out

    def version(self, app_id: str, n: int) -> dict:
        for v in self.versions(app_id):
            if v["n"] == n:
                return v
        raise NotFound(f"{app_id} v{n}")

    def version_recipe(self, app_id: str, n: int) -> dict | None:
        return self.version(app_id, n)["recipe"]

    def record_checks(self, app_id: str, n: int, checks: dict) -> None:
        self._x("UPDATE versions SET checks = ? WHERE app_id = ? AND n = ?", (json.dumps(checks), app_id, n))

    def record_verdict(self, app_id: str, n: int, verdict: dict) -> None:
        self._x("UPDATE versions SET verdict = ? WHERE app_id = ? AND n = ?", (json.dumps(verdict), app_id, n))

    def set_slot(self, app_id: str, slot: int, n: int) -> None:
        if not 1 <= slot <= self.slots:
            raise Blocked(f"slot must be between 1 and {self.slots}")
        self.version(app_id, n)
        self._x("INSERT INTO slots (app_id, slot, version) VALUES (?,?,?) "
                "ON CONFLICT (app_id, slot) DO UPDATE SET version = excluded.version", (app_id, slot, n))

    def slots_of(self, app_id: str) -> dict[int, int]:
        return {r["slot"]: r["version"] for r in self._x("SELECT * FROM slots WHERE app_id = ?", (app_id,))}

    # publishing
    def publish(self, app_id: str, n: int, actor: str, force: bool = False) -> dict:
        app = self.get_app(app_id)
        v = self.version(app_id, n)
        if not (v["checks"] or {}).get("passed"):
            raise Blocked(f"v{n} failed the platform checks; fix them and stage again")
        verdict = v["verdict"]
        if verdict is None:
            raise Blocked(f"v{n} has not been reviewed yet")
        if not verdict.get("pass"):
            if app["shares"]:
                raise Blocked(f"v{n} did not pass review, and shared apps can only publish reviewed versions")
            if not force:
                raise Blocked(f"v{n} did not pass review; publish anyway is only allowed for private apps")
        self._x("UPDATE apps SET published_version = ? WHERE id = ?", (n, app_id))
        self._x("UPDATE versions SET was_published = 1 WHERE app_id = ? AND n = ?", (app_id, n))
        self.audit(actor, app_id, "publish_override" if not verdict.get("pass") else "publish", {"version": n})
        return self.get_app(app_id)

    def rollback(self, app_id: str, n: int, actor: str) -> dict:
        v = self.version(app_id, n)
        if not v["was_published"]:
            raise Blocked(f"can only roll back to a version that was live before; v{n} never was")
        app = self.get_app(app_id)
        if app["shares"] and not (v["verdict"] or {}).get("pass"):
            raise Blocked(f"v{n} did not pass review and this app is shared")
        self._x("UPDATE apps SET published_version = ? WHERE id = ?", (n, app_id))
        self.audit(actor, app_id, "rollback", {"from": app["published_version"], "to": n})
        return self.get_app(app_id)

    # sharing
    def shares(self, app_id: str) -> list[str]:
        return [r["principal"] for r in self._x("SELECT principal FROM shares WHERE app_id = ? ORDER BY principal", (app_id,))]

    def share(self, app_id: str, principal: str, actor: str) -> dict:
        app = self.get_app(app_id)
        if app["published_version"] is None:
            raise Blocked("publish a version before sharing")
        live = self.version(app_id, app["published_version"])
        if not (live["verdict"] or {}).get("pass"):
            raise Blocked("the live version did not pass review; publish a reviewed version before sharing")
        self._x("INSERT INTO shares (app_id, principal) VALUES (?,?) ON CONFLICT DO NOTHING", (app_id, principal))
        self.audit(actor, app_id, "share", {"principal": principal})
        return self.get_app(app_id)

    def unshare(self, app_id: str, principal: str, actor: str) -> dict:
        self._x("DELETE FROM shares WHERE app_id = ? AND principal = ?", (app_id, principal))
        self.audit(actor, app_id, "unshare", {"principal": principal})
        return self.get_app(app_id)

    # suggestions: parts the builder proposes adding to the recipe, for the owner to accept or dismiss
    SUGGESTION_KINDS = ("server", "skill", "prompt")

    @staticmethod
    def _suggestion(row: dict) -> dict:
        return {**row, "tools": json.loads(row["tools"])}

    def add_suggestion(self, app_id: str, kind: str, part_id: str, tools: list[str], reason: str) -> dict:
        """Record a pending suggestion; an identical pending (kind, part_id) returns the existing row."""
        if kind not in self.SUGGESTION_KINDS:
            raise ValueError(f"suggestion kind must be one of {', '.join(self.SUGGESTION_KINDS)}")
        self.get_app(app_id)
        rows = self._x("SELECT * FROM app_suggestions WHERE app_id = ? AND kind = ? AND part_id = ? AND status = 'pending'",
                       (app_id, kind, part_id))
        if not rows:
            rows = self._x("INSERT INTO app_suggestions (app_id, kind, part_id, tools, reason, status, created_at) "
                           "VALUES (?,?,?,?,?,'pending',?) RETURNING *",
                           (app_id, kind, part_id, json.dumps(tools), reason, time.time()))
        return self._suggestion(rows[0])

    def suggestions(self, app_id: str, status: str = "pending") -> list[dict]:
        return [self._suggestion(r) for r in self._x(
            "SELECT * FROM app_suggestions WHERE app_id = ? AND status = ? ORDER BY id", (app_id, status))]

    def resolve_suggestion(self, app_id: str, sid: int, status: str) -> dict:
        if status not in ("accepted", "dismissed"):
            raise ValueError("status must be accepted or dismissed")
        rows = self._x("UPDATE app_suggestions SET status = ? WHERE id = ? AND app_id = ? RETURNING *",
                       (status, sid, app_id))
        if not rows:
            raise NotFound(f"{app_id} suggestion {sid}")
        return self._suggestion(rows[0])

    # audit
    def audit(self, actor: str, app_id: str | None, action: str, detail: dict) -> None:
        self._x("INSERT INTO audit (ts, actor, app_id, action, detail) VALUES (?,?,?,?,?)",
                (time.time(), actor, app_id, action, json.dumps(detail)))

    def audit_log(self, app_id: str) -> list[dict]:
        # Data reads (one or more per page view) are kept in the table, but would push changes out of this list.
        rows = self._x("SELECT * FROM audit WHERE app_id = ? AND action != 'app_data' ORDER BY id DESC LIMIT 100",
                       (app_id,))
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]
