"""Run one catalogue server's tools as a stdio MCP server, acting as DAYBREAK_ACTING_USER.

    DAYBREAK_ACTING_USER=alice python -m daybreak.servers.stdio people-directory
"""
import functools
import json
import os
import sys

from mcp.server.fastmcp import FastMCP

from daybreak.catalogue import load_catalogue
from daybreak.config import load_settings
from daybreak.enterprise_data import AccessDenied, BadQuery, EnterpriseData
from daybreak.servers import ToolContext, Unavailable, server_tools


def _wrap(fn):
    @functools.wraps(fn)
    def run(**kwargs) -> str:
        try:
            return json.dumps(fn(**kwargs))
        except (AccessDenied, BadQuery, Unavailable) as e:
            return json.dumps({"error": str(e)})
    return run


def build(server_id: str) -> FastMCP:
    settings = load_settings()
    server = load_catalogue(settings.catalogue_dir, settings.skills_dir).servers[server_id]
    user = os.environ.get("DAYBREAK_ACTING_USER")
    if not user:
        raise AccessDenied("no acting user: refusing anonymous access")
    ctx = ToolContext(viewer=EnterpriseData.user(user), settings=settings,
                      data=EnterpriseData(settings.data_dir / "enterprise.db"))
    impls = server_tools(server.module, ctx)
    mcp = FastMCP(server_id)
    for t in server.tools:
        mcp.add_tool(_wrap(impls[t.name]), name=t.name, description=t.description)
    return mcp


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: python -m daybreak.servers.stdio <server-id>")
    try:
        mcp = build(sys.argv[1])
    except KeyError:
        sys.exit(f"unknown server {sys.argv[1]!r}")
    except AccessDenied as e:
        sys.exit(str(e))
    mcp.run()


if __name__ == "__main__":
    main()
