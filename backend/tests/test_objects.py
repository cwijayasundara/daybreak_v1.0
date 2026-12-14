import uuid

import pytest

from conftest import S3_UP, drop_s3_prefix, s3_settings
from daybreak.objects import LocalObjectStore, open_object_store


@pytest.fixture(params=["local", "s3"])
def objects(request, settings, tmp_path):
    if request.param == "local":
        yield LocalObjectStore(tmp_path / "objects")
        return
    if not S3_UP:
        pytest.skip("S3 not reachable")
    s = s3_settings(settings, f"tests/obj-{uuid.uuid4().hex[:10]}")
    yield open_object_store(s)
    drop_s3_prefix(s)


def test_put_get_list_delete(objects):
    objects.put("apps/a/versions/1/index.html", b"<html>", "text/html")
    objects.put("apps/a/versions/1/js/app.js", b"x()")
    objects.put("apps/b/versions/1/index.html", b"other")
    assert objects.get("apps/a/versions/1/index.html") == b"<html>"
    assert objects.get("apps/a/versions/1/missing.js") is None
    assert objects.list("apps/a/") == ["apps/a/versions/1/index.html", "apps/a/versions/1/js/app.js"]
    assert objects.list("apps/a") == objects.list("apps/a/")        # prefix means a folder, not a string prefix
    objects.put("apps/ab/versions/1/index.html", b"not a/")
    assert "apps/ab/versions/1/index.html" not in objects.list("apps/a")
    objects.delete(["apps/a/versions/1/js/app.js", "apps/a/never-existed"])
    assert objects.list("apps/a/") == ["apps/a/versions/1/index.html"]


def test_keys_cannot_escape(objects):
    for bad in ("../x", "apps/../../x", "/../x", ""):
        with pytest.raises(ValueError):
            objects.put(bad, b"x")


def test_s3_prefixes_isolate_tenants(settings):
    if not S3_UP:
        pytest.skip("S3 not reachable")
    a = s3_settings(settings, f"tests/a-{uuid.uuid4().hex[:8]}")
    b = s3_settings(settings, f"tests/b-{uuid.uuid4().hex[:8]}")
    oa, ob = open_object_store(a), open_object_store(b)
    try:
        oa.put("apps/x/f.txt", b"a")
        assert ob.get("apps/x/f.txt") is None and ob.list("") == []
    finally:
        drop_s3_prefix(a)
        drop_s3_prefix(b)
