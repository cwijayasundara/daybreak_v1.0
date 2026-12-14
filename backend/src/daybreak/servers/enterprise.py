"""Enterprise datasets, queried as the viewer."""
from collections.abc import Callable

from daybreak.servers import ToolContext


def tools(ctx: ToolContext) -> dict[str, Callable]:
    data, viewer = ctx.data, ctx.viewer

    def whoami() -> dict:
        return data.user(viewer)

    def list_datasets() -> list[dict]:
        return data.list_datasets(viewer)

    def describe_dataset(*, dataset: str) -> dict:
        return data.describe(viewer, dataset)

    def query_dataset(*, dataset: str, filters: dict | None = None, group_by: list[str] | None = None,
                      metrics: list[dict] | None = None, order_by: list[dict] | None = None, limit: int = 50) -> dict:
        return data.query(viewer, dataset, filters, group_by, metrics, order_by, limit)

    return {f.__name__: f for f in (whoami, list_datasets, describe_dataset, query_dataset)}
