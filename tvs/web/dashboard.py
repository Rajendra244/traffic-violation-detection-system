"""Module 2: the overview page."""
from flask import Blueprint, render_template, request

from .. import config, db, stats

bp = Blueprint("dashboard", __name__)


@bp.get("/")
def home():
    everything = stats.Filters({})
    recent_days = stats.Filters({}, default_days=14)
    activity = db.rows(
        """SELECT * FROM (
             SELECT 'vehicle' kind, d.first_seen at, d.category, c.name camera, NULL type, NULL id, NULL code, NULL status
               FROM detections d JOIN cameras c ON c.id=d.camera_id ORDER BY d.first_seen DESC LIMIT 10)
           UNION ALL SELECT * FROM (
             SELECT 'violation', v.occurred_at, v.category, c.name, v.type, v.id, v.code, v.status
               FROM violations v JOIN cameras c ON c.id=v.camera_id ORDER BY v.occurred_at DESC LIMIT 10)
           ORDER BY 2 DESC LIMIT 10""")
    return render_template(
        "dashboard.html",
        by_category=stats.vehicles_by_category(everything),
        by_type=stats.violations_by("type", config.VIOLATION_TYPES, everything),
        by_status=stats.violations_by("status", config.STATUSES, everything),
        days=stats.timeline(recent_days), activity=activity,
        cameras=db.one("SELECT COUNT(*) n FROM cameras")["n"])
