import dataclasses

import pytest

from conftest import GOOD_APP, FakeJudge, write_app
from daybreak.browser_check import BrowserChecker
from daybreak.recipe import Recipe, legacy_recipe
from daybreak.runtime_calls import RuntimeCaller
from daybreak.staging import stage

PAGE = '<!doctype html><html><body>{body}<script src="/sdk/daybreak.js"></script><script src="app.js"></script></body></html>'


@pytest.fixture
def checker(data):
    return BrowserChecker(data, required=True)


def make(tmp_path, app_js, body='<h1>Sales</h1><div id="out"></div>'):
    d = tmp_path / "v"
    d.mkdir()
    (d / "index.html").write_text(PAGE.format(body=body))
    (d / "app.js").write_text(app_js)
    return d


def messages(result):
    return [i["message"] for i in result["issues"] if i["severity"] == "error"]


async def test_good_app_passes_both_runs_and_leaves_screenshots(tmp_path, checker):
    d = tmp_path / "v"
    d.mkdir()
    for name, text in GOOD_APP.items():
        (d / name).write_text(text)
    r = await checker.run(d, "bob", tmp_path / "shots")
    assert r["ran"] and messages(r) == []
    assert "Orders by region: EMEA" in r["owner"]["visible_text"]       # runs as the owner, row-filtered
    assert "AMER" not in r["owner"]["visible_text"]
    assert "Could not load sales data" in r["denied"]["visible_text"]
    assert [c["status"] for c in r["denied"]["data_calls"]] == [403]
    assert (tmp_path / "shots" / "owner.png").stat().st_size > 1000
    assert (tmp_path / "shots" / "denied.png").exists()
    # bob has one region, so the restricted viewer sees none: empty results, not a crash
    assert r["restricted_viewer"]["regions"] == []
    assert r["restricted"]["visible_text"].strip().startswith("Orders by region:")
    assert "EMEA" not in r["restricted"]["visible_text"]
    assert (tmp_path / "shots" / "restricted.png").exists()


async def test_restricted_viewer_sees_only_their_region(tmp_path, checker):
    d = tmp_path / "v"
    d.mkdir()
    for name, text in GOOD_APP.items():
        (d / name).write_text(text)
    r = await checker.run(d, "alice", tmp_path / "shots")
    assert messages(r) == [] and r["restricted_viewer"]["regions"] == ["AMER"]
    assert "AMER" in r["restricted"]["visible_text"] and "EMEA" not in r["restricted"]["visible_text"]
    assert not [i for i in r["issues"] if i["severity"] == "warning"]


async def test_hard_coded_numbers_are_flagged(tmp_path, checker):
    js = ("daybreak.query('sales_orders', {groupBy: ['region'], metrics: [{op: 'count'}]}).then(() => {"
          " document.getElementById('out').textContent = 'AMER 402, EMEA 409, APAC 389'; })"
          ".catch(e => { document.getElementById('out').textContent = 'Error: ' + e.message; });")
    r = await checker.run(make(tmp_path, js), "alice", tmp_path / "shots")
    warnings = [i["message"] for i in r["issues"] if i["severity"] == "warning"]
    assert any("looks the same for a viewer with less access" in w for w in warnings)
    assert any("still sees the region names" in w and "EMEA" in w for w in warnings)


async def test_uncaught_error_fails(tmp_path, checker):
    r = await checker.run(make(tmp_path, "throw new Error('boom');"), "alice", tmp_path / "shots")
    assert any("uncaught error as the owner" in m and "boom" in m for m in messages(r))


async def test_unhandled_403_fails_the_denied_run(tmp_path, checker):
    js = "daybreak.query('sales_orders', {limit: 1}).then(r => { document.getElementById('out').textContent = 'rows ' + r.row_count; });"
    r = await checker.run(make(tmp_path, js), "alice", tmp_path / "shots")
    errors = messages(r)
    assert any("with data access denied" in m for m in errors)
    assert not any("as the owner" in m for m in errors)


async def test_calls_to_outside_sites_fail(tmp_path, checker):
    js = "fetch('https://example.com/collect').catch(() => {}); document.getElementById('out').textContent = 'hello there, viewer';"
    r = await checker.run(make(tmp_path, js), "alice", tmp_path / "shots")
    assert any("outside sites" in m or "security policy" in m for m in messages(r))


async def test_rejected_query_fails(tmp_path, checker):
    js = ("daybreak.query('sales_orders', {groupBy: ['no_such_column']})"
          ".catch(e => { document.getElementById('out').textContent = 'Error: ' + e.message; });")
    r = await checker.run(make(tmp_path, js), "alice", tmp_path / "shots")
    assert any("rejected" in m and "no_such_column" in m for m in messages(r))


async def test_blank_page_fails(tmp_path, checker):
    r = await checker.run(make(tmp_path, "daybreak.me();", body=""), "alice", tmp_path / "shots")
    assert any("blank as the owner" in m for m in messages(r))


async def test_gate_runs_browser_before_judge(store, data):
    app = store.create_app("alice", "Gate")
    write_app(store, app["id"])
    judge = FakeJudge()
    res = await stage(store, judge, app["id"], 1, "v1", BrowserChecker(data))
    assert res["checks"]["passed"] and judge.calls == 1
    assert "Orders by region" in res["checks"]["browser"]["owner"]["visible_text"]
    assert "screenshot" not in str(res["checks"]["browser"])                 # builder gets a trimmed summary
    assert store.version(app["id"], 1)["checks"]["browser"]["ran"]           # full record is stored
    assert store.get_check_artifact(app["id"], 1, "owner.png")[:4] == b"\x89PNG"
    assert store.read_version_file(app["id"], 1, "owner.png") is None      # never served as an app file

    write_app(store, app["id"], {"app.js": "throw new Error('broken');"})
    res = await stage(store, judge, app["id"], 1, "v2", BrowserChecker(data))
    assert not res["checks"]["passed"] and judge.calls == 1                 # browser failure skips the judge


async def test_missing_browser_fails_closed_when_required(store, data, monkeypatch):
    import builtins
    real_import = builtins.__import__

    def no_playwright(name, *a, **k):
        if name.startswith("playwright"):
            raise ImportError("nope")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_playwright)
    tmp = store.root / "x"
    tmp.mkdir()
    required = await BrowserChecker(data, required=True).run(tmp, "alice", tmp)
    optional = await BrowserChecker(data, required=False).run(tmp, "alice", tmp)
    assert required["issues"][0]["severity"] == "error" and optional["issues"][0]["severity"] == "warning"


def recipe_of(**servers):
    return Recipe("t", {k: tuple(v) for k, v in servers.items()}, ("daybreak-app",), "plain", {})


@pytest.fixture
def checker_with_recipe(settings, data, cat, monkeypatch):
    import httpx

    def no_network(*a, **k):
        raise AssertionError("real Slack was called")

    monkeypatch.setattr(httpx, "get", no_network)
    s = dataclasses.replace(settings, slack_bot_token="xoxb-test")
    return BrowserChecker(data, required=True, caller=RuntimeCaller(cat, s, data), catalogue=cat)


SLACK_JS = ("async function main() { const out = document.getElementById('out');"
            " try { const r = await daybreak.call('slack-read', 'list_my_channels', {});"
            " out.textContent = 'Channels: ' + r.map(c => '#' + c.name).join(', ');"
            " } catch (e) { out.textContent = 'Could not load channels: ' + e.message; } } main();")


async def test_slack_app_uses_fixtures_in_all_passes(tmp_path, checker_with_recipe):
    r = await checker_with_recipe.run(make(tmp_path, SLACK_JS), "alice", tmp_path / "shots",
                                      recipe=recipe_of(**{"slack-read": ["list_my_channels"]}))
    assert messages(r) == []
    assert "#support-escalations" in r["owner"]["visible_text"]
    assert "#support-escalations" not in r["restricted"]["visible_text"] and "#sales-wins" in r["restricted"]["visible_text"]
    assert "Could not load channels" in r["denied"]["visible_text"]
    assert r["owner"]["data_calls"][0]["path"] == "/api/call/slack-read/list_my_channels"


async def test_call_outside_recipe_flagged(tmp_path, checker_with_recipe):
    r = await checker_with_recipe.run(make(tmp_path, SLACK_JS), "alice", tmp_path / "shots",
                                      recipe=recipe_of(**{"people-directory": ["list_people"]}))
    assert any("outside its recipe" in m for m in messages(r))


async def test_query_blocked_when_recipe_has_no_enterprise_data(tmp_path, checker_with_recipe):
    js = ("daybreak.query('sales_orders', {limit: 1}).then(() => { document.getElementById('out').textContent = 'rows'; })"
          ".catch(e => { document.getElementById('out').textContent = 'Error: ' + e.message; });")
    r = await checker_with_recipe.run(make(tmp_path, js), "alice", tmp_path / "shots",
                                      recipe=recipe_of(**{"slack-read": ["list_my_channels"]}))
    assert any("outside its recipe" in m for m in messages(r))


async def test_legacy_recipe_none_still_allows_queries(tmp_path, checker_with_recipe, cat):
    d = tmp_path / "v"
    d.mkdir()
    for name, text in GOOD_APP.items():
        (d / name).write_text(text)
    r = await checker_with_recipe.run(d, "alice", tmp_path / "shots", recipe=legacy_recipe(cat))
    assert messages(r) == []
