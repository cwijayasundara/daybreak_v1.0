"""A stand-in for enterprise systems: datasets with per-user access and row filtering.

Every read names the person it runs as. Apps never hold credentials: the platform
passes the viewer's identity, so two people using one app can see different rows.
"""
import random
import sqlite3
import threading
from datetime import date, timedelta
from pathlib import Path

USERS = {
    "alice": {"name": "Alice Chen", "title": "Sales Ops Lead", "email": "alice@example.com", "groups": ["sales", "support", "everyone"], "regions": ["AMER", "EMEA", "APAC"]},
    "bob": {"name": "Bob Okafor", "title": "EMEA Sales Manager", "email": "bob@example.com", "groups": ["sales", "everyone"], "regions": ["EMEA"]},
    "carol": {"name": "Carol Diaz", "title": "Support Manager", "email": "carol@example.com", "groups": ["support", "everyone"], "regions": ["AMER", "APAC"]},
}

DATASETS = {
    "sales_orders": {
        "group": "sales",
        "description": "Closed and pending sales orders, one row per order.",
        "columns": {"order_id": "text", "order_date": "date", "region": "text", "product": "text",
                    "customer": "text", "amount": "number", "status": "text"},
    },
    "support_tickets": {
        "group": "support",
        "description": "Customer support tickets, one row per ticket.",
        "columns": {"ticket_id": "text", "opened_at": "date", "region": "text", "product": "text",
                    "priority": "text", "status": "text", "csat": "number"},
    },
}

METRIC_OPS = {"sum", "count", "avg", "min", "max"}
FILTER_OPS = {"eq": "=", "ne": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


class AccessDenied(Exception):
    pass


class BadQuery(Exception):
    pass


class EnterpriseData:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        fresh = not db_path.exists()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._lock = threading.Lock()
        if fresh:
            self._seed()

    def _seed(self) -> None:
        rnd = random.Random(42)
        regions = ["AMER", "EMEA", "APAC"]
        products = ["Atlas", "Beacon", "Comet", "Drift"]
        customers = ["Acme", "Globex", "Initech", "Umbrella", "Hooli", "Stark", "Wayne", "Tyrell"]
        start = date(2026, 1, 1)
        with self._lock:
            self._db.execute("CREATE TABLE sales_orders (order_id TEXT, order_date TEXT, region TEXT, product TEXT, customer TEXT, amount REAL, status TEXT)")
            self._db.execute("CREATE TABLE support_tickets (ticket_id TEXT, opened_at TEXT, region TEXT, product TEXT, priority TEXT, status TEXT, csat REAL)")
            for i in range(1200):
                d = start + timedelta(days=rnd.randrange(334))
                self._db.execute("INSERT INTO sales_orders VALUES (?,?,?,?,?,?,?)", (
                    f"SO-{10000 + i}", d.isoformat(), rnd.choice(regions), rnd.choice(products),
                    rnd.choice(customers), round(rnd.uniform(500, 25000), 2),
                    rnd.choices(["closed", "pending", "cancelled"], [7, 2, 1])[0]))
            for i in range(600):
                d = start + timedelta(days=rnd.randrange(334))
                self._db.execute("INSERT INTO support_tickets VALUES (?,?,?,?,?,?,?)", (
                    f"TK-{5000 + i}", d.isoformat(), rnd.choice(regions), rnd.choice(products),
                    rnd.choices(["low", "medium", "high", "urgent"], [4, 3, 2, 1])[0],
                    rnd.choices(["open", "resolved"], [1, 3])[0], rnd.choice([1, 2, 3, 4, 5, 5, 4])))
            self._db.commit()

    @staticmethod
    def user(user_id: "str | dict") -> dict:
        """A known user by id, or a synthetic viewer dict (used by the gate's restricted-viewer pass)."""
        if isinstance(user_id, dict):
            return user_id
        if user_id not in USERS:
            raise AccessDenied(f"unknown user {user_id!r}")
        return {"id": user_id, **USERS[user_id]}

    @staticmethod
    def restricted_viewer(owner_id: str) -> dict:
        """A viewer with the owner's groups but strictly fewer regions: the first region if the owner has
        several, otherwise none (which exercises the app's empty-results state)."""
        owner = EnterpriseData.user(owner_id)
        regions = owner["regions"][:1] if len(owner["regions"]) > 1 else []
        return {"id": "restricted-viewer", "name": "Restricted Viewer", "title": "Gate check viewer",
                "groups": list(owner["groups"]), "regions": regions}

    def _dataset(self, user_id: "str | dict", dataset: str) -> dict:
        user = self.user(user_id)
        if dataset not in DATASETS:
            raise BadQuery(f"unknown dataset {dataset!r}; available: {sorted(DATASETS)}")
        ds = DATASETS[dataset]
        if ds["group"] not in user["groups"]:
            raise AccessDenied(f"{user['id']} has no access to {dataset} (needs group {ds['group']!r})")
        return ds

    def list_datasets(self, user_id: "str | dict") -> list[dict]:
        groups = self.user(user_id)["groups"]
        return [{"name": n, "description": d["description"]} for n, d in DATASETS.items() if d["group"] in groups]

    def describe(self, user_id: "str | dict", dataset: str) -> dict:
        ds = self._dataset(user_id, dataset)
        sample = self.query(user_id, dataset, limit=3)
        return {"name": dataset, "description": ds["description"], "columns": ds["columns"],
                "sample_rows": sample["rows"], "row_filter": sample["row_filter"]}

    def query(self, user_id: "str | dict", dataset: str, filters: dict | None = None, group_by: list[str] | None = None,
              metrics: list[dict] | None = None, order_by: list[dict] | None = None, limit: int = 200) -> dict:
        ds = self._dataset(user_id, dataset)
        cols = ds["columns"]
        regions = self.user(user_id)["regions"]

        def col(name: str) -> str:
            if name not in cols:
                raise BadQuery(f"unknown column {name!r} in {dataset}; columns: {sorted(cols)}")
            return name

        where = [f"region IN ({','.join('?' * len(regions))})" if regions else "1 = 0"]
        args: list = list(regions)
        for name, cond in (filters or {}).items():
            c = col(name)
            if isinstance(cond, list):
                if not cond:
                    raise BadQuery(f"empty list filter on {name}")
                where.append(f"{c} IN ({','.join('?' * len(cond))})")
                args += cond
            elif isinstance(cond, dict):
                for op, val in cond.items():
                    if op == "contains":
                        where.append(f"{c} LIKE ?")
                        args.append(f"%{val}%")
                    elif op in FILTER_OPS:
                        where.append(f"{c} {FILTER_OPS[op]} ?")
                        args.append(val)
                    else:
                        raise BadQuery(f"unknown filter op {op!r}; use one of {sorted(FILTER_OPS) + ['contains']}")
            else:
                where.append(f"{c} = ?")
                args.append(cond)

        group_by = [col(g) for g in (group_by or [])]
        if group_by or metrics:
            select, aliases = list(group_by), set(group_by)
            for m in metrics or [{"op": "count"}]:
                op = str(m.get("op", "")).lower()
                if op not in METRIC_OPS:
                    raise BadQuery(f"unknown metric op {op!r}; use one of {sorted(METRIC_OPS)}")
                target = m.get("column")
                if op == "count" and target in (None, "*"):
                    alias, expr = "count", "COUNT(*)"
                else:
                    if target is None:
                        raise BadQuery(f"metric {op} needs a column")
                    alias, expr = f"{op}_{col(target)}", f"{op.upper()}({target})"
                select.append(f"{expr} AS {alias}")
                aliases.add(alias)
        else:
            select, aliases = list(cols), set(cols)

        sql = f"SELECT {', '.join(select)} FROM {dataset} WHERE {' AND '.join(where)}"
        if group_by:
            sql += f" GROUP BY {', '.join(group_by)}"
        if order_by:
            parts = []
            for o in order_by:
                name = o.get("column")
                if name not in aliases:
                    raise BadQuery(f"cannot order by {name!r}; choose from {sorted(aliases)}")
                parts.append(f"{name} {'DESC' if o.get('desc') else 'ASC'}")
            sql += f" ORDER BY {', '.join(parts)}"
        limit = max(1, min(int(limit), 1000))
        sql += f" LIMIT {limit}"
        with self._lock:
            cur = self._db.execute(sql, args)
            names = [d[0] for d in cur.description]
            rows = [list(r) for r in cur.fetchall()]
        for r in rows:
            for i, v in enumerate(r):
                if isinstance(v, float):
                    r[i] = round(v, 2)
        return {"dataset": dataset, "columns": names, "rows": rows, "row_count": len(rows),
                "row_filter": f"region in {regions}", "viewer": self.user(user_id)["id"]}
