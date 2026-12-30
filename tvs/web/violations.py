"""Module 8: list, review and update violation records."""
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from .. import config, db, stats
from ..engine import plates

bp = Blueprint("violations", __name__)
PAGE = 25


@bp.get("/violations")
def index():
    filters = stats.Filters(request.args)
    where, args = filters.violations()
    total = db.one(f"SELECT COUNT(*) n FROM violations v WHERE {where}", args)["n"]
    pages = max(1, -(-total // PAGE))
    page = min(max(1, request.args.get("page", 1, type=int)), pages)
    found = db.rows(
        f"""SELECT v.*, c.name camera_name,
                   (SELECT file_name FROM evidence WHERE violation_id=v.id AND kind='vehicle') image
            FROM violations v JOIN cameras c ON c.id=v.camera_id
            WHERE {where} ORDER BY v.occurred_at DESC, v.id DESC LIMIT {PAGE} OFFSET {(page - 1) * PAGE}""", args)
    return render_template("violations.html", violations=found, filters=filters, total=total, page=page,
                           pages=pages, cameras=db.rows("SELECT id, name FROM cameras ORDER BY name"))


@bp.get("/api/violations/new")
def fresh():
    """Violations recorded after the given number. Every open page asks for this to show alerts."""
    after = request.args.get("after", 0, type=int)
    found = db.rows("SELECT v.id, v.code, v.type, v.category, c.name camera FROM violations v"
                    " JOIN cameras c ON c.id=v.camera_id WHERE v.id > ? ORDER BY v.id", (after,))
    pending = db.one("SELECT COUNT(*) n FROM violations WHERE status='Pending'")["n"]
    return jsonify(pending=pending, items=[
        {"id": r["id"], "code": r["code"], "camera": r["camera"], "category": r["category"],
         "type": config.VIOLATION_TYPES[r["type"]], "url": url_for("violations.show", violation_id=r["id"])}
        for r in found])


def _next_pending(after):
    return (db.one("SELECT id FROM violations WHERE status='Pending' AND id > ? ORDER BY id LIMIT 1", (after,))
            or db.one("SELECT id FROM violations WHERE status='Pending' AND id != ? ORDER BY id LIMIT 1", (after,)))


@bp.get("/violations/<int:violation_id>")
def show(violation_id):
    violation = db.one(
        """SELECT v.*, c.name camera_name, c.location, x.original_name video_name
           FROM violations v JOIN cameras c ON c.id=v.camera_id LEFT JOIN videos x ON x.id=v.video_id
           WHERE v.id=?""", (violation_id,)) or abort(404)
    return render_template(
        "violation.html", v=violation, next_pending=_next_pending(violation_id),
        evidence=db.rows("SELECT * FROM evidence WHERE violation_id=? ORDER BY kind", (violation_id,)))


@bp.post("/violations/<int:violation_id>")
def review(violation_id):
    if not db.one("SELECT 1 FROM violations WHERE id=?", (violation_id,)):
        abort(404)
    if "plate" in request.form:
        plate = plates.clean(request.form["plate"])[:12]
        old = db.one("SELECT plate FROM violations WHERE id=?", (violation_id,))["plate"]
        if plate != (old or ""):
            db.run("UPDATE violations SET plate=?, plate_confidence=NULL, plate_by=? WHERE id=?",
                   (plate or None, g.admin["username"], violation_id))
    status, notes = request.form.get("status"), request.form.get("notes", "").strip()[:4000]
    if status in config.STATUSES:
        pending = status == "Pending"
        db.run("UPDATE violations SET status=?, notes=?, reviewed_by=?, reviewed_at=? WHERE id=?",
               (status, notes, None if pending else g.admin["username"],
                None if pending else db.stamp(), violation_id))
        flash(f"Marked as {status}.", "ok")
    else:
        db.run("UPDATE violations SET notes=? WHERE id=?", (notes, violation_id))
        flash("Saved.", "ok")
    return redirect(url_for("violations.show", violation_id=violation_id))
