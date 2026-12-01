import unittest
from datetime import datetime, timedelta, timezone

from auth.auth import AuthService, InvalidCredentialsError, MAX_PASSWORD_LENGTH, InvalidInputError
from auth.sessions import SessionManager
from data.session_store import SessionStore
from data.user_store import UserStore


class FakeClock:
    def __init__(self):
        self.now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)


class SessionManagerTests(unittest.TestCase):
    def setUp(self):
        self.users = UserStore(":memory:")
        self.store = SessionStore(":memory:")
        self.clock = FakeClock()
        self.sessions = SessionManager(self.store, self.users, timedelta(hours=1), self.clock)
        self.auth = AuthService(self.users)
        self.ann = self.auth.register("ann@example.com", "correct horse")
        self.bob = self.auth.register("bob@example.com", "correct horse")

    def tearDown(self):
        self.users.close()
        self.store.close()

    def test_token_identifies_user_until_it_expires(self):
        token, expires = self.sessions.start(self.ann)
        self.assertEqual(expires, self.clock.now + timedelta(hours=1))
        self.assertEqual(self.sessions.user_for(token).email, "ann@example.com")
        self.clock.advance(minutes=59)
        self.assertIsNotNone(self.sessions.user_for(token))
        self.clock.advance(minutes=1)
        self.assertIsNone(self.sessions.user_for(token))

    def test_unknown_and_empty_tokens(self):
        self.assertIsNone(self.sessions.user_for("not-a-token"))
        self.assertIsNone(self.sessions.user_for(""))
        self.assertIsNone(self.sessions.user_for(None))

    def test_tokens_are_unique_and_only_hashes_are_stored(self):
        t1, _ = self.sessions.start(self.ann)
        t2, _ = self.sessions.start(self.ann)
        self.assertNotEqual(t1, t2)
        stored = [r[0] for r in self.store._conn.execute("SELECT token_hash FROM sessions")]
        self.assertEqual(len(stored), 2)
        self.assertNotIn(t1, stored)
        self.assertNotIn(t2, stored)

    def test_end_only_ends_that_session(self):
        phone, _ = self.sessions.start(self.ann)
        laptop, _ = self.sessions.start(self.ann)
        self.sessions.end(phone)
        self.assertIsNone(self.sessions.user_for(phone))
        self.assertIsNotNone(self.sessions.user_for(laptop))

    def test_end_all_only_affects_that_user(self):
        a1, _ = self.sessions.start(self.ann)
        a2, _ = self.sessions.start(self.ann)
        b, _ = self.sessions.start(self.bob)
        self.sessions.end_all(self.ann.user_id)
        self.assertIsNone(self.sessions.user_for(a1))
        self.assertIsNone(self.sessions.user_for(a2))
        self.assertEqual(self.sessions.user_for(b).email, "bob@example.com")

    def test_deleted_account_cannot_use_old_token(self):
        token, _ = self.sessions.start(self.ann)
        self.users.delete(self.ann.user_id)
        self.assertIsNone(self.sessions.user_for(token))

    def test_purge_expired(self):
        old, _ = self.sessions.start(self.ann)
        self.clock.advance(minutes=30)
        fresh, _ = self.sessions.start(self.bob)
        self.clock.advance(minutes=31)
        self.assertEqual(self.sessions.purge_expired(), 1)
        self.assertIsNotNone(self.sessions.user_for(fresh))


class VerifyCredentialsTests(unittest.TestCase):
    def setUp(self):
        self.users = UserStore(":memory:")
        self.auth = AuthService(self.users)
        self.auth.register("ann@example.com", "correct horse")

    def tearDown(self):
        self.users.close()

    def test_verify_does_not_log_in(self):
        user = self.auth.verify_credentials(" ANN@example.com ", "correct horse")
        self.assertEqual(user.email, "ann@example.com")
        self.assertIsNone(self.auth.current_user())

    def test_failures_share_one_message(self):
        messages = set()
        for email, password in [("ann@example.com", "wrong password"),
                                ("nobody@example.com", "correct horse"),
                                ("ann@example.com", "x" * (MAX_PASSWORD_LENGTH + 1))]:
            with self.assertRaises(InvalidCredentialsError) as ctx:
                self.auth.verify_credentials(email, password)
            messages.add(str(ctx.exception))
        self.assertEqual(messages, {"Incorrect email or password."})

    def test_register_rejects_overlong_password(self):
        with self.assertRaises(InvalidInputError):
            self.auth.register("b@example.com", "x" * (MAX_PASSWORD_LENGTH + 1))
        self.auth.register("c@example.com", "x" * MAX_PASSWORD_LENGTH)


if __name__ == "__main__":
    unittest.main()
