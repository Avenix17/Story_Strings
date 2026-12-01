import unittest

from auth.auth import (AuthService, EmailTakenError, InvalidCredentialsError,
                       InvalidInputError, hash_password, verify_password)
from data.user_store import UserStore


class AuthServiceTests(unittest.TestCase):
    def setUp(self):
        self.store = UserStore(":memory:")
        self.auth = AuthService(self.store)

    def tearDown(self):
        self.store.close()

    def test_register_and_login(self):
        self.auth.register("Ann@Example.com", "correct horse")
        user = self.auth.login("ann@example.com", "correct horse")
        self.assertEqual(user.email, "ann@example.com")
        self.assertTrue(user.is_online)
        self.assertIs(self.auth.current_user(), user)
        self.assertIsNotNone(self.auth.session_token)

    def test_password_is_not_stored_in_plaintext(self):
        user = self.auth.register("a@b.co", "correct horse")
        self.assertNotIn("correct horse", user.password_hash)
        self.assertNotIn("password_hash", user.to_dict())

    def test_duplicate_email_rejected(self):
        self.auth.register("a@b.co", "correct horse")
        with self.assertRaises(EmailTakenError):
            self.auth.register("A@B.co", "another pass")

    def test_invalid_email_and_short_password(self):
        with self.assertRaises(InvalidInputError):
            self.auth.register("not-an-email", "correct horse")
        with self.assertRaises(InvalidInputError):
            self.auth.register("a@b.co", "short")

    def test_wrong_password_and_unknown_user_same_error(self):
        self.auth.register("a@b.co", "correct horse")
        with self.assertRaises(InvalidCredentialsError) as wrong:
            self.auth.login("a@b.co", "bad password")
        with self.assertRaises(InvalidCredentialsError) as unknown:
            self.auth.login("nobody@b.co", "bad password")
        self.assertEqual(str(wrong.exception), str(unknown.exception))
        self.assertIsNone(self.auth.current_user())

    def test_logout_clears_session(self):
        self.auth.register("a@b.co", "correct horse")
        self.auth.login("a@b.co", "correct horse")
        self.auth.logout()
        self.assertIsNone(self.auth.current_user())
        self.assertIsNone(self.auth.session_token)
        with self.assertRaises(InvalidCredentialsError):
            self.auth.require_user()

    def test_hash_uses_unique_salt_and_verifies(self):
        h1, h2 = hash_password("pw123456"), hash_password("pw123456")
        self.assertNotEqual(h1, h2)
        self.assertTrue(verify_password("pw123456", h1))
        self.assertFalse(verify_password("wrong", h1))
        self.assertFalse(verify_password("pw123456", "garbage"))


if __name__ == "__main__":
    unittest.main()
