"""Tool modules behind the catalogue's servers.

Each module exposes `tools(ctx) -> {tool_name: callable}`. Callables take keyword arguments only and raise
AccessDenied (403), BadQuery (400, NotFoundError 404) or Unavailable (503). Which tools an app may call is
decided by the caller from the catalogue, not here.
"""
from collections.abc import Callable
from dataclasses import dataclass

from daybreak.config import Settings
from daybreak.enterprise_data import AccessDenied, BadQuery, EnterpriseData

__all__ = ["AccessDenied", "BadQuery", "NotFoundError", "Unavailable", "ToolContext", "REGISTRY", "server_tools"]


class NotFoundError(BadQuery):
    """The thing asked for does not exist (a BadQuery the HTTP layer can answer with 404)."""


class Unavailable(Exception):
    """The backing service cannot answer right now (not connected, down, rate limited)."""


@dataclass
class ToolContext:
    viewer: dict            # a full user dict; may be the synthetic restricted-viewer
    settings: Settings
    data: EnterpriseData
    fixtures: bool = False  # answer from canned demo data, never from a real service


from daybreak.servers import enterprise, people, slack  # noqa: E402  (they import ToolContext from here)

REGISTRY = {"enterprise": enterprise, "people": people, "slack": slack}


def server_tools(module_key: str, ctx: ToolContext) -> dict[str, Callable]:
    return REGISTRY[module_key].tools(ctx)
