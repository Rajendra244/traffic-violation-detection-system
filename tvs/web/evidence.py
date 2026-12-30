"""Module 7: browse and download evidence images."""
from flask import Blueprint, render_template, request

from .. import db, stats

bp = Blueprint("evidence", __name__)
PAGE = 24


@bp.get("/evidence")
def index():
    filters = stats.Filters(request.args)
    where, args = filters.violations()
    base = f"FROM evidence e JOIN violations v ON v.id=e.violation_id WHERE e.kind='scene' AND {where}"
    total = db.one(f"SELECT COUNT(*) n {base}", args)["n"]
    pages = max(1, -(-total // PAGE))
    page = min(max(1, request.args.get("page", 1, type=int)), pages)
    images = db.rows(f"SELECT e.*, v.code, v.type, v.status, v.category {base} ORDER BY e.captured_at DESC, e.id DESC"
                     f" LIMIT {PAGE} OFFSET {(page - 1) * PAGE}", args)
    return render_template("evidence.html", images=images, filters=filters, total=total, page=page, pages=pages,
                           cameras=db.rows("SELECT id, name FROM cameras ORDER BY name"))
