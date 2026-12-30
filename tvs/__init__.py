"""Real-Time Traffic Violation Detection System."""
from datetime import datetime, timedelta

from flask import Flask, g, render_template

from . import config, db


def create_app(start_worker=True):
    from .engine.live import LiveManager
    from .engine.videos import VideoWorker
    from .web import account, auth, cameras, dashboard, evidence, model, reports, settings, videos, violations

    config.ensure_dirs()
    db.init()
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=config.secret_key(),
        MAX_CONTENT_LENGTH=config.MAX_UPLOAD_MB * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    )
    app.live = LiveManager()
    app.worker = VideoWorker() if start_worker else None
    app.teardown_appcontext(db.close_db)

    for module in (auth, dashboard, videos, cameras, violations, evidence, reports, settings, model, account):
        app.register_blueprint(module.bp)

    app.before_request(auth.protect)
    app.jinja_env.globals.update(
        csrf_token=auth.csrf_token, violation_types=config.VIOLATION_TYPES,
        categories=config.CATEGORIES, statuses=config.STATUSES)
    app.jinja_env.filters["when"] = nice_time
    app.jinja_env.filters["zip_same"] = lambda items: [(i, i.capitalize()) for i in items]
    app.jinja_env.filters["pct"] = lambda v: f"{100 * (v or 0):.0f}%"

    @app.context_processor
    def sidebar():
        if not g.get("admin"):
            return {}
        row = db.one("SELECT SUM(status='Pending') pending, MAX(id) last FROM violations")
        return {"pending_total": row["pending"] or 0, "last_violation": row["last"] or 0}

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.errorhandler(404)
    def missing(_error):
        return render_template("error.html", title="Page not found",
                               text="This record may have been deleted, or the address is wrong."), 404

    @app.errorhandler(400)
    def bad(error):
        return render_template("error.html", title="That request could not be used", text=error.description), 400

    @app.errorhandler(413)
    def too_big(_error):
        return render_template("error.html", title="The file is too large",
                               text=f"Videos can be up to {config.MAX_UPLOAD_MB} MB."), 413
    return app


def nice_time(value, with_time=True):
    if not value:
        return "Never"
    moment = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    return moment.strftime("%d %b %Y, %H:%M:%S" if with_time else "%d %b %Y")
