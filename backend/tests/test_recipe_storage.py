import sqlite3

import pytest

from daybreak.appstore import NotFound
from daybreak.db import SqliteDatabase

R1 = {"template": "dashboard", "servers": ["enterprise-data", "data-access"], "skills": ["daybreak-app"], "prompt": "plain"}
R2 = {"template": "blank", "servers": [], "skills": ["daybreak-app"], "prompt": "plain"}


def test_draft_recipe_round_trip_and_audit(store):
    app = store.create_app("ann", "Sales", recipe=R1)
    assert store.draft_recipe(app["id"]) == R1
    store.set_draft_recipe(app["id"], R2, "ann")
    assert store.draft_recipe(app["id"]) == R2
    entry = [e for e in store.audit_log(app["id"]) if e["action"] == "recipe_changed"][0]
    assert entry["actor"] == "ann"
    assert entry["detail"] == {"template": "blank"}


def test_snapshot_freezes_recipe(store, tmp_path):
    app = store.create_app("ann", "Sales", recipe=R1)
    src = tmp_path / "src"
    src.mkdir()
    (src / "index.html").write_text("hi")
    n = store.snapshot(app["id"], "first", src, recipe=R1)
    store.set_draft_recipe(app["id"], R2, "ann")
    assert store.version_recipe(app["id"], n) == R1
    assert store.draft_recipe(app["id"]) == R2


def test_legacy_apps_get_the_legacy_recipe(store, tmp_path):
    app = store.create_app("ann", "Old")
    assert store.draft_recipe(app["id"]) is None
    src = tmp_path / "src"
    src.mkdir()
    (src / "index.html").write_text("hi")
    n = store.snapshot(app["id"], "first", src)
    assert store.version_recipe(app["id"], n) is None
    with pytest.raises(NotFound):
        store.version_recipe(app["id"], n + 1)
    with pytest.raises(NotFound):
        store.draft_recipe("missing")


def test_suggestions_dedupe_and_resolve(store):
    app = store.create_app("ann", "Sales")
    a = store.add_suggestion(app["id"], "server", "slack-read", ["search"], "needs chat")
    b = store.add_suggestion(app["id"], "server", "slack-read", ["search"], "again")
    assert a["id"] == b["id"] and a["status"] == "pending" and a["tools"] == ["search"]
    assert len(store.suggestions(app["id"])) == 1
    done = store.resolve_suggestion(app["id"], a["id"], "dismissed")
    assert done["status"] == "dismissed"
    assert store.suggestions(app["id"]) == []
    assert len(store.suggestions(app["id"], status="dismissed")) == 1
    # once resolved, the same part can be suggested again
    c = store.add_suggestion(app["id"], "server", "slack-read", [], "later")
    assert c["id"] != a["id"]
    with pytest.raises(NotFound):
        store.resolve_suggestion(app["id"], 99999, "accepted")
    other = store.create_app("ann", "Other")
    with pytest.raises(NotFound):
        store.resolve_suggestion(other["id"], c["id"], "accepted")
    with pytest.raises(ValueError):
        store.add_suggestion(app["id"], "bogus", "x", [], "r")
    with pytest.raises(ValueError):
        store.resolve_suggestion(app["id"], c["id"], "pending")


def test_migration_adds_columns_to_old_sqlite(tmp_path):
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.execute("CREATE TABLE apps (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', "
                "owner TEXT NOT NULL, created_at DOUBLE PRECISION NOT NULL, published_version INTEGER)")
    raw.execute("CREATE TABLE versions (app_id TEXT NOT NULL, n INTEGER NOT NULL, created_at DOUBLE PRECISION NOT NULL, "
                "note TEXT NOT NULL DEFAULT '', checks TEXT, verdict TEXT, was_published INTEGER NOT NULL DEFAULT 0, "
                "PRIMARY KEY (app_id, n))")
    raw.execute("INSERT INTO apps (id, name, owner, created_at) VALUES ('a', 'A', 'ann', 1)")
    raw.commit()
    raw.close()
    for _ in range(2):  # opening twice proves the migration is idempotent
        db = SqliteDatabase(path)
        for table in ("apps", "versions"):
            assert "recipe" in [r["name"] for r in db.execute(f"PRAGMA table_info({table})")]
        assert db.execute("SELECT recipe FROM apps WHERE id = 'a'") == [{"recipe": None}]
        db.close()
