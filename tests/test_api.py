import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402


class BugTrackerTests(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.app = create_app({"TESTING": True, "SQLITE_PATH": self.db_path, "DB_BACKEND": "sqlite"})
        self.clients = {}

    def tearDown(self):
        os.remove(self.db_path)

    # -- helpers
    def client_for(self, username):
        """Register (if needed) and log in a user; returns a test client with its own cookie jar."""
        if username in self.clients:
            return self.clients[username]
        c = self.app.test_client()
        token = self._csrf(c, "/register")
        c.post("/register", data={"username": username, "email": f"{username}@example.com",
                                  "password": "password123", "csrf_token": token})
        token = self._csrf(c, "/login")
        resp = c.post("/login", data={"username": username, "password": "password123", "csrf_token": token})
        self.assertEqual(resp.status_code, 302)
        self.clients[username] = c
        return c

    def _csrf(self, client, path):
        html = client.get(path).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def setup_team(self):
        admin = self.client_for("alice")      # first user -> admin
        self.client_for("bob")                # reporter
        self.client_for("carol")              # reporter
        users = {u["username"]: u["id"] for u in admin.get("/api/users").get_json()}
        admin.patch(f"/api/users/{users['carol']}", json={"role": "developer"})
        pid = admin.post("/api/projects", json={"name": "Website", "description": "Main site"}).get_json()["id"]
        admin.post(f"/api/projects/{pid}/members", json={"username": "bob"})
        admin.post(f"/api/projects/{pid}/members", json={"username": "carol"})
        return admin, pid, users

    # -- tests
    def test_first_user_is_admin_others_are_reporters(self):
        self.assertEqual(self.client_for("alice").get("/api/me").get_json()["role"], "admin")
        self.assertEqual(self.client_for("bob").get("/api/me").get_json()["role"], "reporter")

    def test_requires_login(self):
        c = self.app.test_client()
        self.assertEqual(c.get("/api/projects").status_code, 401)
        self.assertEqual(c.get("/").status_code, 302)

    def test_register_rejects_bad_input(self):
        c = self.app.test_client()
        token = self._csrf(c, "/register")
        r = c.post("/register", data={"username": "x", "email": "bad", "password": "short", "csrf_token": token})
        self.assertEqual(r.status_code, 200)  # form shown again with an error

    def test_csrf_required_on_forms(self):
        c = self.app.test_client()
        self.assertEqual(c.post("/login", data={"username": "a", "password": "b"}).status_code, 400)

    def test_api_requires_json_content_type(self):
        admin = self.client_for("alice")
        r = admin.post("/api/projects", data="name=x", content_type="application/x-www-form-urlencoded")
        self.assertEqual(r.status_code, 415)

    def test_issue_crud_and_filters(self):
        admin, pid, users = self.setup_team()
        bob = self.client_for("bob")

        r = bob.post(f"/api/projects/{pid}/issues", json={"title": "Login button broken", "priority": "high"})
        self.assertEqual(r.status_code, 201)
        iid = r.get_json()["id"]
        bob.post(f"/api/projects/{pid}/issues", json={"title": "Typo on footer", "description": "teh", "priority": "low"})

        self.assertEqual(len(bob.get(f"/api/projects/{pid}/issues").get_json()), 2)
        self.assertEqual(len(bob.get(f"/api/projects/{pid}/issues?priority=high").get_json()), 1)
        self.assertEqual(len(bob.get(f"/api/projects/{pid}/issues?q=typo").get_json()), 1)
        self.assertEqual(len(bob.get(f"/api/projects/{pid}/issues?q=100%25").get_json()), 0)  # % is escaped
        self.assertEqual(bob.get(f"/api/projects/{pid}/issues?status=bogus").status_code, 400)

        # Sorted by priority: high first
        self.assertEqual(bob.get(f"/api/projects/{pid}/issues").get_json()[0]["id"], iid)

        carol = self.client_for("carol")  # developer
        r = carol.patch(f"/api/issues/{iid}", json={"status": "in_progress", "assignee_id": users["carol"]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["status"], "in_progress")
        self.assertEqual(len(carol.get(f"/api/projects/{pid}/issues?assignee=me").get_json()), 1)

        stats = carol.get(f"/api/projects/{pid}/stats").get_json()
        self.assertEqual(stats["by_status"]["in_progress"], 1)
        self.assertEqual(stats["by_status"]["open"], 1)

    def test_reporter_cannot_change_workflow_fields(self):
        admin, pid, users = self.setup_team()
        bob = self.client_for("bob")
        iid = bob.post(f"/api/projects/{pid}/issues", json={"title": "Bug"}).get_json()["id"]
        self.assertEqual(bob.patch(f"/api/issues/{iid}", json={"status": "resolved"}).status_code, 403)
        self.assertEqual(bob.patch(f"/api/issues/{iid}", json={"title": "Better title"}).status_code, 200)

    def test_reporter_cannot_edit_someone_elses_issue(self):
        admin, pid, users = self.setup_team()
        iid = admin.post(f"/api/projects/{pid}/issues", json={"title": "Admin issue"}).get_json()["id"]
        bob = self.client_for("bob")
        self.assertEqual(bob.patch(f"/api/issues/{iid}", json={"title": "hijack"}).status_code, 403)
        self.assertEqual(bob.delete(f"/api/issues/{iid}").status_code, 403)

    def test_non_members_cannot_see_project(self):
        admin = self.client_for("alice")
        pid = admin.post("/api/projects", json={"name": "Secret"}).get_json()["id"]
        dave = self.client_for("dave")
        self.assertEqual(dave.get(f"/api/projects/{pid}/issues").status_code, 404)
        self.assertEqual(dave.get("/api/projects").get_json(), [])

    def test_assignee_must_be_project_member(self):
        admin, pid, users = self.setup_team()
        dave = self.client_for("dave")
        iid = admin.post(f"/api/projects/{pid}/issues", json={"title": "x"}).get_json()["id"]
        r = admin.patch(f"/api/issues/{iid}", json={"assignee_id": dave.get("/api/me").get_json()["id"]})
        self.assertEqual(r.status_code, 400)

    def test_delete_and_validation(self):
        admin, pid, _ = self.setup_team()
        bob = self.client_for("bob")
        self.assertEqual(bob.post(f"/api/projects/{pid}/issues", json={"title": ""}).status_code, 400)
        self.assertEqual(bob.post(f"/api/projects/{pid}/issues", json={"title": "t" * 121}).status_code, 400)
        self.assertEqual(bob.post(f"/api/projects/{pid}/issues", json={"title": "ok", "priority": "urgent"}).status_code, 400)
        iid = bob.post(f"/api/projects/{pid}/issues", json={"title": "mine"}).get_json()["id"]
        self.assertEqual(bob.delete(f"/api/issues/{iid}").status_code, 204)
        self.assertEqual(bob.get(f"/api/issues/{iid}").status_code, 404)

    def test_sql_injection_attempts_are_inert(self):
        admin, pid, _ = self.setup_team()
        r = admin.get(f"/api/projects/{pid}/issues", query_string={"q": "' OR 1=1 --"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json(), [])

    def test_admin_user_management(self):
        admin = self.client_for("alice")
        bob = self.client_for("bob")
        self.assertEqual(bob.get("/api/users").status_code, 403)
        bob_id = bob.get("/api/me").get_json()["id"]
        self.assertEqual(admin.patch(f"/api/users/{bob_id}", json={"role": "developer"}).get_json()["role"], "developer")
        me_id = admin.get("/api/me").get_json()["id"]
        self.assertEqual(admin.patch(f"/api/users/{me_id}", json={"role": "reporter"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
