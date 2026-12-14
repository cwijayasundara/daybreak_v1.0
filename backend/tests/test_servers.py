import json

import pytest

from daybreak.enterprise_data import USERS, AccessDenied, BadQuery, EnterpriseData
from daybreak.servers import REGISTRY, NotFoundError, ToolContext, Unavailable, server_tools
from daybreak.servers import enterprise, people, slack


@pytest.fixture(autouse=True)
def _clear_slack_cache():
    slack.clear_cache()
    yield
    slack.clear_cache()


@pytest.fixture
def ctx_for(settings, data):
    def make(viewer, fixtures=False, **overrides):
        viewer = viewer if isinstance(viewer, dict) else EnterpriseData.user(viewer)
        return ToolContext(viewer=viewer, settings=settings.__class__(**{**settings.__dict__, **overrides}),
                           data=data, fixtures=fixtures)
    return make


class FakeSlack:
    """Stands in for httpx.get: records calls and answers like the Slack Web API."""

    def __init__(self, members=None, error=None, page_size=200, endless=False):
        self.calls = []
        self.members = members or {"C1": ["U1"], "C2": ["U2"]}
        self.error = error
        self.page_size = page_size  # channels per users.conversations page
        self.endless = endless      # always answer with another cursor

    def __call__(self, url, params=None, headers=None, timeout=None):
        method = url.rsplit("/", 1)[1]
        self.calls.append({"method": method, "params": params, "headers": headers, "timeout": timeout})
        if self.error:
            return FakeResponse({"ok": False, "error": self.error})
        if method == "users.conversations":
            mine = [{"id": c, "name": f"chan-{c.lower()}"} for c, m in self.members.items() if params["user"] in m]
            start = int(params.get("cursor") or 0)
            nxt = start + self.page_size
            cursor = str(nxt) if nxt < len(mine) or self.endless else ""
            return FakeResponse({"ok": True, "channels": mine[start:nxt], "response_metadata": {"next_cursor": cursor}})
        if method == "conversations.history":
            return FakeResponse({"ok": True, "messages": [
                {"ts": "1.0", "user": "U1", "text": "hello", "files": [{"id": "F1"}]},
                {"ts": "2.0", "user": "U9", "text": "from a stranger"}]})
        raise AssertionError(method)


class FakeResponse:
    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body

    def raise_for_status(self):
        pass


def live(ctx_for, viewer="alice", **kw):
    return ctx_for(viewer, slack_bot_token="xoxb-test", slack_users=(("alice", "U1"), ("bob", "U2")), **kw)


def test_registry_and_dispatch(ctx_for):
    assert set(REGISTRY) == {"enterprise", "people", "slack"}
    assert set(server_tools("people", ctx_for("bob"))) == {"list_people", "get_person"}
    with pytest.raises(KeyError):
        server_tools("nope", ctx_for("bob"))


def test_not_found_is_a_bad_query():
    assert issubclass(NotFoundError, BadQuery)


def test_every_catalogue_tool_is_implemented(cat, ctx_for):
    for s in cat.servers.values():
        assert {t.name for t in s.tools} == set(server_tools(s.module, ctx_for("alice"))), s.id


def test_enterprise_tools_run_as_the_viewer(ctx_for):
    t = enterprise.tools(ctx_for("bob"))
    assert t["whoami"]()["id"] == "bob"
    assert {d["name"] for d in t["list_datasets"]()} == {"sales_orders"}
    assert t["describe_dataset"](dataset="sales_orders")["name"] == "sales_orders"
    res = t["query_dataset"](dataset="sales_orders", group_by=["region"], metrics=[{"op": "count"}])
    assert [row[res["columns"].index("region")] for row in res["rows"]] == ["EMEA"]
    with pytest.raises(AccessDenied):
        t["describe_dataset"](dataset="support_tickets")
    with pytest.raises(BadQuery):
        t["query_dataset"](dataset="nope")


def test_people_never_returns_email(ctx_for):
    t = people.tools(ctx_for("bob"))
    assert all("email" not in p for p in t["list_people"]())
    assert "email" not in t["get_person"](id="alice")


def test_people_filters(ctx_for):
    t = people.tools(ctx_for("bob"))
    ids = {p["id"] for p in t["list_people"](region="EMEA")}
    assert "bob" in ids and "alice" in ids and "carol" not in ids
    assert {p["id"] for p in t["list_people"](group="support")} == {"alice", "carol"}
    assert t["get_person"](id="carol") == {"id": "carol", "name": "Carol Diaz", "title": "Support Manager",
                                           "groups": USERS["carol"]["groups"], "regions": USERS["carol"]["regions"]}


def test_people_unknown_id_is_not_found(ctx_for):
    with pytest.raises(NotFoundError):
        people.tools(ctx_for("bob"))["get_person"](id="zed")


def test_slack_unmapped_viewer_denied(ctx_for):
    ctx = ctx_for("bob", slack_bot_token="xoxb-test", slack_users=(("alice", "U1"),))
    with pytest.raises(AccessDenied, match="linked to Slack"):
        slack.tools(ctx)["list_my_channels"]()


def test_slack_no_token_unavailable(ctx_for):
    ctx = ctx_for("alice", slack_bot_token=None, slack_users=(("alice", "U1"),))
    with pytest.raises(Unavailable, match="not connected"):
        slack.tools(ctx)["list_my_channels"]()


def test_slack_live_filters_membership_and_caches(ctx_for, monkeypatch):
    fake = FakeSlack()
    monkeypatch.setattr(slack.httpx, "get", fake)
    t = slack.tools(live(ctx_for))
    assert t["list_my_channels"]() == [{"id": "C1", "name": "chan-c1"}]
    assert fake.calls[0]["headers"] == {"Authorization": "Bearer xoxb-test"}
    assert fake.calls[0]["method"] == "users.conversations"
    assert fake.calls[0]["params"]["types"] == "public_channel" and fake.calls[0]["params"]["user"] == "U1"
    assert len(fake.calls) == 1  # one call for the viewer, not one per channel
    n = len(fake.calls)
    assert t["list_my_channels"]() == [{"id": "C1", "name": "chan-c1"}]
    assert len(fake.calls) == n
    with pytest.raises(AccessDenied):
        t["channel_history"](channel="C2")
    assert not any(c["method"] == "conversations.history" for c in fake.calls)


def test_slack_channels_follow_pagination(ctx_for, monkeypatch):
    fake = FakeSlack(members={f"C{i}": ["U1"] for i in range(5)}, page_size=2)
    monkeypatch.setattr(slack.httpx, "get", fake)
    assert [c["id"] for c in slack.tools(live(ctx_for))["list_my_channels"]()] == [f"C{i}" for i in range(5)]
    assert [c["params"].get("cursor") for c in fake.calls] == [None, "2", "4"]


def test_slack_channel_pages_are_capped(ctx_for, monkeypatch):
    fake = FakeSlack(members={f"C{i}": ["U1"] for i in range(50)}, page_size=1, endless=True)
    monkeypatch.setattr(slack.httpx, "get", fake)
    assert len(slack.tools(live(ctx_for))["list_my_channels"]()) == slack.MAX_PAGES == 10
    assert len(fake.calls) == 10


def test_slack_cache_is_bounded(ctx_for, monkeypatch):
    monkeypatch.setattr(slack, "MAX_CACHE", 3)
    monkeypatch.setattr(slack.httpx, "get", FakeSlack())
    t = slack.tools(live(ctx_for))
    for n in range(1, 8):
        t["channel_history"](channel="C1", limit=n)
        assert len(slack._cache) <= 3
    assert len(slack._cache) == 3
    now = slack.time.monotonic()
    monkeypatch.setattr(slack.time, "monotonic", lambda: now + slack.CACHE_SECONDS + 1)
    t["channel_history"](channel="C1", limit=9)
    assert len(slack._cache) == 2  # the expired entries went; the viewer's channel list was fetched again


def test_slack_history_resolves_names_and_drops_files(ctx_for, monkeypatch):
    monkeypatch.setattr(slack.httpx, "get", FakeSlack())
    msgs = slack.tools(live(ctx_for))["channel_history"](channel="C1")
    assert msgs == [{"ts": "1.0", "user_name": "Alice Chen", "text": "hello"},
                    {"ts": "2.0", "user_name": "someone", "text": "from a stranger"}]


def test_slack_cache_is_per_viewer_and_expires(ctx_for, monkeypatch):
    fake = FakeSlack(members={"C1": ["U1", "U2"]})
    monkeypatch.setattr(slack.httpx, "get", fake)
    slack.tools(live(ctx_for, "alice"))["list_my_channels"]()
    n = len(fake.calls)
    slack.tools(live(ctx_for, "bob"))["list_my_channels"]()
    assert len(fake.calls) > n
    n = len(fake.calls)
    now = slack.time.monotonic()
    monkeypatch.setattr(slack.time, "monotonic", lambda: now + 61)
    slack.tools(live(ctx_for, "alice"))["list_my_channels"]()
    assert len(fake.calls) > n


def test_slack_limit_clamped(ctx_for, monkeypatch):
    fake = FakeSlack()
    monkeypatch.setattr(slack.httpx, "get", fake)
    t = slack.tools(live(ctx_for))
    t["channel_history"](channel="C1", limit=500)
    assert [c for c in fake.calls if c["method"] == "conversations.history"][-1]["params"]["limit"] == 50
    t["channel_history"](channel="C1", limit=0)
    assert [c for c in fake.calls if c["method"] == "conversations.history"][-1]["params"]["limit"] == 1


@pytest.mark.parametrize("code,exc", [("missing_scope", AccessDenied), ("not_in_channel", AccessDenied),
                                      ("ratelimited", Unavailable)])
def test_slack_error_codes(ctx_for, monkeypatch, code, exc):
    monkeypatch.setattr(slack.httpx, "get", FakeSlack(error=code))
    with pytest.raises(exc, match=code):
        slack.tools(live(ctx_for))["list_my_channels"]()


def test_slack_network_failure_is_unavailable(ctx_for, monkeypatch):
    def boom(*a, **k):
        raise slack.httpx.ConnectError("down")
    monkeypatch.setattr(slack.httpx, "get", boom)
    with pytest.raises(Unavailable):
        slack.tools(live(ctx_for))["list_my_channels"]()


def test_slack_fixtures_owner_vs_restricted(ctx_for, monkeypatch):
    def no_http(*a, **k):
        raise AssertionError("fixture mode must not call HTTP")
    monkeypatch.setattr(slack.httpx, "get", no_http)
    owner = slack.tools(ctx_for("alice", fixtures=True))
    assert [c["id"] for c in owner["list_my_channels"]()] == ["C001", "C002"]
    assert len(owner["channel_history"](channel="C002")) == 3
    restricted = slack.tools(ctx_for(EnterpriseData.restricted_viewer("alice"), fixtures=True))
    assert [c["id"] for c in restricted["list_my_channels"]()] == ["C001"]
    with pytest.raises(AccessDenied):
        restricted["channel_history"](channel="C002")
    assert len(restricted["channel_history"](channel="C001", limit=2)) == 2


def test_stdio_registers_catalogue_tools(settings, monkeypatch):
    import asyncio
    from daybreak.servers import stdio
    monkeypatch.setenv("DAYBREAK_ACTING_USER", "bob")
    mcp = stdio.build("people-directory")
    assert mcp.name == "people-directory"
    assert {t.name for t in asyncio.run(mcp.list_tools())} == {"list_people", "get_person"}
    out = asyncio.run(mcp.call_tool("get_person", {"id": "zed"}))
    text = out[0][0].text if isinstance(out, tuple) else out[0].text
    assert "error" in json.loads(text)
