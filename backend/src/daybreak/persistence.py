"""LangGraph persistence: the checkpointer (builder conversations) and the store (long-term memory).

Postgres when DAYBREAK_DATABASE_URL is set, via one shared connection pool; otherwise SQLite files in the data
directory, for zero-setup development and tests.
"""
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore

from daybreak.config import Settings

log = logging.getLogger("daybreak.persistence")


@asynccontextmanager
async def open_persistence(settings: Settings) -> AsyncIterator[tuple[BaseCheckpointSaver, BaseStore]]:
    if settings.database_url:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from langgraph.store.postgres.aio import AsyncPostgresStore
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool

        # autocommit + dict rows + no prepared statements: what both LangGraph Postgres classes expect.
        async with AsyncConnectionPool(
            settings.database_url, min_size=1, max_size=10, open=False,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        ) as pool:
            saver, store = AsyncPostgresSaver(pool), AsyncPostgresStore(pool)
            await saver.setup()
            await store.setup()
            log.info("persistence: postgres")
            yield saver, store
        return

    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from langgraph.store.sqlite.aio import AsyncSqliteStore

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    async with (AsyncSqliteSaver.from_conn_string(str(settings.data_dir / "threads.db")) as saver,
                AsyncSqliteStore.from_conn_string(str(settings.data_dir / "store.db")) as store):
        await store.setup()
        log.warning("persistence: sqlite (set DAYBREAK_DATABASE_URL to use Postgres)")
        yield saver, store


def memory_namespace(owner: str) -> tuple[str, ...]:
    """Each person's builder memory, shared across all of their apps and nobody else's."""
    # "vibe" was the platform's working name; kept so existing builder memories stay where they are.
    return ("vibe", "owners", owner, "memories")
