import functools
import re
import secrets

from flask import (Blueprint, abort, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db

bp = Blueprint("auth", __name__)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@bp.before_app_request
def load_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = get_db().query(
            "SELECT id, username, email, role FROM users WHERE id = ?", (user_id,), one=True
        )
        if g.user is None:  # account deleted while logged in
            session.clear()


def login_required(view):
    """For HTML pages: redirect to the login page."""
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)
    return wrapped


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def check_csrf():
    sent = request.form.get("csrf_token", "")
    expected = session.get("csrf", "")
    if not expected or not secrets.compare_digest(sent, expected):
        abort(400, "Invalid CSRF token")


@bp.app_context_processor
def inject_csrf():
    return {"csrf_token": csrf_token}


@bp.route("/")
@login_required
def index():
    return render_template("dashboard.html")


@bp.route("/register", methods=("GET", "POST"))
def register():
    if request.method == "POST":
        check_csrf()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        db = get_db()

        error = None
        if not USERNAME_RE.match(username):
            error = "Username must be 3-30 characters: letters, numbers, dot, dash or underscore."
        elif not EMAIL_RE.match(email) or len(email) > 120:
            error = "Please enter a valid email address."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."
        elif db.query("SELECT 1 AS x FROM users WHERE username = ? OR email = ?", (username, email), one=True):
            error = "That username or email is already registered."

        if error is None:
            # The very first account becomes the admin; everyone else starts as a reporter.
            first = db.query("SELECT COUNT(*) AS n FROM users", one=True)["n"] == 0
            role = "admin" if first else "reporter"
            db.execute(
                "INSERT INTO users (username, email, password_hash, role) VALUES (?, ?, ?, ?)",
                (username, email, generate_password_hash(password), role),
            )
            flash("Account created. Please log in.", "ok")
            return redirect(url_for("auth.login"))
        flash(error, "error")
    return render_template("register.html")


@bp.route("/login", methods=("GET", "POST"))
def login():
    if request.method == "POST":
        check_csrf()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().query("SELECT * FROM users WHERE username = ?", (username,), one=True)
        # Same message for "no such user" and "wrong password" to avoid user enumeration.
        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Incorrect username or password.", "error")
        else:
            session.clear()  # new session on login prevents session fixation
            session["user_id"] = user["id"]
            return redirect(url_for("auth.index"))
    return render_template("login.html")


@bp.route("/logout", methods=("POST",))
def logout():
    check_csrf()
    session.clear()
    return redirect(url_for("auth.login"))
