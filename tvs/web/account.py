"""Administrator accounts and passwords."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .. import db
from .auth import create_admin, password_problem, sign_in

bp = Blueprint("account", __name__)


@bp.get("/account")
def home():
    return render_template("account.html", admins=db.rows("SELECT * FROM admins ORDER BY username"))


@bp.post("/account/password")
def password():
    new = request.form.get("password", "")
    if not check_password_hash(g.admin["password_hash"], request.form.get("current", "")):
        flash("The current password is wrong.", "error")
    elif problem := password_problem(new, request.form.get("repeat", "")):
        flash(problem, "error")
    else:
        db.run("UPDATE admins SET password_hash=? WHERE id=?", (generate_password_hash(new), g.admin["id"]))
        sign_in(db.one("SELECT * FROM admins WHERE id=?", (g.admin["id"],)))
        flash("Password changed.", "ok")
    return redirect(url_for("account.home"))


@bp.post("/account/admins")
def add():
    username, new = request.form.get("username", "").strip(), request.form.get("password", "")
    if not username:
        flash("Enter a user name.", "error")
    elif db.one("SELECT 1 FROM admins WHERE username=?", (username,)):
        flash("That user name is already used.", "error")
    elif problem := password_problem(new, request.form.get("repeat", "")):
        flash(problem, "error")
    else:
        create_admin(username, new)
        flash(f"Administrator {username} added.", "ok")
    return redirect(url_for("account.home"))


@bp.post("/account/admins/<int:admin_id>/delete")
def delete(admin_id):
    if admin_id == g.admin["id"]:
        abort(400, "You cannot remove your own account while signed in to it.")
    db.run("DELETE FROM admins WHERE id=?", (admin_id,))
    flash("Administrator removed.", "ok")
    return redirect(url_for("account.home"))
