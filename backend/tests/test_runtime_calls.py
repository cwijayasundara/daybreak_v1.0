import time

import pytest

from daybreak.enterprise_data import EnterpriseData
from daybreak.recipe import Recipe, legacy_recipe
from daybreak.runtime_calls import RuntimeCaller, data_gate
from daybreak.servers import AccessDenied, Unavailable
from daybreak import servers


def recipe(**servers_):
    return Recipe("t", {k: tuple(v) for k, v in servers_.items()}, ("daybreak-app",), "plain", {})


@pytest.fixture
def caller(cat, settings, data):
    return RuntimeCaller(cat, settings, data)


async def test_allowed_call_runs_as_viewer(caller, cat):
    bob = EnterpriseData.user("bob")
    status, body = await caller.call(bob, legacy_recipe(cat), "enterprise-data", "query_dataset", {"dataset": "sales_orders", "limit": 500})
    assert status == 200
    ri = body["columns"].index("region")
    assert body["rows"] and {r[ri] for r in body["rows"]} == {"EMEA"}


async def test_tool_outside_recipe_is_403(caller, cat):
    status, body = await caller.call(EnterpriseData.user("bob"), recipe(**{"enterprise-data": ["whoami"]}),
                                     "enterprise-data", "query_dataset", {})
    assert status == 403 and "not in this app's recipe" in body["detail"]


async def test_unavailable_server_returns_503(cat, settings, data):
    r = recipe(**{"slack-read": ["list_my_channels"]})
    c = RuntimeCaller(cat, settings, data)  # settings has no slack token
    status, body = await c.call(EnterpriseData.user("alice"), r, "slack-read", "list_my_channels", {})
    assert status == 503 and "not connected" in body["detail"]


async def test_bad_args_400(caller):
    r = recipe(**{"people-directory": ["list_people"]})
    status, _ = await caller.call(EnterpriseData.user("bob"), r, "people-directory", "list_people", {"nope": 1})
    assert status == 400


async def test_not_found_404_and_bad_query_400(caller):
    r = recipe(**{"people-directory": ["get_person"], "enterprise-data": ["describe_dataset"]})
    bob = EnterpriseData.user("bob")
    assert (await caller.call(bob, r, "people-directory", "get_person", {"id": "zed"}))[0] == 404
    assert (await caller.call(bob, r, "enterprise-data", "describe_dataset", {"dataset": "nope"}))[0] == 400


def _patch_tool(monkeypatch, fn):
    monkeypatch.setitem(servers.REGISTRY, "people", type("M", (), {"tools": staticmethod(lambda ctx: {"list_people": fn})}))


@pytest.mark.parametrize("exc,code", [(AccessDenied("no"), 403), (Unavailable("down"), 503), (ValueError("x"), 400)])
async def test_error_mapping(caller, monkeypatch, exc, code):
    def boom(): raise exc
    _patch_tool(monkeypatch, boom)
    r = recipe(**{"people-directory": ["list_people"]})
    assert (await caller.call(EnterpriseData.user("bob"), r, "people-directory", "list_people", {}))[0] == code


async def test_unexpected_error_is_500_not_200(caller, monkeypatch):
    def boom(): raise RuntimeError("secret internals")
    _patch_tool(monkeypatch, boom)
    r = recipe(**{"people-directory": ["list_people"]})
    status, body = await caller.call(EnterpriseData.user("bob"), r, "people-directory", "list_people", {})
    assert status == 500 and body == {"detail": "tool failed"}


async def test_timeout_504(cat, settings, data, monkeypatch):
    _patch_tool(monkeypatch, lambda: time.sleep(0.5))
    c = RuntimeCaller(cat, settings, data, timeout=0.05)
    r = recipe(**{"people-directory": ["list_people"]})
    assert (await c.call(EnterpriseData.user("bob"), r, "people-directory", "list_people", {}))[0] == 504


async def test_tool_no_longer_runtime_is_403(cat, settings, data):
    r = recipe(**{"enterprise-data": ["nope_tool"]})
    status, _ = await RuntimeCaller(cat, settings, data).call(EnterpriseData.user("bob"), r, "enterprise-data", "nope_tool", {})
    assert status == 403


def test_data_gate(cat):
    assert data_gate(cat, None, "/api/data/query") is None
    assert data_gate(cat, legacy_recipe(cat), "/api/data/describe/sales_orders") is None
    r = recipe(**{"enterprise-data": ["list_datasets"]})
    assert data_gate(cat, r, "/api/data/datasets") is None
    assert "not in this app's recipe" in data_gate(cat, r, "/api/data/query")
    assert "not in this app's recipe" in data_gate(cat, r, "/api/data/describe/x")
    assert "not in this app's recipe" in data_gate(cat, recipe(), "/api/data/datasets")
