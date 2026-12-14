"""Who is on which team and in which region. Never exposes email addresses."""
from collections.abc import Callable

from daybreak.enterprise_data import USERS
from daybreak.servers import NotFoundError, ToolContext


def _public(user_id: str) -> dict:
    u = USERS[user_id]
    return {"id": user_id, "name": u["name"], "title": u["title"], "groups": list(u["groups"]),
            "regions": list(u["regions"])}


def tools(ctx: ToolContext) -> dict[str, Callable]:
    def list_people(*, group: str | None = None, region: str | None = None) -> list[dict]:
        return [_public(i) for i, u in USERS.items()
                if (group is None or group in u["groups"]) and (region is None or region in u["regions"])]

    def get_person(*, id: str) -> dict:
        if id not in USERS:
            raise NotFoundError(f"no person {id!r}")
        return _public(id)

    return {"list_people": list_people, "get_person": get_person}
