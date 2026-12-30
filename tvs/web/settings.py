"""Detection settings."""
from flask import Blueprint, flash, redirect, render_template, request, url_for

from .. import config, db
from ..engine import detector, plates

bp = Blueprint("settings", __name__)


@bp.route("/settings", methods=["GET", "POST"])
def home():
    if request.method == "POST":
        if "reset" in request.form:
            db.run("DELETE FROM settings")
            flash("Default settings restored.", "ok")
            return redirect(url_for("settings.home"))
        values, wrong = {}, []
        for name, (default, low, high, label, _help) in config.SETTINGS.items():
            try:
                value = type(default)(request.form.get(name, ""))
                if not low <= value <= high:
                    raise ValueError
                values[name] = value
            except ValueError:
                wrong.append(f"{label} must be between {low} and {high}.")
        if wrong:
            flash(" ".join(wrong), "error")
        else:
            for name, value in values.items():
                db.run("INSERT INTO settings (name, value) VALUES (?,?)"
                       " ON CONFLICT(name) DO UPDATE SET value=excluded.value", (name, str(value)))
            flash("Settings saved. They apply to the next analysis or live session you start.", "ok")
        return redirect(url_for("settings.home"))
    return render_template("settings.html", specs=config.SETTINGS, values=db.load_settings(db.get_db()),
                           helmet=detector.helmet_status(), plates=plates.status(), vehicle_ready=config.VEHICLE_MODEL.exists())
