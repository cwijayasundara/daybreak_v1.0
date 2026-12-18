"""Run a recipe-approved tool call for a running app, as the viewer, with HTTP-style outcomes.

Pure logic over the catalogue and the tool modules: the HTTP layer only turns (status, body) into a response.
"""
import asyncio
import logging

from daybreak.catalogue import Catalogue
from daybreak.recipe import Recipe, runtime_allows
from daybreak.servers import AccessDenied, BadQuery, NotFoundError, ToolContext, Unavailable, server_tools

log = logging.getLogger(__name__)

_DATA_SERVER = "enterprise-data"
_DATA_PATHS = {"/api/data/datasets": "list_datasets", "/api/data/query": "query_dataset"}


def data_gate(catalogue: Catalogue, recipe: Recipe | None, path: str) -> str | None:
    """Why a running app may not use this data path (named as under its runtime API) (None: allowed). Legacy apps (no recipe) are allowed."""
    if recipe is None:
        return None
    tool = _DATA_PATHS.get(path)
    if tool is None and path.startswith("/api/data/describe/"):
        tool = "describe_dataset"
    if tool is None:
        return f"{path} is not available to running apps"
    return runtime_allows(catalogue, recipe, _DATA_SERVER, tool)


class RuntimeCaller:
    def __init__(self, catalogue: Catalogue, settings, data, timeout: float = 10.0):
        self.catalogue, self.settings, self.data, self.timeout = catalogue, settings, data, timeout

    async def call(self, viewer: dict, recipe: Recipe, server: str, tool: str, args: dict,
                   fixtures: bool = False) -> tuple[int, dict | list]:
        reason = runtime_allows(self.catalogue, recipe, server, tool)
        if reason:
            return 403, {"detail": reason}
        why_not = self.catalogue.availability(self.settings).get(f"server:{server}")
        if why_not:
            return 503, {"detail": f"{server}: {why_not}"}
        ctx = ToolContext(viewer=viewer, settings=self.settings, data=self.data, fixtures=fixtures)
        fn = server_tools(self.catalogue.servers[server].module, ctx).get(tool)
        if fn is None:
            return 403, {"detail": f"{server}.{tool} is not available to running apps"}
        try:
            result = await asyncio.wait_for(asyncio.to_thread(lambda: fn(**(args or {}))), self.timeout)
        except asyncio.TimeoutError:
            return 504, {"detail": f"{server}.{tool} timed out"}
        except AccessDenied as e:
            return 403, {"detail": str(e)}
        except NotFoundError as e:
            return 404, {"detail": str(e)}
        except BadQuery as e:
            return 400, {"detail": str(e)}
        except (TypeError, ValueError) as e:
            return 400, {"detail": f"bad arguments: {e}"}
        except Unavailable as e:
            return 503, {"detail": str(e)}
        except Exception:
            log.exception("runtime tool %s.%s failed", server, tool)
            return 500, {"detail": "tool failed"}
        return 200, result
