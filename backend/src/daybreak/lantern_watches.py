"""Data watches: wake a Lantern when the answer to a query changes.

A watch is a saved query over company data, run as the Lantern's owner every N minutes by the scheduler (no
model call). The first check records a baseline. After that, a result that differs from what the Lantern last
saw becomes one "data_changed" event with a diff: rows added, removed and changed. Changes that pile up while
the Lantern is busy, paused or over budget stay one up-to-date event per watch, never a flood.

State per watch: base_* is what the Lantern has been told about (the baseline it last saw), cur_* is the latest
result. The base moves forward when a run that was given the watch's event succeeds, or silently for changes the watch ignores
(wake_on = "rows_added" and nothing was added).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections import Counter

from daybreak.enterprise_data import AccessDenied, BadQuery, EnterpriseData
from daybreak.lanterns import LanternError, LanternStore

MAX_WATCHES = 5
MIN_EVERY_MINUTES = 5
MAX_ROWS = 500
MAX_DIFF_ROWS = 20
WAKE_ON = {"any_change", "rows_added"}
QUERY_KEYS = {"filters", "group_by", "metrics", "order_by", "limit"}


def _hash(columns: list, rows: list) -> str:
    return hashlib.sha256(json.dumps([columns, rows], sort_keys=True, default=str).encode()).hexdigest()


def diff_rows(columns: list[str], before: list[list], after: list[list], key_cols: list[str] | None) -> dict:
    """Rows added, removed and changed. Rows are matched by key_cols (the group-by columns, or the first column
    when it is unique); without a usable key, it is a plain multiset difference (no "changed")."""
    def keyed(rows, idx):
        keys = [tuple(r[i] for i in idx) for r in rows]
        return dict(zip(keys, rows)) if len(set(keys)) == len(keys) else None

    idx = [columns.index(c) for c in (key_cols or []) if c in columns] or ([0] if columns else [])
    kb, ka = (keyed(before, idx), keyed(after, idx)) if idx else (None, None)
    if kb is not None and ka is not None:
        added = [ka[k] for k in ka if k not in kb]
        removed = [kb[k] for k in kb if k not in ka]
        changed = [{"key": list(k), "before": kb[k], "after": ka[k]} for k in ka if k in kb and kb[k] != ka[k]]
    else:
        cb, ca = Counter(json.dumps(r, default=str) for r in before), Counter(json.dumps(r, default=str) for r in after)
        added = [json.loads(r) for r in (ca - cb).elements()]
        removed = [json.loads(r) for r in (cb - ca).elements()]
        changed = []
    return {"columns": columns, "key": [columns[i] for i in idx],
            "counts": {"added": len(added), "removed": len(removed), "changed": len(changed),
                       "rows_before": len(before), "rows_after": len(after)},
            "added": added[:MAX_DIFF_ROWS], "removed": removed[:MAX_DIFF_ROWS], "changed": changed[:MAX_DIFF_ROWS],
            "truncated": max(len(added), len(removed), len(changed)) > MAX_DIFF_ROWS}


class LanternWatches:
    def __init__(self, lanterns: LanternStore, data: EnterpriseData):
        self.lanterns, self.data = lanterns, data
        self._x = lanterns.db.execute

    @staticmethod
    def _row(r: dict) -> dict:
        out = {k: r[k] for k in ("id", "lantern_id", "name", "every_minutes", "wake_on", "status", "created_by",
                                 "created_at", "next_check_at", "last_checked_at", "last_changed_at", "last_error")}
        out["query"] = json.loads(r["query"])
        out["rows"] = len(json.loads(r["cur_rows"])) if r.get("cur_rows") else None
        return out

    def _run(self, owner: str, query: dict) -> tuple[list, list]:
        q = query
        r = self.data.query(owner, q["dataset"], q.get("filters"), q.get("group_by"), q.get("metrics"),
                            q.get("order_by"), min(int(q.get("limit") or MAX_ROWS), MAX_ROWS))
        return r["columns"], r["rows"]

    def add(self, lid: str, name: str, query: dict, every_minutes: int = 15, wake_on: str = "any_change",
            created_by: str = "owner", now: float | None = None) -> dict:
        """Validate by running the query once as the owner; that result is the baseline."""
        lantern = self.lanterns.get(lid)
        name = (name or "").strip()[:80]
        if not name:
            raise LanternError("a watch needs a name")
        if not isinstance(query, dict) or not query.get("dataset"):
            raise LanternError("query needs a dataset")
        if bad := set(query) - QUERY_KEYS - {"dataset"}:
            raise LanternError(f"unknown query keys {sorted(bad)}; use dataset, {', '.join(sorted(QUERY_KEYS))}")
        if int(every_minutes) < MIN_EVERY_MINUTES:
            raise LanternError(f"check at most every {MIN_EVERY_MINUTES} minutes")
        if wake_on not in WAKE_ON:
            raise LanternError(f"wake_on must be one of {sorted(WAKE_ON)}")
        if len(self.list(lid)) >= MAX_WATCHES:
            raise LanternError(f"at most {MAX_WATCHES} watches per Lantern; remove one first")
        try:
            columns, rows = self._run(lantern["owner"], query)
        except (BadQuery, AccessDenied) as e:
            raise LanternError(f"the query does not run: {e}")
        now = now or time.time()
        h = _hash(columns, rows)
        w = self._x("INSERT INTO lantern_watches (lantern_id, name, query, every_minutes, wake_on, status, created_by, "
                    "created_at, next_check_at, last_checked_at, base_hash, base_rows, cur_hash, cur_rows, columns) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING *",
                    (lid, name, json.dumps(query), int(every_minutes), wake_on, "active", created_by, now,
                     now + int(every_minutes) * 60, now, h, json.dumps(rows, default=str), h,
                     json.dumps(rows, default=str), json.dumps(columns)))[0]
        self.lanterns.apps.audit(lantern["owner"], None, "lantern_watch_add",
                                 {"lantern": lid, "watch": w["id"], "by": created_by, "dataset": query["dataset"]})
        out = {**self._row(w), "baseline_rows": len(rows)}
        limit = min(int(query.get("limit") or MAX_ROWS), MAX_ROWS)
        if len(rows) >= limit:
            out["warning"] = (f"The result fills the row limit ({limit}), so changes beyond it are invisible. "
                              f"Narrow the filters, aggregate with group_by, or raise the limit (max {MAX_ROWS}).")
        return out

    def list(self, lid: str) -> list[dict]:
        return [self._row(r) for r in self._x("SELECT * FROM lantern_watches WHERE lantern_id = ? ORDER BY id", (lid,))]

    def remove(self, lid: str, watch_id: int, actor: str) -> None:
        rows = self._x("DELETE FROM lantern_watches WHERE id = ? AND lantern_id = ? RETURNING id", (watch_id, lid))
        if not rows:
            raise LanternError("no such watch")
        if pending := self._pending_event(lid, int(watch_id)):
            self._x("DELETE FROM lantern_events WHERE id = ?", (pending["id"],))
        self.lanterns.apps.audit(actor, None, "lantern_watch_remove", {"lantern": lid, "watch": watch_id})

    # ---- checking (called by the scheduler) ----
    def due(self, now: float | None = None) -> list[int]:
        return [r["id"] for r in self._x(
            "SELECT w.id FROM lantern_watches w JOIN lanterns l ON l.id = w.lantern_id "
            "WHERE l.status = 'active' AND w.next_check_at <= ? ORDER BY w.next_check_at", (now or time.time(),))]

    def check(self, watch_id: int, now: float | None = None) -> str:
        """Check one watch. Returns what happened: skipped | unchanged | changed | ignored | reverted | error."""
        now = now or time.time()
        if self._being_handled(watch_id):   # compare again once the run has succeeded or failed
            return "skipped"
        claimed = self._x("UPDATE lantern_watches SET next_check_at = ? + every_minutes * 60 "
                          "WHERE id = ? AND next_check_at <= ? RETURNING *", (now, watch_id, now))
        if not claimed:            # another server got it first
            return "skipped"
        w = claimed[0]
        lantern = self.lanterns.get(w["lantern_id"])
        try:
            columns, rows = self._run(lantern["owner"], json.loads(w["query"]))
        except (BadQuery, AccessDenied) as e:
            self._x("UPDATE lantern_watches SET status = 'error', last_error = ?, last_checked_at = ? WHERE id = ?",
                    (str(e)[:500], now, watch_id))
            return "error"
        h = _hash(columns, rows)
        self._x("UPDATE lantern_watches SET cur_hash = ?, cur_rows = ?, columns = ?, last_checked_at = ?, "
                "status = 'active', last_error = NULL WHERE id = ?",
                (h, json.dumps(rows, default=str), json.dumps(columns), now, watch_id))
        pending = self._pending_event(w["lantern_id"], watch_id)
        if h == w["base_hash"]:
            if pending:            # it changed and changed back before the Lantern looked: nothing to tell
                self._x("DELETE FROM lantern_events WHERE id = ?", (pending["id"],))
                return "reverted"
            return "unchanged"
        query = json.loads(w["query"])
        d = diff_rows(columns, json.loads(w["base_rows"] or "[]"), rows, query.get("group_by"))
        if w["wake_on"] == "rows_added" and not d["counts"]["added"]:
            self._x("UPDATE lantern_watches SET base_hash = ?, base_rows = ? WHERE id = ?",
                    (h, json.dumps(rows, default=str), watch_id))
            if pending:
                self._x("DELETE FROM lantern_events WHERE id = ?", (pending["id"],))
            return "ignored"
        payload = {"watch_id": watch_id, "name": w["name"], "query": query, "after_hash": h,
                   "since": w["last_changed_at"] or w["created_at"], **d}
        if pending:                # keep one up-to-date event per watch
            self._x("UPDATE lantern_events SET payload = ?, created_at = ? WHERE id = ?",
                    (json.dumps(payload, default=str), now, pending["id"]))
        else:
            self.lanterns.add_event(w["lantern_id"], "data_changed", payload, now=now)
        self._x("UPDATE lantern_watches SET last_changed_at = ? WHERE id = ?", (now, watch_id))
        return "changed"

    def _pending_event(self, lid: str, watch_id: int) -> dict | None:
        for e in self.lanterns.pending_events(lid):
            if e["kind"] == "data_changed" and e["payload"].get("watch_id") == watch_id:
                return e
        return None

    def _being_handled(self, watch_id: int) -> bool:
        rows = self._x("SELECT e.payload FROM lantern_events e JOIN lantern_runs r ON r.id = e.run_id "
                       "JOIN lantern_watches w ON w.lantern_id = e.lantern_id "
                       "WHERE w.id = ? AND e.kind = 'data_changed' AND r.status = 'running'", (watch_id,))
        return any(json.loads(r["payload"]).get("watch_id") == watch_id for r in rows)

    def acknowledge(self, events: list[dict]) -> None:
        """A run handled these events: what it saw becomes the new baseline."""
        for e in events:
            if e["kind"] == "data_changed":
                self._x("UPDATE lantern_watches SET base_hash = cur_hash, base_rows = cur_rows "
                        "WHERE id = ? AND cur_hash = ?", (e["payload"]["watch_id"], e["payload"]["after_hash"]))

    async def check_due(self, now: float | None = None) -> dict[int, str]:
        out = {}
        for wid in await asyncio.to_thread(self.due, now):
            out[wid] = await asyncio.to_thread(self.check, wid, now)
        return out


def describe_change(p: dict) -> str:
    c = p["counts"]
    lines = [f"- data_changed: watch #{p['watch_id']} {json.dumps(p['name'])} on {p['query'].get('dataset')} "
             f"(query {json.dumps({k: v for k, v in p['query'].items() if k != 'dataset'})}): "
             f"{c['added']} added, {c['removed']} removed, {c['changed']} changed "
             f"({c['rows_before']} -> {c['rows_after']} rows). Columns: {p['columns']}."]
    for label in ("added", "removed"):
        if p[label]:
            lines.append(f"  {label}: " + json.dumps(p[label], default=str))
    if p["changed"]:
        lines.append("  changed (key, before -> after): " + json.dumps(
            [[ch["key"], ch["before"], ch["after"]] for ch in p["changed"]], default=str))
    if p.get("truncated"):
        lines.append(f"  (lists cut at {MAX_DIFF_ROWS} rows; query the data for the rest)")
    return "\n".join(lines)
