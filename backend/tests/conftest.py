import dataclasses
import os
import uuid

import psycopg
import pytest

from daybreak.appstore import AppStore
from daybreak.db import PostgresDatabase, SqliteDatabase
from daybreak.objects import open_object_store
from daybreak.catalogue import load_catalogue
from daybreak.config import load_settings
from daybreak.enterprise_data import EnterpriseData

GOOD_APP = {
    "spec.md": "# Sales by region\n## Acceptance checks\n- shows a bar per region\n",
    "index.html": '<!doctype html><html><head><link rel="stylesheet" href="styles.css"></head>'
                  '<body><div id="chart"></div><script src="/sdk/daybreak.js"></script><script src="app.js"></script></body></html>',
    "app.js": (
        "async function main(){\n"
        "  const out = document.getElementById('chart');\n"
        "  out.textContent = 'Loading sales by region...';\n"
        "  try {\n"
        "    const r = await daybreak.query('sales_orders', {groupBy:['region'], metrics:[{op:'count'}]});\n"
        "    out.textContent = 'Orders by region: ' + r.rows.map(x => x[0] + ' ' + x[1]).join(', ');\n"
        "  } catch (e) { out.textContent = 'Could not load sales data: ' + e.message; }\n"
        "}\nmain();\n"
    ),
    "styles.css": "body{font-family:system-ui}",
}


class FakeJudge:
    def __init__(self, passed=True):
        self.passed = passed
        self.calls = 0

    async def evaluate(self, version_dir, checks, shots_dir=None, recipe=None):
        self.calls += 1
        return {"pass": self.passed, "score": 0.9 if self.passed else 0.3, "summary": "fake", "issues": []}


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("DAYBREAK_DATA_DIR", str(tmp_path / "data"))
    # Unit tests use SQLite and a local object folder; Postgres/S3 tests opt in explicitly.
    for var in ("DAYBREAK_DATABASE_URL", "DAYBREAK_S3_BUCKET", "DAYBREAK_S3_PREFIX", "DAYBREAK_REGISTRY_SCHEMA"):
        monkeypatch.delenv(var, raising=False)
    return load_settings()


PG_URL = os.environ.get("DAYBREAK_TEST_DATABASE_URL")


def pg_available() -> bool:
    if not PG_URL:
        return False
    try:
        psycopg.connect(PG_URL, connect_timeout=2).close()
        return True
    except Exception:
        return False


PG_UP = pg_available()
S3_BUCKET = os.environ.get("DAYBREAK_TEST_S3_BUCKET")


def s3_available() -> bool:
    if not (S3_BUCKET and os.environ.get("DAYBREAK_S3_ENDPOINT_URL")):
        return False
    try:
        import boto3
        boto3.client("s3", endpoint_url=os.environ["DAYBREAK_S3_ENDPOINT_URL"], region_name="us-east-1",
                     aws_access_key_id=os.environ.get("DAYBREAK_S3_ACCESS_KEY_ID"),
                     aws_secret_access_key=os.environ.get("DAYBREAK_S3_SECRET_ACCESS_KEY")).list_buckets()
        return True
    except Exception:
        return False


S3_UP = s3_available()


def s3_settings(settings, prefix):
    return dataclasses.replace(
        settings, s3_bucket=S3_BUCKET, s3_endpoint_url=os.environ["DAYBREAK_S3_ENDPOINT_URL"], s3_prefix=prefix,
        s3_access_key=os.environ.get("DAYBREAK_S3_ACCESS_KEY_ID"), s3_secret_key=os.environ.get("DAYBREAK_S3_SECRET_ACCESS_KEY"))


def drop_s3_prefix(s) -> None:
    objects = open_object_store(dataclasses.replace(s))
    objects.delete(objects.list(""))


@pytest.fixture(params=["local", "shared"])
def registry_settings(request, settings):
    """Two deployments: "local" (SQLite + local object folder) and "shared" (Postgres + S3), as used for real.
    The shared one gets a throwaway Postgres schema and S3 key prefix per test."""
    if request.param == "local":
        yield settings
        return
    if not (PG_UP and S3_UP):
        pytest.skip("Postgres (DAYBREAK_TEST_DATABASE_URL) or S3 (DAYBREAK_TEST_S3_BUCKET) not reachable")
    tag = f"t_{uuid.uuid4().hex[:12]}"
    s = s3_settings(dataclasses.replace(settings, database_url=PG_URL, registry_schema=tag), f"tests/{tag}")
    yield s
    with psycopg.connect(PG_URL, autocommit=True) as c:
        c.execute(f"DROP SCHEMA IF EXISTS {tag} CASCADE")
    drop_s3_prefix(s)


@pytest.fixture
def store(registry_settings):
    s = registry_settings
    db = PostgresDatabase(s.database_url, s.registry_schema) if s.database_url else SqliteDatabase(s.data_dir / "platform.db")
    yield AppStore(s.data_dir, s.slots, db, open_object_store(s))
    db.close()


@pytest.fixture
def cat(settings):
    return load_catalogue(settings.catalogue_dir, settings.skills_dir)


@pytest.fixture
def data(settings):
    return EnterpriseData(settings.data_dir / "enterprise.db")


def write_app(store, app_id, files=GOOD_APP):
    """Write files into the app's draft (adding to or overwriting what is there), as a builder run would."""
    with store.checkout(app_id) as ws:
        for name, text in files.items():
            (ws / name).write_text(text)
        store.commit_workspace(app_id, ws)
