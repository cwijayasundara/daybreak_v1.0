"""The SDK works out which app it runs in from the page URL."""
from pathlib import Path

import pytest

import daybreak

SDK = Path(daybreak.__file__).parent / "sdk" / "daybreak.js"
ORIGIN = "http://daybreak.test"


@pytest.mark.parametrize("path,expected", [
    ("/apps/a1/slot/3/", {"app": "a1", "where": "slot", "n": 3}),
    ("/apps/a1/v/7/x/", {"app": "a1", "where": "v", "n": 7}),
    ("/apps/a1/live/", {"app": "a1", "where": "live", "n": 0}),
    ("/other/", None),
])
async def test_sdk_context_from_paths(path, expected):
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
            await page.goto(ORIGIN + path)
            assert await page.evaluate("daybreak._context()") == expected
            assert await page.evaluate("window.vibe === window.daybreak")
        finally:
            await browser.close()


async def test_sdk_sends_app_header_and_call_body():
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
            await page.goto(ORIGIN + "/apps/a1/slot/3/")
            await page.evaluate("daybreak.query('sales_orders', {limit: 5})")
            await page.evaluate("daybreak.call('people-directory', 'list_people', {region: 'EMEA'})")
        finally:
            await browser.close()
    query, call = seen
    assert query["url"] == ORIGIN + "/api/data/query" and query["method"] == "POST"
    assert query["headers"]["x-daybreak-app"] == "a1:slot:3"
    assert query["body"] == {"dataset": "sales_orders", "limit": 5}
    assert call["url"] == ORIGIN + "/api/apps/a1/call" and call["method"] == "POST"
    assert call["headers"]["x-daybreak-app"] == "a1:slot:3"
    assert call["body"] == {"where": "slot", "n": 3, "server": "people-directory", "tool": "list_people",
                            "args": {"region": "EMEA"}}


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
            assert err == [400, "daybreak.call works only inside a Daybreak app"]
        finally:
            await browser.close()
