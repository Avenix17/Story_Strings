import os
import sqlite3
import tempfile
import unittest
from datetime import timedelta

from server.app import create_app


class ServerAuthTests(unittest.TestCase):
    def setUp(self):
        # A real file, because each request opens its own connection
        # (every ":memory:" connection would be a separate empty database).
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = os.path.join(self.tmp.name, "server.db")
        self.client = create_app(self.db_path).test_client()

    def tearDown(self):
        self.tmp.cleanup()

    # Helpers
    def register(self, email="ann@example.com", password="correct horse"):
        return self.client.post("/api/auth/register", json={"email": email, "password": password})

    def login(self, email="ann@example.com", password="correct horse"):
        return self.client.post("/api/auth/login", json={"email": email, "password": password})

    def token(self, email="ann@example.com"):
        self.register(email)
        return self.login(email).get_json()["token"]

    @staticmethod
    def bearer(token):
        return {"Authorization": f"Bearer {token}"}

    # Tests
    def test_health(self):
        r = self.client.get("/api/health")
        self.assertEqual((r.status_code, r.get_json()), (200, {"status": "ok"}))

    def test_register(self):
        r = self.register("Ann@Example.com")
        self.assertEqual(r.status_code, 201)
        user = r.get_json()["user"]
        self.assertEqual(user["email"], "ann@example.com")
        self.assertEqual(set(user), {"user_id", "email"})  # never the password hash

    def test_register_errors(self):
        self.register()
        cases = [
            (self.register("ANN@example.com"), 409, "An account with that email already exists."),
            (self.register("not-an-email"), 400, "Please enter a valid email address."),
            (self.register("b@example.com", "short"), 400,
             "Password must be at least 8 characters."),
            (self.client.post("/api/auth/register", json={"email": "b@example.com"}), 400,
             "Please enter an email and password."),
            (self.client.post("/api/auth/register", data="not json"), 400,
             "Please enter an email and password."),
            (self.client.post("/api/auth/register", json=["a", "b"]), 400,
             "Please enter an email and password."),
        ]
        for r, status, message in cases:
            self.assertEqual((r.status_code, r.get_json()), (status, {"error": message}))

    def test_login_and_me(self):
        self.register()
        r = self.login(" ANN@example.com ")
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body["user"]["email"], "ann@example.com")
        self.assertIn("expires_at", body)

        me = self.client.get("/api/auth/me", headers=self.bearer(body["token"]))
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.get_json()["user"], body["user"])

    def test_bad_login_looks_the_same_for_unknown_email(self):
        self.register()
        wrong = self.login(password="wrong password")
        unknown = self.login(email="nobody@example.com")
        for r in (wrong, unknown):
            self.assertEqual(r.status_code, 401)
            self.assertEqual(r.get_json(), {"error": "Incorrect email or password."})

    def test_protected_routes_need_a_valid_token(self):
        token = self.token()
        for headers in ({}, {"Authorization": token}, {"Authorization": "Basic abc"},
                        self.bearer("made-up"), self.bearer("")):
            r = self.client.get("/api/auth/me", headers=headers)
            self.assertEqual(r.status_code, 401, headers)
            self.assertEqual(r.get_json(), {"error": "You must be logged in."})
            self.assertEqual(r.headers["WWW-Authenticate"], "Bearer")
        r = self.client.get("/api/auth/me", headers={"Authorization": f"bearer  {token} "})
        self.assertEqual(r.status_code, 200)

    def test_logout_ends_only_this_session(self):
        phone = self.token()
        laptop = self.login().get_json()["token"]
        self.assertEqual(self.client.post("/api/auth/logout", headers=self.bearer(phone))
                         .status_code, 204)
        self.assertEqual(self.client.get("/api/auth/me", headers=self.bearer(phone))
                         .status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me", headers=self.bearer(laptop))
                         .status_code, 200)

    def test_logout_all(self):
        phone = self.token()
        laptop = self.login().get_json()["token"]
        bob = self.token("bob@example.com")
        self.assertEqual(self.client.post("/api/auth/logout-all", headers=self.bearer(laptop))
                         .status_code, 204)
        for token, status in ((phone, 401), (laptop, 401), (bob, 200)):
            self.assertEqual(self.client.get("/api/auth/me", headers=self.bearer(token))
                             .status_code, status)

    def test_expired_token_is_rejected(self):
        client = create_app(self.db_path, session_lifetime=timedelta(0)).test_client()
        client.post("/api/auth/register", json={"email": "a@b.co", "password": "correct horse"})
        token = client.post("/api/auth/login",
                            json={"email": "a@b.co", "password": "correct horse"}).get_json()["token"]
        self.assertEqual(client.get("/api/auth/me", headers=self.bearer(token)).status_code, 401)

    def test_accounts_and_sessions_persist_across_restarts(self):
        token = self.token()
        restarted = create_app(self.db_path).test_client()
        self.assertEqual(restarted.get("/api/auth/me", headers=self.bearer(token)).status_code, 200)

    def test_tokens_are_not_stored_in_plain_text(self):
        token = self.token()
        conn = sqlite3.connect(self.db_path)
        try:
            dump = "\n".join(conn.iterdump())
        finally:
            conn.close()
        self.assertNotIn(token, dump)
        self.assertNotIn("correct horse", dump)

    def test_errors_are_json(self):
        r = self.client.get("/api/nope")
        self.assertEqual(r.status_code, 404)
        self.assertIn("error", r.get_json())
        r = self.client.get("/api/auth/login")
        self.assertEqual(r.status_code, 405)
        self.assertIn("error", r.get_json())

    def test_oversized_request_is_rejected(self):
        r = self.client.post("/api/auth/login", data=b"x" * (10 * 1024 * 1024 + 1),
                             content_type="application/json")
        self.assertEqual(r.status_code, 413)
        self.assertIn("error", r.get_json())


if __name__ == "__main__":
    unittest.main()
