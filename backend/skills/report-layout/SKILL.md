---
name: report-layout
description: "Lay out a printable one-page weekly report: headline, sections, period labels and an as-of time."
---
# Report layout

A report is one printable page (A4 or Letter portrait) that reads top to bottom without interaction.

## Structure
1. Title and period, e.g. "Sales, week of 8 to 14 Dec 2026". Compute the period from the data or today's date, never hard-code it.
2. Headline: one or two sentences with the key numbers and the change from the previous period.
3. Three to five sections, each with a heading, one chart or a small table, and a one-line takeaway.
4. Footer: "As of" date and time (when the queries ran), who is viewing (`daybreak.me()`), and the row filter applied.

## Rules
- Label every number with its period and unit; say "vs previous week" when comparing.
- Use `daybreak.barChart` for comparisons; keep tables to about 10 rows.
- Add a print stylesheet: `@media print` hides buttons and controls, avoids page breaks inside sections
  (`break-inside: avoid`), uses black text on white and a margin of about 15 mm.
- Offer a "Print" button that calls `window.print()`.
- Show loading, empty ("No data for this period") and error states; a failed section must not blank the page.
