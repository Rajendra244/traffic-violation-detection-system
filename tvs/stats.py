"""Filters and totals shared by the dashboard, the violation list and the reports."""
import re
from datetime import date, datetime, timedelta

from . import config, db


def _date(value):
    try:
        return datetime.strptime(value or "", "%Y-%m-%d").date()
    except ValueError:
        return None


class Filters:
    """Reads filter values from the page address and turns them into SQL conditions."""

    def __init__(self, args, default_days=None):
        today = date.today()
        self.start, self.end = _date(args.get("from")), _date(args.get("to"))
        period = args.get("period", "")
        if period.isdigit() and int(period) in (1, 7, 30):
            self.start, self.end = today - timedelta(days=int(period) - 1), today
        elif default_days and not self.start and not self.end and "from" not in args:
            self.start, self.end = today - timedelta(days=default_days - 1), today
        if self.start and self.end and self.start > self.end:
            self.start, self.end = self.end, self.start
        self.category = args.get("category") if args.get("category") in config.CATEGORIES else ""
        self.type = args.get("type") if args.get("type") in config.VIOLATION_TYPES else ""
        self.status = args.get("status") if args.get("status") in config.STATUSES else ""
        self.camera = int(args["camera"]) if args.get("camera", "").isdigit() else ""
        self.plate = re.sub(r"[^A-Z0-9]", "", args.get("plate", "").upper())
        self.group = args.get("group") if args.get("group") in ("day", "week", "month") else "day"

    def _build(self, column, conditions):
        if self.start:
            conditions.append((f"{column} >= ?", f"{self.start} 00:00:00"))
        if self.end:
            conditions.append((f"{column} <= ?", f"{self.end} 23:59:59"))
        used = [(sql, v) for sql, v in conditions if v != ""]
        return (" AND ".join(sql for sql, _ in used) or "1=1"), [v for _, v in used]

    def detections(self):
        return self._build("d.first_seen", [
            ("d.category=?", self.category), ("d.camera_id=?", self.camera),
            ("d.plate LIKE ?", f"%{self.plate}%" if self.plate else "")])

    def violations(self):
        return self._build("v.occurred_at", [
            ("v.category=?", self.category), ("v.camera_id=?", self.camera),
            ("v.type=?", self.type), ("v.status=?", self.status),
            ("v.plate LIKE ?", f"%{self.plate}%" if self.plate else "")])

    def query(self):
        """The same filters as address parameters, for links and downloads."""
        values = {"from": self.start or "", "to": self.end or "", "category": self.category,
                  "type": self.type, "status": self.status, "camera": self.camera, "group": self.group, "plate": self.plate}
        return {k: str(v) for k, v in values.items()}


def vehicles_by_category(filters):
    where, args = filters.detections()
    found = {r["category"]: r for r in db.rows(
        f"SELECT category, COUNT(*) n, SUM(counted) counted FROM detections d WHERE {where} GROUP BY category", args)}
    return [{"key": c, "n": found[c]["n"] if c in found else 0,
             "counted": found[c]["counted"] if c in found else 0} for c in config.CATEGORIES]


def violations_by(column, keys, filters):
    where, args = filters.violations()
    found = {r["k"]: r["n"] for r in db.rows(
        f"SELECT {column} k, COUNT(*) n FROM violations v WHERE {where} GROUP BY {column}", args)}
    return {k: found.get(k, 0) for k in keys}


def bucket(day, group):
    if group == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1) if group == "month" else day


def _next(day, group):
    if group == "month":
        return (day + timedelta(days=32)).replace(day=1)
    return day + timedelta(days=7 if group == "week" else 1)


def timeline(filters):
    """One row per day, week or month, with zero rows included."""
    table = {}

    def add(day_text, key, n):
        start = bucket(datetime.strptime(day_text, "%Y-%m-%d").date(), filters.group)
        table.setdefault(start, {})
        table[start][key] = table[start].get(key, 0) + n

    where, args = filters.detections()
    for r in db.rows(f"SELECT date(first_seen) day, category k, COUNT(*) n FROM detections d"
                     f" WHERE {where} GROUP BY day, k", args):
        add(r["day"], r["k"], r["n"])
    where, args = filters.violations()
    for r in db.rows(f"SELECT date(occurred_at) day, type k, COUNT(*) n FROM violations v"
                     f" WHERE {where} GROUP BY day, k", args):
        add(r["day"], r["k"], r["n"])

    if not table and not (filters.start and filters.end):
        return []
    first = bucket(filters.start or min(table), filters.group)
    last = bucket(filters.end or max(table), filters.group)
    keys = [*config.CATEGORIES, *config.VIOLATION_TYPES]
    result, day = [], first
    while day <= last:
        values = table.get(day, {})
        name = day.strftime("%b %Y") if filters.group == "month" else day.strftime("%d %b")
        result.append({"date": day.isoformat(), "label": name,
                       **{k: values.get(k, 0) for k in keys},
                       "vehicles": sum(values.get(k, 0) for k in config.CATEGORIES),
                       "violations": sum(values.get(k, 0) for k in config.VIOLATION_TYPES)})
        day = _next(day, filters.group)
    return result
