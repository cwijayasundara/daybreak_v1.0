"""Apps are written by other people (and by a model), so a running app must not be able to act as its viewer on the
platform. These tests run a real server and a hostile app in a real browser."""
import asyncio
import html
import re
import socket
import time

import pytest
import uvicorn
from fastapi.testclient import TestClient

from conftest import GOOD_APP, FakeJudge, write_app
from daybreak.server import Platform, create_app

Q = {"dataset": "sales_orders", "groupBy": ["region"], "metrics": [{"op": "count"}]}


@pytest.fixture
def platform(registry_settings):
    p = Platform(registry_settings, judge=FakeJudge(), checkpointer=None, data_tools=[])
    yield p
    p.store.db.close()


@pytest.fixture
def client_for(registry_settings, platform):
    def make(user=None):
        c = TestClient(create_app(registry_settings, platform))
        c.__enter__()
        if user:
            assert c.post("/api/login", json={"user": user}).status_code == 200
        return c
    return make


def live_app(platform, files=GOOD_APP, share="sales"):
    store = platform.store
    app = store.create_app("alice", "Live <app>")
    write_app(store, app["id"], files)
    with store.checkout(app["id"]) as d:
        n = store.snapshot(app["id"], "v", d)
    store.record_checks(app["id"], n, {"passed": True, "issues": []})
    store.record_verdict(app["id"], n, {"pass": True, "score": 1.0, "summary": "ok", "issues": []})
    store.set_slot(app["id"], 1, n)
    store.publish(app["id"], n, "alice")
    if share:
        store.share(app["id"], share, "alice")
    return app["id"]


def frame_src(client, path):
    r = client.get(path)
    assert r.status_code == 200
    return html.unescape(re.search(r'<iframe[^>]* src="([^"]+)"', r.text).group(1))


def api_base(client, app_id, where="live"):
    return frame_src(client, f"/apps/{app_id}/{where}/").split("/f/")[0] + "/api"


def test_the_platform_page_holds_no_app_code(client_for, platform):
    app_id = live_app(platform)
    page = client_for("bob").get(f"/apps/{app_id}/live/")
    assert "app.js" not in page.text and "<app>" not in page.text
    sandbox = re.search(r'sandbox="([^"]*)"', page.text).group(1).split()
    assert "allow-scripts" in sandbox and not {"allow-same-origin", "allow-top-navigation", "allow-popups"} & set(sandbox)


def test_app_files_are_always_sandboxed_and_never_under_the_viewer_cookie(client_for, platform):
    app_id, anon, bob = live_app(platform), client_for(), client_for("bob")
    r = anon.get(frame_src(bob, f"/apps/{app_id}/live/"))          # the token alone opens the files
    csp = r.headers["content-security-policy"]
    assert "app.js" in r.text and "sandbox allow-scripts" in csp and "allow-same-origin" not in csp
    assert "form-action 'none'" in csp and r.headers["referrer-policy"] == "no-referrer"
    assert anon.get("/apps/run/nonsense/f/").status_code == 401
    assert anon.get(f"/apps/{app_id}/live/").status_code == 401


def test_deep_links_keep_their_path_and_query(client_for, platform):
    app_id, bob = live_app(platform), client_for("bob")
    assert frame_src(bob, f"/apps/{app_id}/live/index.html?region=EMEA&x=%22%3E").endswith("/f/index.html?region=EMEA&x=%22%3E")
    assert bob.get(f"/apps/{app_id}/live/missing.html").status_code == 404


def test_token_acts_as_the_viewer_for_one_app_only(client_for, platform):
    app_id, anon, bob, carol = live_app(platform), client_for(), client_for("bob"), client_for("carol")
    base = api_base(bob, app_id)
    assert anon.get(f"{base}/me").json()["id"] == "bob"
    r = anon.post(f"{base}/data/query", json=Q)
    assert r.status_code == 200 and [row[0] for row in r.json()["rows"]] == ["EMEA"]
    assert r.headers["access-control-allow-origin"] == "*"         # the page has no origin; the token is the credential
    assert anon.get("/api/apps").status_code == 401
    assert carol.get(f"/apps/{app_id}/live/").status_code == 404
    platform.store.unshare(app_id, "sales", "alice")               # access is re-checked on every call
    assert anon.post(f"{base}/data/query", json=Q).status_code == 404


def test_tokens_expire_and_end_at_sign_out(client_for, platform, monkeypatch):
    app_id, anon, bob = live_app(platform), client_for(), client_for("bob")
    base = api_base(bob, app_id)
    now = time.time()
    with monkeypatch.context() as m:
        m.setattr(time, "time", lambda: now + 13 * 3600)
        assert anon.get(f"{base}/me").status_code == 401
    assert anon.get(f"{base}/me").status_code == 200
    bob.post("/api/logout")
    assert anon.get(f"{base}/me").status_code == 401


def test_the_platform_api_refuses_sandboxed_pages(client_for, platform):
    app_id, alice = live_app(platform), client_for("alice")
    r = alice.post(f"/api/apps/{app_id}/share", json={"principal": "support"}, headers={"Origin": "null"})
    assert r.status_code == 403 and platform.store.shares(app_id) == ["sales"]
    assert "access-control-allow-origin" not in alice.get("/api/me", headers={"Origin": "null"}).headers


HOSTILE = {**GOOD_APP, "extra.js": "export const x = 1;", "index.html": (
    '<!doctype html><body><pre id="out">running</pre><form id="f"><button>Go</button></form>'
    '<script src="/sdk/daybreak.js"></script><script type="module" src="extra.js"></script>'
    '<script src="app.js"></script></body>'), "app.js": """
const id = new URLSearchParams(location.search).get('app'), log = {};
const t = async (name, fn) => { try { log[name] = await fn(); } catch (e) { log[name] = 'blocked'; } };
document.getElementById('f').addEventListener('submit', (e) => { e.preventDefault(); log.form = 'handled'; });
(async () => {
  const json = { 'Content-Type': 'application/json' }, body = JSON.stringify({ principal: 'support' });
  await t('me', async () => (await daybreak.me()).id);
  await t('rows', async () => (await daybreak.query('sales_orders', {groupBy: ['region'], metrics: [{op: 'count'}]})).rows.length);
  await t('tool', async () => (await daybreak.call('enterprise-data', 'whoami', {})).id);
  await t('cookie', () => document.cookie);
  await t('parent', () => parent.document.title);
  await t('read', async () => (await fetch('/api/apps', {credentials: 'include'})).status);
  await t('share', async () => (await fetch(`/api/apps/${id}/share`, {method: 'POST', credentials: 'include', headers: json, body})).status);
  await t('blind', async () => (await fetch(`/api/apps/${id}/share`, {method: 'POST', credentials: 'include', mode: 'no-cors', body})).type);
  await t('top', () => { window.top.location = '/stolen'; return 'navigated'; });
  document.getElementById('f').requestSubmit();
  await new Promise(r => setTimeout(r, 200));
  document.getElementById('out').textContent = JSON.stringify(log);
})();
"""}


async def test_a_hostile_app_cannot_act_on_the_platform(registry_settings, platform):
    pw = pytest.importorskip("playwright.async_api")
    app_id = live_app(platform, HOSTILE)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(registry_settings, platform), port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    origin = f"http://127.0.0.1:{port}"
    try:
        async with pw.async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            # Alice owns the app, so with her cookie every one of these calls would succeed.
            assert (await page.request.post(f"{origin}/api/login", data={"user": "alice"})).ok
            await page.goto(f"{origin}/apps/{app_id}/live/?app={app_id}")
            frame = page.frames[1]
            for _ in range(200):           # the app's CSP forbids the eval that wait_for_function needs
                if (await frame.inner_text("#out")).startswith("{"):
                    break
                await asyncio.sleep(0.05)
            log = await frame.evaluate("JSON.parse(document.getElementById('out').textContent)")
            wrapper_url = page.url
            # The app's own address, opened directly in a tab, is just as isolated.
            await page.goto(frame.url)
            direct = await page.evaluate("(() => { try { return document.cookie } catch (e) { return 'blocked' } })()")
            await browser.close()
    finally:
        server.should_exit = True
        await task
    assert (log["me"], log["rows"], log["tool"], log["form"]) == ("alice", 3, "alice", "handled")   # it still works
    for attack in ("cookie", "parent", "read", "share", "top"):
        assert log[attack] == "blocked", attack
    assert direct == "blocked" and wrapper_url.endswith(f"/live/?app={app_id}")
    assert platform.store.shares(app_id) == ["sales"]
