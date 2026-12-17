"""Tiny database layer that works with MySQL (production) and SQLite (local dev/tests).

All SQL in the app is written with `?` placeholders. For MySQL they are
translated to `%s`, and every value is always passed as a bound parameter,
never formatted into the query string (prevents SQL injection).
"""
import datetime
import os
import sqlite3

from flask import current_app, g

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _clean(row):
    """Convert a DB row into a plain dict with JSON-friendly values."""
    out = {}
    for key, value in dict(row).items():
        if isinstance(value, (datetime.datetime, datetime.date)):
            value = value.strftime("%Y-%m-%d %H:%M:%S")
        out[key] = value
    return out


class Database:
    def __init__(self, cfg):
        self.backend = cfg["DB_BACKEND"]
        if self.backend == "mysql":
            import pymysql  # imported lazily so SQLite users don't need it
            from pymysql.cursors import DictCursor

            self.conn = pymysql.connect(
                host=cfg["MYSQL_HOST"],
                port=int(cfg["MYSQL_PORT"]),
                user=cfg["MYSQL_USER"],
                password=cfg["MYSQL_PASSWORD"],
                database=cfg["MYSQL_DATABASE"],
                charset="utf8mb4",
                cursorclass=DictCursor,
                autocommit=False,
            )
        else:
            self.conn = sqlite3.connect(cfg["SQLITE_PATH"])
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys = ON")

    def _sql(self, sql):
        return sql.replace("?", "%s") if self.backend == "mysql" else sql

    def query(self, sql, params=(), one=False):
        cur = self.conn.cursor()
        try:
            cur.execute(self._sql(sql), tuple(params))
            rows = [_clean(r) for r in cur.fetchall()]
        finally:
            cur.close()
        if one:
            return rows[0] if rows else None
        return rows

    def execute(self, sql, params=()):
        """Run a write statement, commit, and return the new row id (if any)."""
        cur = self.conn.cursor()
        try:
            cur.execute(self._sql(sql), tuple(params))
            self.conn.commit()
            return cur.lastrowid
        except Exception:
            self.conn.rollback()
            raise
        finally:
            cur.close()

    def run_script(self, script):
        if self.backend == "mysql":
            cur = self.conn.cursor()
            for statement in script.split(";"):
                if statement.strip():
                    cur.execute(statement)
            self.conn.commit()
            cur.close()
        else:
            self.conn.executescript(script)

    def close(self):
        self.conn.close()


def get_db():
    if "db" not in g:
        g.db = Database(current_app.config)
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create tables if they do not exist (safe to run repeatedly)."""
    db = get_db()
    name = "schema_mysql.sql" if db.backend == "mysql" else "schema_sqlite.sql"
    with open(os.path.join(BASE_DIR, name), encoding="utf-8") as fh:
        db.run_script(fh.read())
