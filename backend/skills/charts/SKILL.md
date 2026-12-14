---
name: charts
description: How to draw honest bar charts with daybreak.barChart, and when a table is better.
---
# Charts

Use `daybreak.barChart(container, labels, values, opts)` for comparisons across categories. Do not hand-draw bars.

```js
daybreak.barChart(document.getElementById("chart"),
  r.rows.map(x => x[0]), r.rows.map(x => x[1]),
  { format: (v) => "$" + (v / 1e6).toFixed(1) + "M" });
```

## Be honest
- Bars start at zero. The helper draws a zero axis and puts negatives left of it; never crop the axis.
- Label every chart with a title that says what and for which period, and say the unit ("Revenue, USD, Q1 2026").
- Pass `format` so values read well (thousands separators, %, currency); use the same format on every chart showing the same measure.
- Sort bars by value (use `orderBy` in the query) unless the categories have a natural order, such as months.
- Keep to about 12 bars; group the tail into "Other" in the query rather than in code.
- One colour is enough; the helper marks negatives itself.

## When a table is better
- Readers need exact values, or more than one measure per row.
- There are more than about 12 categories, or the values are nearly equal.
- The data is a time series with few points: show the numbers next to the chart.

## Always
- Show a loading state, an empty state ("No data for this period") and the error message.
- Never chart numbers you typed in; chart query results only.
- Give the chart container a text summary for screen readers.
