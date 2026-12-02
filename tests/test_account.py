import unittest

from auth.auth import EmailTakenError, InvalidCredentialsError, InvalidInputError

from tests.support import Network


class CloudAccountTests(unittest.TestCase):
    def setUp(self):
        self.net = Network()
        self.addCleanup(self.net.close)

    def device(self, name):
        d = self.net.device(name)
        self.addCleanup(d.close)
        return d

    def test_registering_creates_a_cloud_account_with_the_same_id_on_every_device(self):
        a = self.device("a")
        user = a.register()
        self.assertTrue(a.account.online)
        b = self.device("b")
        self.assertEqual(b.login().user_id, user.user_id)
        self.assertEqual(b.users.get_by_email("ann@example.com").user_id, user.user_id)

    def test_login_works_offline_after_an_online_login(self):
        a = self.device("a")
        a.register()
        a.account.logout()
        self.net.up = False
        user = a.login()
        self.assertFalse(a.account.online)
        self.assertEqual(user.email, "ann@example.com")
        with self.assertRaises(InvalidCredentialsError):
            a.account.login("ann@example.com", "wrong password")

    def test_offline_login_for_an_unknown_account_fails(self):
        self.net.up = False
        with self.assertRaises(InvalidCredentialsError):
            self.device("a").login()

    def test_wrong_password_online(self):
        self.device("a").register()
        b = self.device("b")
        with self.assertRaises(InvalidCredentialsError):
            b.account.login("ann@example.com", "wrong password")
        self.assertIsNone(b.auth.current_user())
        self.assertIsNone(b.users.get_by_email("ann@example.com"))

    def test_server_validation_messages_reach_the_user(self):
        a = self.device("a")
        a.register()
        with self.assertRaises(EmailTakenError):
            self.device("b").register()
        with self.assertRaises(InvalidInputError):
            self.device("c").account.register("c@example.com", "short")
        with self.assertRaises(InvalidInputError):
            self.device("d").account.register("not-an-email", "correct horse")

    def test_an_account_made_offline_moves_to_the_cloud_at_the_next_online_login(self):
        a = self.device("a")
        self.net.up = False
        local_user = a.register()                       # local only
        sid = a.editor.create_storyboard("Written offline").storyboard_id
        a.account.logout()

        self.net.up = True
        user = a.login()                                # now the cloud account is created
        self.assertTrue(a.account.online)
        self.assertNotEqual(user.user_id, local_user.user_id)        # takes the cloud's ID
        self.assertEqual(a.editor.open_storyboard(sid).owner_id, user.user_id)  # storyboard moved too
        self.assertEqual(a.sync.sync_now().pushed, [sid])

        b = self.device("b")
        b.login()
        self.assertEqual(b.sync.sync_now().pulled, [sid])

    def test_changes_queued_under_the_old_local_id_follow_the_account(self):
        a = self.device("a")
        self.net.up = False
        a.register()
        a.editor.create_storyboard("Queued offline")
        self.assertEqual(a.sync.pending_count(), 1)
        a.account.logout()
        self.net.up = True
        a.login()
        self.assertEqual(a.sync.pending_count(), 1)

    def test_an_offline_account_cannot_claim_an_email_the_cloud_already_has(self):
        self.device("a").register("ann@example.com", "correct horse")      # cloud account
        b = self.device("b")
        self.net.up = False
        b.register("ann@example.com", "a different password")              # local only
        b.account.logout()
        self.net.up = True
        with self.assertRaises(InvalidCredentialsError) as caught:
            b.login("ann@example.com", "a different password")
        self.assertIn("different password", str(caught.exception))
        self.assertIsNone(b.auth.current_user())

    def test_sync_can_sign_in_again_after_going_online(self):
        a = self.device("a")
        a.register()
        a.account.logout()
        self.net.up = False
        a.login()                                       # offline: no token
        sid = a.editor.create_storyboard("Offline").storyboard_id
        self.assertIsNone(a.cloud.token)
        self.net.up = True
        self.assertEqual(a.sync.sync_now().pushed, [sid])   # ensure_token logs in with the session password
        self.assertIsNotNone(a.cloud.token)


if __name__ == "__main__":
    unittest.main()
