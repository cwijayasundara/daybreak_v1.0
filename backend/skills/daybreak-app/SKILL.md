---
name: daybreak-app
description: How to build, stage and fix an app on this platform. Read before writing any app code.
locked: true
---

# Building a platform app

An app is a small static web app: plain HTML, CSS and JavaScript, no build step, no frameworks.

## Files (at the workspace root)
- `spec.md`: written first. Sections: Purpose, Audience, Data (datasets and the exact queries), Acceptance checks (3-6, each checkable by looking at the running app).
- `index.html`: loads `/sdk/daybreak.js` first, then `app.js`, and links `styles.css`. All paths to your own files are relative (`app.js`, not `/app.js`).
- `app.js`: all logic. Wrap startup in an async function and catch errors.
- `styles.css`: clean, readable, system fonts.

## Hard rules (the platform checks and the reviewer enforce them)
- Read data only with `window.daybreak`. Never hard-code, paste or embed rows from the data in any file.
- No external URLs: no CDNs, web fonts, images or APIs from other sites. They are blocked.
- No credentials or tokens anywhere.
- Apps run in a sandbox: `localStorage`, `sessionStorage`, cookies, popups and the platform's own pages and APIs are unavailable. Keep state in memory or in the page's query string.
- Show a loading state, an empty state, and the error message when `daybreak.query` throws (status 403 means the viewer lacks access).
- Show who is viewing (`(await daybreak.me()).name`) and the row filter the platform applied (`result.row_filter`), so viewers understand why their numbers may differ from a colleague's.

## SDK
```js
const me = await daybreak.me();                 // {id, name, title, groups, regions}
const r = await daybreak.query("sales_orders", {
  filters: { status: "closed", order_date: { gte: "2026-01-01" } },
  groupBy: ["region"],
  metrics: [{ op: "sum", column: "amount" }, { op: "count" }],
  orderBy: [{ column: "sum_amount", desc: true }],
  limit: 100,
});                                         // {columns, rows, row_count, row_filter}
daybreak.barChart(document.getElementById("chart"), r.rows.map(x => x[0]), r.rows.map(x => x[1]));
```
`daybreak.barChart` handles negative values (drawn left of a zero axis). Use it rather than hand-drawing bars.
Metric columns are named `<op>_<column>` (`sum_amount`), and a plain count is `count`. Rows are arrays in `columns` order.

Other servers in your recipe: `await daybreak.call(server, tool, args)` returns the tool's JSON, e.g.
`daybreak.call("people-directory", "list_people", {region: "EMEA"})`. Only the recipe's read-only tools work, and
they run as the viewer. It throws like `query`: `.status` 403 (not allowed or no access) or 503 (not connected);
show the message. Enterprise data still goes through `daybreak.query`, `daybreak.describe` and `daybreak.datasets`.

## Staging and review
Call `stage_preview(note, slot)` after each meaningful change. The gate opens the app in a headless browser
three times: as you (the owner); as a viewer with your groups but fewer regions (one region, or none), whose
totals must shrink accordingly or show a clear empty state; and with every data call answered 403, which must
show a clear "you don't have access" message. All three must load without uncaught errors and show readable
text. Never derive region lists or labels from anything but the query results. The reviewer sees screenshots
of all three. Read its result:
- `checks.issues` with severity `error` must be fixed.
- `verdict.pass` false: fix every blocker and major issue in `verdict.issues`, then stage again.
Stop after three rounds and tell the owner what is still failing.
