"""Module 1: administrator login, sessions and page protection."""
import hmac
import secrets
import time

from flask import (Blueprint, abort, flash, g, redirect, render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from .. import db

bp = Blueprint("auth", __name__)

OPEN_PAGES = {"auth.login", "auth.setup", "static"}
MIN_PASSWORD = 10
MAX_FAILURES, LOCK_SECONDS = 5, 300
_failures = {}                                     # address -> [times of failed logins]
_DUMMY_HASH = generate_password_hash("not a real password")


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(32)
    return session["csrf"]


def protect():
    """Runs before every request: checks the login and, for changes, the form token."""
    if request.endpoint == "static":
        return None
    g.admin = None
    if session.get("admin_id"):
        g.admin = db.one("SELECT * FROM admins WHERE id=?", (session["admin_id"],))
        # A changed password signs out every older session.
        if g.admin and session.get("stamp") != g.admin["password_hash"][-16:]:
            g.admin = None
    if request.method == "POST":
        sent = request.form.get("csrf") or request.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(sent, session.get("csrf", "")) or not sent:
            abort(400, "This page was open too long. Go back, reload it and try again.")
    if g.admin or request.endpoint in OPEN_PAGES:
        return None
    if request.path.startswith("/api/"):
        abort(401)
    return redirect(url_for("auth.login", next=request.full_path.rstrip("?") if request.method == "GET" else None))


def sign_in(admin):
    session.clear()
    session.permanent = True
    session["admin_id"] = admin["id"]
    session["stamp"] = admin["password_hash"][-16:]


def password_problem(password, repeat):
    if len(password) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters for the password."
    if password != repeat:
        return "The two passwords do not match."
    return None


def create_admin(username, password):
    return db.run("INSERT INTO admins (username, password_hash, created_at) VALUES (?,?,?)",
                  (username, generate_password_hash(password), db.stamp()))


@bp.route("/setup", methods=["GET", "POST"])
def setup():
    """First start only: create the first administrator. There is no default password."""
    if db.one("SELECT 1 FROM admins"):
        return redirect(url_for("auth.login"))
    if request.remote_addr not in ("127.0.0.1", "::1"):
        abort(400, "Create the first account on the computer that runs the program.")
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        problem = "Enter a user name." if not username else password_problem(password, request.form.get("repeat", ""))
        if problem:
            flash(problem, "error")
        else:
            admin_id = create_admin(username, password)
            sign_in(db.one("SELECT * FROM admins WHERE id=?", (admin_id,)))
            return redirect(url_for("dashboard.home"))
    return render_template("setup.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if not db.one("SELECT 1 FROM admins"):
        return redirect(url_for("auth.setup"))
    if g.admin:
        return redirect(url_for("dashboard.home"))
    if request.method == "POST":
        now, address = time.time(), request.remote_addr
        recent = [t for t in _failures.get(address, []) if now - t < LOCK_SECONDS]
        if len(recent) >= MAX_FAILURES:
            flash("Too many failed attempts. Wait 5 minutes and try again.", "error")
            return render_template("login.html"), 429
        admin = db.one("SELECT * FROM admins WHERE username=?", (request.form.get("username", "").strip(),))
        # Always do the same work, so timing does not reveal which user names exist.
        correct = check_password_hash(admin["password_hash"] if admin else _DUMMY_HASH,
                                      request.form.get("password", ""))
        if admin and correct:
            _failures.pop(address, None)
            sign_in(admin)
            db.run("UPDATE admins SET last_login=? WHERE id=?", (db.stamp(), admin["id"]))
            target = request.args.get("next", "")
            safe = target.startswith("/") and not target.startswith("//") and "\\" not in target
            return redirect(target if safe else url_for("dashboard.home"))
        _failures[address] = recent + [now]
        flash("The user name or password is wrong.", "error")
    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
