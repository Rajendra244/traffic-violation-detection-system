"""Module 9: statistics, charts and CSV downloads."""
import csv
import io

from flask import Blueprint, Response, abort, render_template, request

from .. import config, db, stats

bp = Blueprint("reports", __name__)


@bp.get("/reports")
def index():
    filters = stats.Filters(request.args, default_days=7)
    return render_template(
        "reports.html", filters=filters, rows=stats.timeline(filters),
        by_category=stats.vehicles_by_category(filters),
        by_type=stats.violations_by("type", config.VIOLATION_TYPES, filters),
        by_status=stats.violations_by("status", config.STATUSES, filters),
        cameras=db.rows("SELECT id, name FROM cameras ORDER BY name"))


def _safe(value):
    """Stop spreadsheet programs from running text that starts like a formula."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return "" if value is None else value


@bp.get("/reports/<kind>.csv")
def download(kind):
    filters = stats.Filters(request.args, default_days=7)
    if kind == "violations":
        where, args = filters.violations()
        head = ["Violation ID", "Type", "Vehicle", "Number plate", "Camera", "Location", "Date and time", "Confidence",
                "Status", "Notes", "Reviewed by", "Reviewed at"]
        rows = [[r["code"], config.VIOLATION_TYPES[r["type"]], r["category"], r["plate"], r["name"], r["location"],
                 r["occurred_at"], round(r["confidence"], 3), r["status"], r["notes"], r["reviewed_by"],
                 r["reviewed_at"]] for r in db.rows(
                f"SELECT v.*, c.name, c.location FROM violations v JOIN cameras c ON c.id=v.camera_id"
                f" WHERE {where} ORDER BY v.occurred_at", args)]
    elif kind == "vehicles":
        where, args = filters.detections()
        head = ["Camera", "Location", "Track", "Vehicle", "Confidence", "First seen", "Last seen",
                "Crossed counting line", "Number plate"]
        rows = [[r["name"], r["location"], r["track_id"], r["category"], round(r["confidence"], 3),
                 r["first_seen"], r["last_seen"], "Yes" if r["counted"] else "No", r["plate"]] for r in db.rows(
                f"SELECT d.*, c.name, c.location FROM detections d JOIN cameras c ON c.id=d.camera_id"
                f" WHERE {where} ORDER BY d.first_seen", args)]
    elif kind == "summary":
        head = [f"{filters.group.title()} starting", *[c.title() for c in config.CATEGORIES], "All vehicles",
                *config.VIOLATION_TYPES.values(), "All violations"]
        rows = [[r["date"], *[r[c] for c in config.CATEGORIES], r["vehicles"],
                 *[r[t] for t in config.VIOLATION_TYPES], r["violations"]] for r in stats.timeline(filters)]
    else:
        abort(404)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(head)
    writer.writerows([_safe(v) for v in row] for row in rows)
    span = f"{filters.start or 'start'}_to_{filters.end or 'today'}"
    # The leading mark tells Excel that the file is UTF-8.
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={kind}_{span}.csv"})
