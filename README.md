# Bug Tracker & Issue Management System

A full-stack issue tracker built with **Flask**, **MySQL** and **vanilla JavaScript**. It has user authentication, role-based access control, a RESTful JSON API and a relational schema that supports multiple projects and multiple users in one deployment.

## Features
- **Authentication:** registration and login with hashed passwords (Werkzeug), session cookies (HttpOnly, SameSite=Lax) and CSRF tokens on forms. The first account becomes the admin.
- **Role-based access control**

  | Role | Can do |
  |---|---|
  | `admin` | Everything: see all projects, manage user roles, delete any issue |
  | `developer` | Create projects, change status, assignee and priority on issues in their projects |
  | `reporter` | File issues, and edit title, description and priority of their **own** issues only |

- **Full CRUD** for projects, members and issues
- **Multi-project, multi-user:** project membership controls who can see what. Non-members get a 404, so project names don't leak.
- **Dynamic front end** with no framework:
  - Real-time status tabs (open, in progress, resolved)
  - Priority tags
  - Assignee filter and text search
  - Live summary tiles
- **REST API** (see below)
- **Security basics:**
  - Parameterised SQL everywhere
  - Output escaping (the UI never uses `innerHTML` for user text)
  - Strict Content-Security-Policy
  - JSON-only writes on the API

## Quick start (SQLite, no setup)
```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python run.py
# open http://127.0.0.1:5000 and register. The first user is the admin.
```

## Using MySQL
```sql
CREATE DATABASE bugtracker CHARACTER SET utf8mb4;
CREATE USER 'bugtracker'@'localhost' IDENTIFIED BY 'choose-a-strong-password';
GRANT ALL PRIVILEGES ON bugtracker.* TO 'bugtracker'@'localhost';
```
```bash
export DB_BACKEND=mysql
export MYSQL_USER=bugtracker MYSQL_PASSWORD='choose-a-strong-password' MYSQL_DATABASE=bugtracker
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
flask --app run init-db     # creates the tables from app/schema_mysql.sql
python run.py
```
Optional variables: `MYSQL_HOST`, `MYSQL_PORT`, `SESSION_COOKIE_SECURE=1` (when served over HTTPS).

## Database schema
```
users ──< projects (owner_id)
users >──< projects        via project_members
projects ──< issues        (ON DELETE CASCADE)
users ──< issues           as reporter_id and assignee_id
```
See `app/schema_mysql.sql` and `app/schema_sqlite.sql`.

## REST API
All endpoints need a logged-in session. Write requests must send `Content-Type: application/json`.

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/me` | Current user |
| GET / POST | `/api/projects` | List your projects / create one (admin, developer) |
| GET / POST | `/api/projects/<id>/members` | List / add a member (admin or project owner) |
| GET | `/api/projects/<id>/stats` | Counts by status and priority |
| GET / POST | `/api/projects/<id>/issues` | List with filters / create |
| GET / PATCH / DELETE | `/api/issues/<id>` | Read / update / delete |
| GET | `/api/users` | List users (admin) |
| PATCH | `/api/users/<id>` | Change a user's role (admin) |

**Issue filters:** `?status=open|in_progress|resolved&priority=low|medium|high|critical&assignee=me|unassigned|<user id>&q=text`

Example:
```bash
curl -b cookies.txt -H 'Content-Type: application/json' \
  -d '{"title":"Login fails on Safari","priority":"high"}' \
  http://127.0.0.1:5000/api/projects/1/issues
```

## Tests
```bash
python -m unittest discover -s tests -v
```
The suite covers authentication, CSRF, role permissions, project isolation, validation, filtering and SQL-injection attempts.

## Project structure
```
bug-tracker/
├── app/
│   ├── __init__.py          # app factory, config, security headers
│   ├── auth.py              # register / login / logout, CSRF
│   ├── api.py               # REST API and permission rules
│   ├── db.py                # MySQL / SQLite adapter
│   ├── schema_mysql.sql
│   ├── schema_sqlite.sql
│   ├── templates/
│   └── static/              # app.js, style.css
├── tests/test_api.py
├── run.py
└── requirements.txt
```

## Ideas for next steps
- Comments on issues and an activity history
- Login rate limiting
- Pagination for large projects
- Docker Compose file with MySQL
