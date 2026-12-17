import os
import secrets

from flask import Flask

from .db import close_db, get_db, init_db


def create_app(test_config=None):
    app = Flask(__name__)

    secret = os.environ.get("SECRET_KEY")
    if not secret:
        # Fine for local development. Set SECRET_KEY in production so sessions
        # survive restarts and work across several worker processes.
        secret = secrets.token_hex(32)

    app.config.update(
        SECRET_KEY=secret,
        DB_BACKEND=os.environ.get("DB_BACKEND", "sqlite"),  # "sqlite" or "mysql"
        SQLITE_PATH=os.environ.get("SQLITE_PATH", os.path.join(app.instance_path, "bugtracker.db")),
        MYSQL_HOST=os.environ.get("MYSQL_HOST", "127.0.0.1"),
        MYSQL_PORT=os.environ.get("MYSQL_PORT", "3306"),
        MYSQL_USER=os.environ.get("MYSQL_USER", "bugtracker"),
        MYSQL_PASSWORD=os.environ.get("MYSQL_PASSWORD", ""),
        MYSQL_DATABASE=os.environ.get("MYSQL_DATABASE", "bugtracker"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    app.teardown_appcontext(close_db)

    from . import api, auth

    app.register_blueprint(auth.bp)
    app.register_blueprint(api.bp)

    @app.cli.command("init-db")
    def init_db_command():
        """Create the database tables."""
        init_db()
        print("Database initialised.")

    # SQLite needs no setup, so create tables automatically for a smooth first run.
    if app.config["DB_BACKEND"] == "sqlite":
        with app.app_context():
            init_db()

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self'; script-src 'self'; frame-ancestors 'none'",
        )
        return resp

    return app
