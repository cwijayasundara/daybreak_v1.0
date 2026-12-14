"""MCP server exposing enterprise data, acting as one named user.

The platform starts it per builder session with DAYBREAK_ACTING_USER set to the app owner,
so the builder agent sees exactly what its owner may see. Other MCP clients can run it
the same way: `DAYBREAK_ACTING_USER=alice uv run daybreak-mcp`.
"""
import json
import os

from mcp.server.fastmcp import FastMCP

from daybreak.config import load_settings
from daybreak.enterprise_data import AccessDenied, BadQuery, EnterpriseData

mcp = FastMCP("enterprise-data")
_data = EnterpriseData(load_settings().data_dir / "enterprise.db")


def _acting_user() -> str:
    user = os.environ.get("DAYBREAK_ACTING_USER")
    if not user:
        raise AccessDenied("no acting user: refusing anonymous access")
    return user


def _call(fn, *args, **kwargs) -> str:
    try:
        return json.dumps(fn(_acting_user(), *args, **kwargs))
    except (AccessDenied, BadQuery) as e:
        return json.dumps({"error": str(e)})


@mcp.tool()
def whoami() -> str:
    """Return the user this session acts as, with their groups and visible regions."""
    try:
        return json.dumps(EnterpriseData.user(_acting_user()))
    except AccessDenied as e:
        return json.dumps({"error": str(e)})


@mcp.tool()
def list_datasets() -> str:
    """List the enterprise datasets the acting user may read."""
    return _call(_data.list_datasets)


@mcp.tool()
def describe_dataset(dataset: str) -> str:
    """Describe a dataset: columns with types, three sample rows and the row filter applied to this user."""
    return _call(_data.describe, dataset)


@mcp.tool()
def query_dataset(dataset: str, filters: dict | None = None, group_by: list[str] | None = None,
                  metrics: list[dict] | None = None, order_by: list[dict] | None = None, limit: int = 50) -> str:
    """Query a dataset as the acting user. Rows outside the user's regions are never returned.

    filters: {"column": value | [values] | {"gte"|"lte"|"gt"|"lt"|"eq"|"ne"|"contains": value}}
    group_by: ["column", ...]
    metrics: [{"op": "sum"|"count"|"avg"|"min"|"max", "column": "amount"}]  (count needs no column)
    order_by: [{"column": "sum_amount", "desc": true}]
    """
    return _call(_data.query, dataset, filters, group_by, metrics, order_by, limit)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
