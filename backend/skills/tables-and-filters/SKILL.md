---
name: tables-and-filters
description: Build sortable tables and filter controls from describe and query results.
---
# Tables and filters

## Tables
- Build columns from `result.columns` and rows from `result.rows`; do not hard-code headings.
- Make headers clickable to sort (toggle ascending/descending, show an arrow, set `aria-sort`). Sort numbers as numbers.
- Right-align numbers, format them (`toLocaleString`), and put the unit in the header.
- Show the row count ("42 rows") and keep the table readable at narrow widths (scroll horizontally, do not squash).

## Filter controls
- Learn what can be filtered from `await daybreak.describe(dataset)` (columns and types); never invent columns.
- Fill choices from a query, e.g. `groupBy: ["region"]` with `metrics: [{ op: "count" }]`, not from a typed list.
  Viewers see only the choices their access allows, so the list can differ between people.
- Use a select for few distinct values, a text box with `{ contains: ... }` for names, and two date inputs with `{ gte, lte }` for dates.
- Re-run the query on change (debounce typing by about 300 ms) and keep filters visible, with a "Clear filters" button.

## Empty and error states
- No rows: say "No matching rows" and name the filters in use, with a way to clear them.
- Query throws: show the message; status 403 means "You don't have access to this data".
- Always show a loading state while the query runs.
