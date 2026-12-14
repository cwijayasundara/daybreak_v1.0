"""Read-only Slack: the channels the viewer belongs to and their recent messages.

Live mode asks the Slack Web API as the bot but keeps only what the viewer's own Slack member may see.
Fixture mode (used by the gate's browser check) answers from canned demo data and never touches the network.
"""
import time
from collections.abc import Callable

import httpx

from daybreak.enterprise_data import USERS
from daybreak.servers import AccessDenied, ToolContext, Unavailable

CACHE_SECONDS = 60
MAX_LIMIT = 50
PERMISSION_ERRORS = {"not_in_channel", "channel_not_found", "missing_scope", "access_denied", "restricted_action"}

FIXTURES = {
    "C001": {"name": "sales-wins", "messages": [
        {"ts": "1760000003.000100", "user_name": "Demo Person", "text": "[demo] Closed the Example Corp deal."},
        {"ts": "1760000002.000100", "user_name": "Demo Person", "text": "[demo] Sample message: quarter on track."},
        {"ts": "1760000001.000100", "user_name": "Demo Person", "text": "[demo] Placeholder text, not real data."}]},
    "C002": {"name": "support-escalations", "messages": [
        {"ts": "1760000006.000100", "user_name": "Demo Person", "text": "[demo] Escalation about a sample ticket."},
        {"ts": "1760000005.000100", "user_name": "Demo Person", "text": "[demo] Fake note: customer waiting on reply."},
        {"ts": "1760000004.000100", "user_name": "Demo Person", "text": "[demo] Placeholder escalation, not real data."}]},
}
RESTRICTED_VIEWER = "restricted-viewer"

_cache: dict[tuple, tuple[float, object]] = {}


def clear_cache() -> None:
    _cache.clear()


def _fixture_channels(viewer: dict) -> list[str]:
    return ["C001"] if viewer.get("id") == RESTRICTED_VIEWER else list(FIXTURES)


def _clamp(limit: int) -> int:
    return max(1, min(int(limit), MAX_LIMIT))


def tools(ctx: ToolContext) -> dict[str, Callable]:
    viewer_id = ctx.viewer.get("id")
    directory = dict(ctx.settings.slack_users)

    def call(method: str, **params) -> dict:
        key = (viewer_id, method, tuple(sorted(params.items())))
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
        try:
            r = httpx.get(f"{ctx.settings.slack_api_url}/{method}", params=params, timeout=10,
                          headers={"Authorization": f"Bearer {ctx.settings.slack_bot_token}"})
            r.raise_for_status()
            body = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise Unavailable(f"Slack did not answer: {e}") from None
        if not body.get("ok"):
            code = body.get("error", "unknown_error")
            if code in PERMISSION_ERRORS:
                raise AccessDenied(f"Slack refused: {code}")
            raise Unavailable(f"Slack error: {code}")
        _cache[key] = (time.monotonic(), body)
        return body

    def member_id() -> str:
        if not ctx.settings.slack_bot_token:
            raise Unavailable("not connected: no Slack bot token")
        mid = directory.get(viewer_id)
        if not mid:
            raise AccessDenied("your Daybreak account isn't linked to Slack")
        return mid

    def my_channels() -> list[dict]:
        mid = member_id()
        out = []
        for c in call("conversations.list", types="public_channel", limit=200).get("channels", []):
            if mid in call("conversations.members", channel=c["id"], limit=1000).get("members", []):
                out.append({"id": c["id"], "name": c["name"]})
        return out

    names = {slack_id: USERS[who]["name"] for who, slack_id in directory.items() if who in USERS}

    def list_my_channels() -> list[dict]:
        if ctx.fixtures:
            return [{"id": c, "name": FIXTURES[c]["name"]} for c in _fixture_channels(ctx.viewer)]
        return my_channels()

    def channel_history(*, channel: str, limit: int = 20) -> list[dict]:
        limit = _clamp(limit)
        if ctx.fixtures:
            if channel not in _fixture_channels(ctx.viewer):
                raise AccessDenied(f"you are not a member of {channel}")
            return [dict(m) for m in FIXTURES[channel]["messages"][:limit]]
        if channel not in {c["id"] for c in my_channels()}:
            raise AccessDenied(f"you are not a member of {channel}")
        messages = call("conversations.history", channel=channel, limit=limit).get("messages", [])
        return [{"ts": m.get("ts", ""), "user_name": names.get(m.get("user"), "someone"), "text": str(m.get("text", ""))}
                for m in messages]

    return {"list_my_channels": list_my_channels, "channel_history": channel_history}
