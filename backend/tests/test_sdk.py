"""The SDK finds its runtime API, and the token for it, in the page URL."""
from pathlib import Path

import pytest

import daybreak

SDK = Path(daybreak.__file__).parent / "sdk" / "daybreak.js"
ORIGIN = "http://daybreak.test"


async def test_sdk_calls_go_to_the_apps_own_runtime_api():
    pw = pytest.importorskip("playwright.async_api")
    seen = []
    async with pw.async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            page = await browser.new_page()

            async def handle(route):
                req = route.request
                if req.url.endswith("/sdk/daybreak.js"):
                    return await route.fulfill(path=str(SDK), content_type="text/javascript")
                if "/api/" in req.url:
                    seen.append({"url": req.url, "method": req.method, "headers": await req.all_headers(),
                                 "body": req.post_data_json if req.post_data else None})
                    return await route.fulfill(status=200, content_type="application/json", body="{}")
                await route.fulfill(status=200, content_type="text/html",
                                    body='<html><body><script src="/sdk/daybreak.js"></script></body></html>')

            await page.route("**/*", handle)
            await page.goto(ORIGIN + "/apps/run/tok/f/sub/")
            assert await page.evaluate("window.vibe === window.daybreak")
            await page.evaluate("daybreak.query('sales_orders', {limit: 5})")
            await page.evaluate("daybreak.call('people-directory', 'list_people', {region: 'EMEA'})")
        finally:
            await browser.close()
    query, call = seen
    assert query["url"] == ORIGIN + "/apps/run/tok/api/data/query" and query["method"] == "POST"
    assert query["body"] == {"dataset": "sales_orders", "limit": 5}
    assert call["url"] == ORIGIN + "/apps/run/tok/api/call" and call["method"] == "POST"
    assert call["body"] == {"server": "people-directory", "tool": "list_people", "args": {"region": "EMEA"}}


async def test_call_without_context_throws_400():
    pw = pytest.importorskip("playwright.async_api")
    async with pw.async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            page = await browser.new_page()

            async def handle(route):
                if route.request.url.endswith("/sdk/daybreak.js"):
                    return await route.fulfill(path=str(SDK), content_type="text/javascript")
                await route.fulfill(status=200, content_type="text/html",
                                    body='<html><body><script src="/sdk/daybreak.js"></script></body></html>')

            await page.route("**/*", handle)
            await page.goto(ORIGIN + "/other/")
            err = await page.evaluate("daybreak.call('slack-read','x',{}).then(() => null, e => [e.status, e.message])")
            assert err == [400, "The daybreak SDK works only inside a Daybreak app"]
        finally:
            await browser.close()
