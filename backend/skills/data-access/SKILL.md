---
name: data-access
description: How to find and query enterprise data safely as the app owner, and how viewers' permissions apply.
requires_server: enterprise-data
---

# Enterprise data

You reach company data through the enterprise MCP tools: `whoami`, `list_datasets`, `describe_dataset`, `query_dataset`.
They run as the app owner. At run time, the app's own queries run as whoever views it, so:

- A viewer may see fewer rows (other regions are filtered out) or get a 403 for a dataset outside their groups.
- Design for that: totals are "your regions", not "the company", unless the viewer can see every region.
- Use query_dataset to try your exact queries and check the shape of the result before writing app.js.
- Prefer aggregates (group_by plus metrics) over pulling raw rows; the limit is 1000 rows per query.
- Never copy query results into app files. The app must query live.

Filters: `{"column": value}`, `{"column": [v1, v2]}` or `{"column": {"gte": ..., "lte": ..., "contains": ...}}`.
Dates are ISO strings (`2026-03-01`).
