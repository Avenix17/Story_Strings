"""End-to-end sync: several devices, each with its own local database, share one server."""
import unittest
from datetime import timedelta

from models import ElementType, Storyboard
from models.utils import now
from sync.cloud_client import CloudClient
from sync.sync_manager import SyncManager, SyncResult

from tests.support import Network, later


class SyncTestCase(unittest.TestCase):
    def setUp(self):
        self.net = Network()
        self.addCleanup(self.net.close)
        self.devices = []

    def device(self, name):
        d = self.net.device(name)
        self.devices.append(d)
        self.addCleanup(d.close)
        return d

    def make_board(self, device, title="Novel"):
        board = device.editor.create_storyboard(title)
        hero = device.editor.add_element(board.storyboard_id, "Hero", ElementType.CHARACTER, "brave")
        town = device.editor.add_element(board.storyboard_id, "Town", "setting")
        device.editor.move_element(board.storyboard_id, hero.element_id, 40, 60)
        device.editor.link_elements(board.storyboard_id, hero.element_id, town.element_id, "lives in")
        return board.storyboard_id


class TwoDeviceTests(SyncTestCase):
    def setUp(self):
        super().setUp()
        self.laptop = self.device("laptop")
        self.laptop.register()
        self.desktop = self.device("desktop")
        self.desktop.login()          # the same account, on a second device

    def test_a_new_storyboard_reaches_the_other_device(self):
        sid = self.make_board(self.laptop)
        result = self.laptop.sync.sync_now()
        self.assertTrue(result.ok)
        self.assertEqual((result.pushed, result.pending), ([sid], 0))
        self.assertEqual(self.laptop.sync.sync_status, "synced")

        result = self.desktop.sync.sync_now()
        self.assertEqual(result.pulled, [sid])
        copy = self.desktop.editor.open_storyboard(sid)
        self.assertEqual([e.title for e in copy.elements.values()], ["Hero", "Town"])
        hero = next(iter(copy.elements.values()))
        self.assertEqual((hero.x, hero.y, hero.description), (40, 60, "brave"))
        self.assertEqual([l.relationship for l in copy.links], ["lives in"])
        self.assertEqual(copy.owner_id, self.laptop.auth.current_user().user_id)

    def test_pulling_does_not_queue_the_download_again(self):
        self.make_board(self.laptop)
        self.laptop.sync.sync_now()
        self.desktop.sync.sync_now()
        self.assertEqual(self.desktop.sync.pending_count(), 0)
        again = self.desktop.sync.sync_now()
        self.assertEqual((again.pushed, again.pulled), ([], []))

    def test_edits_flow_both_ways(self):
        sid = self.make_board(self.laptop)
        self.laptop.sync.sync_now()
        self.desktop.sync.sync_now()

        self.desktop.editor.rename_storyboard(sid, "Renamed on desktop")
        self.desktop.editor.add_element(sid, "Dragon", "mythology")
        self.assertEqual(self.desktop.sync.pending_count(), 1)       # one storyboard, however many edits
        self.desktop.sync.sync_now()

        result = self.laptop.sync.sync_now()
        self.assertEqual(result.pulled, [sid])
        board = self.laptop.editor.open_storyboard(sid)
        self.assertEqual(board.title, "Renamed on desktop")
        self.assertEqual(len(board.elements), 3)

    def test_deleting_removes_it_everywhere(self):
        sid = self.make_board(self.laptop)
        self.laptop.sync.sync_now()
        self.desktop.sync.sync_now()

        self.laptop.editor.delete_storyboard(sid)
        self.laptop.sync.sync_now()
        result = self.desktop.sync.sync_now()
        self.assertEqual(result.deleted, [sid])
        self.assertEqual(self.desktop.editor.list_storyboards(), [])

        # ...and a device that syncs for the first time afterwards never sees it.
        third = self.device("third")
        third.login()
        third.sync.sync_now()
        self.assertEqual(third.editor.list_storyboards(), [])

    def test_a_delete_made_offline_is_sent_later(self):
        sid = self.make_board(self.laptop)
        self.laptop.sync.sync_now()
        self.desktop.sync.sync_now()
        self.net.up = False
        self.desktop.editor.delete_storyboard(sid)
        self.assertEqual(self.desktop.sync.sync_now().error, "offline")
        self.net.up = True
        self.desktop.sync.sync_now()
        self.laptop.sync.sync_now()
        self.assertEqual(self.laptop.editor.list_storyboards(), [])


class OfflineTests(SyncTestCase):
    def test_offline_edits_are_kept_and_sent_when_the_connection_returns(self):
        d = self.device("laptop")
        d.register()
        self.net.up = False
        sid = self.make_board(d)

        result = d.sync.sync_now()
        self.assertEqual((result.ok, result.error, result.pending), (False, "offline", 1))
        self.assertEqual(d.sync.sync_status, "offline")
        self.assertEqual(len(d.editor.open_storyboard(sid).elements), 2)   # still usable

        self.net.up = True
        result = d.sync.sync_now()
        self.assertEqual((result.ok, result.pushed, result.pending), (True, [sid], 0))
        other = self.device("other")
        other.login()
        self.assertEqual(other.sync.sync_now().pulled, [sid])

    def test_queued_changes_survive_closing_the_app(self):
        d = self.device("laptop")
        d.register()
        self.net.up = False
        sid = self.make_board(d)
        d.sync.close()

        again = self.net.device("laptop")        # the app is started again, same database
        self.addCleanup(again.close)
        self.net.up = True
        again.login()
        self.assertEqual(again.sync.pending_count(), 1)
        self.assertEqual(again.sync.sync_now().pushed, [sid])

    def test_background_sync_reports_through_poll(self):
        d = self.device("laptop")
        d.register()
        self.make_board(d)
        self.assertEqual(d.sync.sync_status, "pending")
        self.assertTrue(d.sync.sync_in_background())
        d.sync._thread.join(10)
        result = d.sync.poll()
        self.assertTrue(result.ok)
        self.assertEqual((d.sync.sync_status, d.sync.pending_count()), ("synced", 0))
        self.assertIsNone(d.sync.poll())                       # reported only once
        self.assertIsNotNone(d.sync.last_sync)

    def test_storyboards_that_predate_sync_are_uploaded(self):
        d = self.device("laptop")
        d.register()
        old = Storyboard(title="Made before sync", owner_id=d.auth.current_user().user_id)
        d.boards.save(old)                       # saved without going through the editor: not queued
        self.assertEqual(d.sync.pending_count(), 0)
        result = d.sync.sync_now()
        self.assertEqual(result.pushed, [old.storyboard_id])


class RefusedStoryboardTests(SyncTestCase):
    def test_one_storyboard_the_server_refuses_does_not_block_the_others(self):
        d = self.device("laptop")
        user = d.register()
        bad = Storyboard(title="x" * 400, owner_id=user.user_id)     # longer than the server allows
        d.boards.save(bad)
        d.sync.queue_change(bad)
        good_id = self.make_board(d, "Fine")

        result = d.sync.sync_now()
        self.assertEqual((result.ok, result.error), (False, "error"))
        self.assertEqual(result.pushed, [good_id])
        self.assertEqual(list(result.failed), [bad.storyboard_id])
        self.assertEqual(result.pending, 1)                          # kept, not lost
        self.assertEqual(d.sync.sync_status, "error")

        other = self.device("other")
        other.login()
        self.assertEqual(other.sync.sync_now().pulled, [good_id])

        # Once the storyboard is fixed it goes through.
        fixed = d.boards.get(bad.storyboard_id)
        fixed.title = "Short"
        fixed.touch()
        d.boards.save(fixed)
        d.sync.queue_change(fixed)
        self.assertTrue(d.sync.sync_now().ok)


class ConflictTests(SyncTestCase):
    """Last write wins: whichever edit has the later timestamp is kept."""

    def setUp(self):
        super().setUp()
        self.a = self.device("a")
        self.a.register()
        self.b = self.device("b")
        self.b.login()
        self.sid = self.make_board(self.a)
        self.a.sync.sync_now()
        self.b.sync.sync_now()
        self.base = now()

    def cloud_title(self):
        self.a.sync.sync_now()
        return self.a.boards.get(self.sid).title

    def test_the_later_edit_wins_when_it_syncs_second(self):
        self.a.edit_at(self.sid, later(self.base, 1), "From A")
        self.b.edit_at(self.sid, later(self.base, 2), "From B")        # newer
        self.a.sync.sync_now()
        self.b.sync.sync_now()
        self.assertEqual(self.cloud_title(), "From B")
        self.assertEqual(self.b.boards.get(self.sid).title, "From B")

    def test_the_later_edit_wins_when_it_syncs_first(self):
        self.a.edit_at(self.sid, later(self.base, 2), "From A")        # newer
        self.b.edit_at(self.sid, later(self.base, 1), "From B")
        self.a.sync.sync_now()
        result = self.b.sync.sync_now()                                # B's older edit loses
        self.assertEqual(result.conflicts, [self.sid])
        self.assertEqual(self.b.boards.get(self.sid).title, "From A")
        self.assertEqual(self.b.sync.pending_count(), 0)

    def test_resolve_conflict_prefers_the_later_edit(self):
        old = self.a.boards.get(self.sid)
        new = self.b.boards.get(self.sid)
        new.last_modified = old.last_modified + timedelta(seconds=1)
        self.assertIs(SyncManager.resolve_conflict(old, new), new)
        self.assertIs(SyncManager.resolve_conflict(new, old), new)
        self.assertIs(SyncManager.resolve_conflict(old, old), old)

    def test_a_delete_beats_an_older_offline_edit(self):
        self.net.up = False
        self.b.edit_at(self.sid, later(self.base, -1), "Edited offline, before the delete")
        self.net.up = True
        self.a.editor.delete_storyboard(self.sid)
        self.a.sync.sync_now()
        result = self.b.sync.sync_now()          # B's edit is older than A's delete
        self.assertEqual(result.deleted, [self.sid])
        self.assertIsNone(self.b.boards.get(self.sid))

    def test_an_edit_made_after_a_delete_brings_the_storyboard_back(self):
        self.a.editor.delete_storyboard(self.sid)
        self.a.sync.sync_now()
        self.b.edit_at(self.sid, later(now(), 30), "Edited after the delete")
        self.b.sync.sync_now()
        self.a.sync.sync_now()
        self.assertEqual(self.a.boards.get(self.sid).title, "Edited after the delete")

    def test_an_edit_made_while_a_download_runs_is_not_overwritten(self):
        # The store refuses to replace a storyboard that changed after it was read.
        newer_from_cloud = self.b.boards.get(self.sid)
        expected = newer_from_cloud.last_modified
        self.b.editor.rename_storyboard(self.sid, "Typed while syncing")
        newer_from_cloud.title = "From the cloud"
        self.assertFalse(self.b.boards.replace_if_unchanged(newer_from_cloud, expected))
        self.assertEqual(self.b.boards.get(self.sid).title, "Typed while syncing")


class SecurityTests(SyncTestCase):
    def test_accounts_only_sync_their_own_storyboards(self):
        ann = self.device("ann")
        ann.register("ann@example.com")
        self.make_board(ann)
        ann.sync.sync_now()

        bob = self.device("bob")
        bob.register("bob@example.com")
        self.assertEqual(bob.sync.sync_now().pulled, [])
        self.assertEqual(bob.editor.list_storyboards(), [])

    def test_an_expired_session_signs_in_again_automatically(self):
        d = self.device("laptop")
        d.register()
        self.make_board(d)
        d.cloud.token = "token-the-server-does-not-know"
        result = d.sync.sync_now()
        self.assertTrue(result.ok)
        self.assertEqual(result.pending, 0)

    def test_without_a_password_an_expired_session_asks_to_sign_in(self):
        d = self.device("laptop")
        d.register()
        self.make_board(d)
        d.account._password = None
        d.cloud.token = "token-the-server-does-not-know"
        result = d.sync.sync_now()
        self.assertEqual((result.ok, result.error), (False, "auth"))
        self.assertEqual(d.sync.sync_status, "signed_out")
        self.assertEqual(d.sync.pending_count(), 1)             # nothing lost

    def test_logout_ends_the_session_but_keeps_queued_changes(self):
        d = self.device("laptop")
        d.register()
        self.net.up = False
        self.make_board(d)
        self.net.up = True
        d.account.logout()
        self.assertIsNone(d.cloud.token)
        self.assertEqual(d.queue.count(d.users.get_by_email("ann@example.com").user_id), 1)
        d.login()
        self.assertEqual(len(d.sync.sync_now().pushed), 1)

    def test_a_server_error_is_reported_not_raised(self):
        d = self.device("laptop")
        d.register()
        self.make_board(d)
        d.cloud = CloudClient(transport=lambda *a: (500, {"error": "Something went wrong on the server."}))
        d.sync.cloud = d.cloud
        d.sync._ensure_token = None
        result = d.sync.sync_now()
        self.assertEqual((result.ok, result.error), (False, "error"))
        self.assertIn("Something went wrong", result.detail)
        self.assertEqual(d.sync.sync_status, "error")


if __name__ == "__main__":
    unittest.main()
