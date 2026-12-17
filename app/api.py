"""REST API (JSON). Authenticated with the same session cookie as the web pages.

Roles
  admin      - everything, including managing users and seeing every project
  developer  - create projects, change status/assignee/priority on any issue in their projects
  reporter   - file issues; edit title/description/priority of their own issues only
"""
import functools

from flask import Blueprint, g, jsonify, request

from .db import get_db

bp = Blueprint("api", __name__, url_prefix="/api")

STATUSES = ("open", "in_progress", "resolved")
PRIORITIES = ("low", "medium", "high", "critical")
ROLES = ("admin", "developer", "reporter")

PRIORITY_ORDER = "CASE i.priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END"

ISSUE_SELECT = """
    SELECT i.id, i.project_id, i.title, i.description, i.status, i.priority,
           i.reporter_id, r.username AS reporter_name,
           i.assignee_id, a.username AS assignee_name,
           i.created_at, i.updated_at
    FROM issues i
    JOIN users r ON r.id = i.reporter_id
    LEFT JOIN users a ON a.id = i.assignee_id
"""


# ---------------------------------------------------------------- helpers
def error(message, status):
    return jsonify({"error": message}), status


@bp.before_request
def require_json_for_writes():
    # Browsers cannot send application/json cross-site without a CORS preflight,
    # so requiring it blocks classic CSRF form posts against the API.
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.content_length:
        if not request.is_json:
            return error("Content-Type must be application/json", 415)


def api_login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return error("Authentication required", 401)
        return view(*args, **kwargs)
    return wrapped


def role_required(*roles):
    def decorator(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            if g.user["role"] not in roles:
                return error("You do not have permission to do that", 403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def project_or_error(pid):
    """Return (project, None) if the user may access it, else (None, response)."""
    db = get_db()
    project = db.query("SELECT * FROM projects WHERE id = ?", (pid,), one=True)
    if project is None:
        return None, error("Project not found", 404)
    if g.user["role"] != "admin":
        member = db.query(
            "SELECT 1 AS x FROM project_members WHERE project_id = ? AND user_id = ?",
            (pid, g.user["id"]), one=True,
        )
        if member is None:
            # 404 rather than 403 so outsiders cannot discover which projects exist
            return None, error("Project not found", 404)
    return project, None


def issue_or_error(iid):
    db = get_db()
    issue = db.query(ISSUE_SELECT + " WHERE i.id = ?", (iid,), one=True)
    if issue is None:
        return None, error("Issue not found", 404)
    _, err = project_or_error(issue["project_id"])
    if err:
        return None, error("Issue not found", 404)
    return issue, None


def clean_text(value, field, max_len, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        return None, f"{field} must be text"
    value = value.strip()
    if required and not value:
        return None, f"{field} is required"
    if len(value) > max_len:
        return None, f"{field} must be at most {max_len} characters"
    return value, None


def is_member(pid, user_id):
    return get_db().query(
        "SELECT 1 AS x FROM project_members WHERE project_id = ? AND user_id = ?",
        (pid, user_id), one=True,
    ) is not None


# ---------------------------------------------------------------- session info
@bp.route("/me")
@api_login_required
def me():
    return jsonify(g.user)


# ---------------------------------------------------------------- projects
@bp.route("/projects")
@api_login_required
def list_projects():
    sql = """
        SELECT p.id, p.name, p.description, p.owner_id, u.username AS owner_name,
               (SELECT COUNT(*) FROM issues i WHERE i.project_id = p.id AND i.status != 'resolved') AS open_issues,
               (SELECT COUNT(*) FROM issues i WHERE i.project_id = p.id) AS total_issues
        FROM projects p JOIN users u ON u.id = p.owner_id
    """
    params = ()
    if g.user["role"] != "admin":
        sql += " WHERE p.id IN (SELECT project_id FROM project_members WHERE user_id = ?)"
        params = (g.user["id"],)
    sql += " ORDER BY p.name"
    return jsonify(get_db().query(sql, params))


@bp.route("/projects", methods=("POST",))
@api_login_required
@role_required("admin", "developer")
def create_project():
    data = body()
    name, err = clean_text(data.get("name"), "name", 80, required=True)
    if err:
        return error(err, 400)
    description, err = clean_text(data.get("description"), "description", 1000)
    if err:
        return error(err, 400)

    db = get_db()
    if db.query("SELECT 1 AS x FROM projects WHERE name = ?", (name,), one=True):
        return error("A project with that name already exists", 409)
    pid = db.execute(
        "INSERT INTO projects (name, description, owner_id) VALUES (?, ?, ?)",
        (name, description, g.user["id"]),
    )
    db.execute("INSERT INTO project_members (project_id, user_id) VALUES (?, ?)", (pid, g.user["id"]))
    return jsonify(db.query("SELECT * FROM projects WHERE id = ?", (pid,), one=True)), 201


@bp.route("/projects/<int:pid>/members")
@api_login_required
def list_members(pid):
    _, err = project_or_error(pid)
    if err:
        return err
    return jsonify(get_db().query(
        """SELECT u.id, u.username, u.role FROM project_members m
           JOIN users u ON u.id = m.user_id WHERE m.project_id = ? ORDER BY u.username""",
        (pid,),
    ))


@bp.route("/projects/<int:pid>/members", methods=("POST",))
@api_login_required
def add_member(pid):
    project, err = project_or_error(pid)
    if err:
        return err
    if g.user["role"] != "admin" and project["owner_id"] != g.user["id"]:
        return error("Only the project owner or an admin can add members", 403)
    username, err = clean_text(body().get("username"), "username", 30, required=True)
    if err:
        return error(err, 400)
    db = get_db()
    user = db.query("SELECT id, username, role FROM users WHERE username = ?", (username,), one=True)
    if user is None:
        return error("No user with that username", 404)
    if is_member(pid, user["id"]):
        return error("That user is already a member", 409)
    db.execute("INSERT INTO project_members (project_id, user_id) VALUES (?, ?)", (pid, user["id"]))
    return jsonify(user), 201


@bp.route("/projects/<int:pid>/stats")
@api_login_required
def project_stats(pid):
    _, err = project_or_error(pid)
    if err:
        return err
    db = get_db()
    by_status = {s: 0 for s in STATUSES}
    by_priority = {p: 0 for p in PRIORITIES}
    for row in db.query("SELECT status, COUNT(*) AS n FROM issues WHERE project_id = ? GROUP BY status", (pid,)):
        by_status[row["status"]] = row["n"]
    for row in db.query(
        "SELECT priority, COUNT(*) AS n FROM issues WHERE project_id = ? AND status != 'resolved' GROUP BY priority", (pid,)
    ):
        by_priority[row["priority"]] = row["n"]
    return jsonify({"by_status": by_status, "open_by_priority": by_priority})


# ---------------------------------------------------------------- issues
@bp.route("/projects/<int:pid>/issues")
@api_login_required
def list_issues(pid):
    _, err = project_or_error(pid)
    if err:
        return err

    where, params = ["i.project_id = ?"], [pid]

    status = request.args.get("status")
    if status:
        if status not in STATUSES:
            return error("Invalid status filter", 400)
        where.append("i.status = ?")
        params.append(status)

    priority = request.args.get("priority")
    if priority:
        if priority not in PRIORITIES:
            return error("Invalid priority filter", 400)
        where.append("i.priority = ?")
        params.append(priority)

    assignee = request.args.get("assignee")
    if assignee == "me":
        where.append("i.assignee_id = ?")
        params.append(g.user["id"])
    elif assignee == "unassigned":
        where.append("i.assignee_id IS NULL")
    elif assignee:
        if not assignee.isdigit():
            return error("Invalid assignee filter", 400)
        where.append("i.assignee_id = ?")
        params.append(int(assignee))

    q = (request.args.get("q") or "").strip()
    if q:
        # "!" as the escape character behaves the same in SQLite and MySQL (a backslash does not)
        like = "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        where.append("(i.title LIKE ? ESCAPE '!' OR i.description LIKE ? ESCAPE '!')")
        params += [like, like]

    sql = ISSUE_SELECT + " WHERE " + " AND ".join(where) + f" ORDER BY {PRIORITY_ORDER}, i.updated_at DESC, i.id DESC"
    return jsonify(get_db().query(sql, params))


@bp.route("/projects/<int:pid>/issues", methods=("POST",))
@api_login_required
def create_issue(pid):
    _, err = project_or_error(pid)
    if err:
        return err
    data = body()
    title, err = clean_text(data.get("title"), "title", 120, required=True)
    if err:
        return error(err, 400)
    description, err = clean_text(data.get("description"), "description", 5000)
    if err:
        return error(err, 400)
    priority = data.get("priority", "medium")
    if priority not in PRIORITIES:
        return error("Invalid priority", 400)

    db = get_db()
    iid = db.execute(
        "INSERT INTO issues (project_id, title, description, priority, reporter_id) VALUES (?, ?, ?, ?, ?)",
        (pid, title, description, priority, g.user["id"]),
    )
    return jsonify(db.query(ISSUE_SELECT + " WHERE i.id = ?", (iid,), one=True)), 201


@bp.route("/issues/<int:iid>")
@api_login_required
def get_issue(iid):
    issue, err = issue_or_error(iid)
    return err if err else jsonify(issue)


@bp.route("/issues/<int:iid>", methods=("PATCH",))
@api_login_required
def update_issue(iid):
    issue, err = issue_or_error(iid)
    if err:
        return err
    data = body()
    if not data:
        return error("No changes supplied", 400)

    privileged = g.user["role"] in ("admin", "developer")
    is_owner = issue["reporter_id"] == g.user["id"]
    # Reporters may only touch their own issue's content, not its workflow fields.
    allowed = {"title", "description", "priority", "status", "assignee_id"} if privileged \
        else ({"title", "description", "priority"} if is_owner else set())
    unknown = set(data) - {"title", "description", "priority", "status", "assignee_id"}
    if unknown:
        return error("Unknown field(s): " + ", ".join(sorted(unknown)), 400)
    denied = set(data) - allowed
    if denied:
        return error("You are not allowed to change: " + ", ".join(sorted(denied)), 403)

    updates = {}
    if "title" in data:
        updates["title"], err = clean_text(data["title"], "title", 120, required=True)
        if err:
            return error(err, 400)
    if "description" in data:
        updates["description"], err = clean_text(data["description"], "description", 5000)
        if err:
            return error(err, 400)
    if "priority" in data:
        if data["priority"] not in PRIORITIES:
            return error("Invalid priority", 400)
        updates["priority"] = data["priority"]
    if "status" in data:
        if data["status"] not in STATUSES:
            return error("Invalid status", 400)
        updates["status"] = data["status"]
    if "assignee_id" in data:
        aid = data["assignee_id"]
        if aid is not None:
            if not isinstance(aid, int) or isinstance(aid, bool):
                return error("assignee_id must be a user id or null", 400)
            if not is_member(issue["project_id"], aid):
                return error("Assignee must be a member of the project", 400)
        updates["assignee_id"] = aid

    assignments = ", ".join(f"{col} = ?" for col in updates)  # column names come from the fixed set above
    db = get_db()
    db.execute(
        f"UPDATE issues SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        list(updates.values()) + [iid],
    )
    return jsonify(db.query(ISSUE_SELECT + " WHERE i.id = ?", (iid,), one=True))


@bp.route("/issues/<int:iid>", methods=("DELETE",))
@api_login_required
def delete_issue(iid):
    issue, err = issue_or_error(iid)
    if err:
        return err
    if g.user["role"] != "admin" and issue["reporter_id"] != g.user["id"]:
        return error("Only an admin or the reporter can delete an issue", 403)
    get_db().execute("DELETE FROM issues WHERE id = ?", (iid,))
    return "", 204


# ---------------------------------------------------------------- user admin
@bp.route("/users")
@api_login_required
@role_required("admin")
def list_users():
    return jsonify(get_db().query("SELECT id, username, email, role, created_at FROM users ORDER BY username"))


@bp.route("/users/<int:uid>", methods=("PATCH",))
@api_login_required
@role_required("admin")
def update_user(uid):
    role = body().get("role")
    if role not in ROLES:
        return error("Invalid role", 400)
    if uid == g.user["id"]:
        return error("You cannot change your own role", 400)
    db = get_db()
    if db.query("SELECT 1 AS x FROM users WHERE id = ?", (uid,), one=True) is None:
        return error("User not found", 404)
    db.execute("UPDATE users SET role = ? WHERE id = ?", (role, uid))
    return jsonify(db.query("SELECT id, username, email, role FROM users WHERE id = ?", (uid,), one=True))
