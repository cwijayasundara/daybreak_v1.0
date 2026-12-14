"""Move local state to shared services: the platform registry (platform.db) and builder conversations
(threads.db) into Postgres, and app files (data_dir/apps/...) into object storage.

    uv run daybreak-migrate        # uses DAYBREAK_DATABASE_URL and DAYBREAK_S3_BUCKET from the environment / .env

Registry rows (apps and versions with their recipes, and builder suggestions) are inserted with ON CONFLICT DO
NOTHING, and audit and suggestion ids are kept (their id sequences are moved past them). Conversations: every checkpoint of every thread, oldest first, with its pending writes. Threads that
already exist in Postgres are skipped. Safe to re-run.
"""
import asyncio
import sqlite3
from collections import defaultdict

from daybreak.config import load_settings


REGISTRY_TABLES = {
    "apps": ("id", "name", "description", "owner", "created_at", "published_version", "recipe"),
    "versions": ("app_id", "n", "created_at", "note", "checks", "verdict", "was_published", "recipe"),
    "slots": ("app_id", "slot", "version"),
    "shares": ("app_id", "principal"),
    "audit": ("id", "ts", "actor", "app_id", "action", "detail"),
    "app_suggestions": ("id", "app_id", "kind", "part_id", "tools", "reason", "status", "created_at"),
}
SERIAL_TABLES = ("audit", "app_suggestions")  # ids are kept, so their sequences are moved past them


def migrate_registry(settings) -> None:
    from daybreak.db import PostgresDatabase

    src_path = settings.data_dir / "platform.db"
    if not src_path.exists():
        print(f"registry: nothing to migrate ({src_path} does not exist)")
        return
    dst = PostgresDatabase(settings.database_url, settings.registry_schema)
    try:
        with sqlite3.connect(src_path) as src:
            for table, wanted in REGISTRY_TABLES.items():
                # An older platform.db may predate a table or column (recipes, suggestions): copy what it has.
                have = {r[1] for r in src.execute(f"PRAGMA table_info({table})")}
                cols = tuple(c for c in wanted if c in have)
                if not cols:
                    print(f"registry: {table}: not in sqlite, skipped")
                    continue
                rows = src.execute(f"SELECT {', '.join(cols)} FROM {table}").fetchall()
                before = dst.execute(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]
                sql = (f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
                       f"ON CONFLICT DO NOTHING")
                for row in rows:
                    dst.execute(sql, tuple(row))
                after = dst.execute(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]
                print(f"registry: {table}: {len(rows)} in sqlite, {after - before} new in postgres")
        for table in SERIAL_TABLES:
            dst.execute(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                        f"GREATEST((SELECT MAX(id) FROM {table}), 1))")
    finally:
        dst.close()


def migrate_files(settings) -> None:
    """Upload data_dir/apps/<id>/{workspace,versions/<n>,checks/<n>}/... to the same keys in object storage.
    Existing objects are left alone, so re-running only fills gaps. Local files are kept as a backup."""
    from daybreak.objects import open_object_store

    src = settings.data_dir / "apps"
    if not src.exists():
        print(f"files: nothing to migrate ({src} does not exist)")
        return
    objects = open_object_store(settings)
    uploaded = skipped = 0
    for app_dir in sorted(p for p in src.iterdir() if p.is_dir()):
        existing = set(objects.list(f"apps/{app_dir.name}/"))
        for path in sorted(app_dir.rglob("*")):
            if not path.is_file():
                continue
            key = path.relative_to(settings.data_dir).as_posix()
            if key in existing:
                skipped += 1
                continue
            objects.put(key, path.read_bytes())
            uploaded += 1
    print(f"files: {uploaded} uploaded, {skipped} already there ({objects.kind})")


async def migrate() -> None:
    settings = load_settings()
    if not settings.database_url and not settings.s3_bucket:
        raise SystemExit("neither DAYBREAK_DATABASE_URL nor DAYBREAK_S3_BUCKET is set: nothing to migrate to")
    if settings.s3_bucket:
        migrate_files(settings)
    if not settings.database_url:
        return
    migrate_registry(settings)
    src_path = settings.data_dir / "threads.db"
    if not src_path.exists():
        print(f"threads: nothing to migrate ({src_path} does not exist)")
        return

    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from daybreak.persistence import open_persistence

    with sqlite3.connect(src_path) as db:
        threads = [r[0] for r in db.execute("SELECT DISTINCT thread_id FROM checkpoints")]

    async with AsyncSqliteSaver.from_conn_string(str(src_path)) as src, open_persistence(settings) as (dst, _):
        for thread_id in threads:
            cfg = {"configurable": {"thread_id": thread_id}}
            if await dst.aget_tuple(cfg) is not None:
                print(f"skip {thread_id}: already in postgres")
                continue
            tuples = [t async for t in src.alist(cfg)]
            for t in reversed(tuples):  # oldest first, so parent links resolve
                ns = t.config["configurable"].get("checkpoint_ns", "")
                parent = t.parent_config or {"configurable": {"thread_id": thread_id, "checkpoint_ns": ns}}
                saved = await dst.aput(parent, t.checkpoint, t.metadata, t.checkpoint.get("channel_versions", {}))
                writes = defaultdict(list)
                for task_id, channel, value in t.pending_writes or []:
                    writes[task_id].append((channel, value))
                for task_id, items in writes.items():
                    await dst.aput_writes(saved, items, task_id)
            print(f"copied {thread_id}: {len(tuples)} checkpoints")


def main() -> None:
    asyncio.run(migrate())
