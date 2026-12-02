import os
import tempfile
import unittest
from datetime import timedelta

from data.cloud_store import CloudStore
from data.storyboard_store import StoryboardOwnerMismatchError, StoryboardStore
from data.sync_queue import DELETE, PUT, SyncQueue
from models import ElementLink, ElementType, Storyboard
from models.utils import now, parse_time


def board(owner="u1", title="Novel", when=None):
    b = Storyboard(title=title, owner_id=owner)
    if when is not None:
        b.last_modified = when
    return b


class CloudStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = CloudStore(":memory:")

    def tearDown(self):
        self.store.close()

    def test_put_saves_a_new_storyboard(self):
        b = board()
        self.assertEqual(self.store.put(b).status, "saved")
        self.assertEqual(self.store.get_for_owner("u1", b.storyboard_id).title, "Novel")

    def test_newer_cloud_copy_is_kept(self):
        b = board(when=now())
        self.store.put(b)
        stale = Storyboard.from_dict(b.to_dict())
        stale.title = "Stale"
        stale.last_modified = b.last_modified - timedelta(seconds=5)
        result = self.store.put(stale)
        self.assertEqual(result.status, "newer")
        self.assertEqual(result.board.title, "Novel")
        self.assertEqual(self.store.get(b.storyboard_id).title, "Novel")

    def test_newer_upload_replaces_the_cloud_copy(self):
        b = board(when=now())
        self.store.put(b)
        b.title = "Renamed"
        b.last_modified += timedelta(seconds=5)
        self.assertEqual(self.store.put(b).status, "saved")
        self.assertEqual(self.store.get(b.storyboard_id).title, "Renamed")

    def test_other_accounts_storyboard_is_untouchable(self):
        b = board("u1")
        self.store.put(b)
        thief = Storyboard.from_dict({**b.to_dict(), "owner_id": "u2", "title": "Mine now"})
        with self.assertRaises(StoryboardOwnerMismatchError):
            self.store.put(thief)
        self.assertEqual(self.store.get(b.storyboard_id).title, "Novel")
        self.assertIsNone(self.store.get_for_owner("u2", b.storyboard_id))
        self.assertFalse(self.store.delete_for_owner("u2", b.storyboard_id))
        self.assertIsNotNone(self.store.get(b.storyboard_id))

    def test_delete_leaves_a_tombstone(self):
        b = board()
        self.store.put(b)
        self.assertTrue(self.store.delete_for_owner("u1", b.storyboard_id))
        self.assertIsNone(self.store.get(b.storyboard_id))
        self.assertEqual([t.storyboard_id for t in self.store.deleted_for_owner("u1")],
                         [b.storyboard_id])
        self.assertEqual(self.store.deleted_for_owner("u2"), [])
        self.assertFalse(self.store.delete_for_owner("u1", b.storyboard_id))  # already gone

    def test_edit_older_than_the_delete_is_refused(self):
        b = board(when=now() - timedelta(minutes=5))
        self.store.put(b)
        self.store.delete_for_owner("u1", b.storyboard_id)
        result = self.store.put(b)
        self.assertEqual(result.status, "deleted")
        self.assertIsNone(self.store.get(b.storyboard_id))

    def test_edit_newer_than_the_delete_brings_it_back(self):
        b = board(when=now())
        self.store.put(b)
        self.store.delete_for_owner("u1", b.storyboard_id)
        b.last_modified = now() + timedelta(seconds=5)
        self.assertEqual(self.store.put(b).status, "saved")
        self.assertIsNotNone(self.store.get(b.storyboard_id))
        self.assertEqual(self.store.deleted_for_owner("u1"), [])

    def test_a_failed_put_changes_nothing(self):
        b = board(when=now())
        hero = b.add_element("Hero", ElementType.CHARACTER)
        b.last_modified = now()
        self.store.put(b)
        broken = Storyboard.from_dict(b.to_dict())
        broken.title = "Broken"
        broken.last_modified = b.last_modified + timedelta(seconds=5)
        broken.links.append(ElementLink(hero.element_id, "no-such-element"))
        with self.assertRaises(Exception):
            self.store.put(broken)
        self.assertEqual(self.store.get(b.storyboard_id).title, "Novel")


class StoreHelpersTests(unittest.TestCase):
    def test_replace_if_unchanged(self):
        store = StoryboardStore(":memory:")
        b = board(when=now())
        self.assertTrue(store.replace_if_unchanged(b, None))           # new
        self.assertFalse(store.replace_if_unchanged(b, None))          # exists now
        b.title = "Renamed"
        self.assertFalse(store.replace_if_unchanged(b, b.last_modified - timedelta(seconds=1)))
        self.assertEqual(store.get(b.storyboard_id).title, "Novel")    # not saved
        self.assertTrue(store.replace_if_unchanged(b, b.last_modified))
        self.assertEqual(store.get(b.storyboard_id).title, "Renamed")
        store.close()

    def test_reassign_owner(self):
        store = StoryboardStore(":memory:")
        b = board("old")
        store.save(b)
        store.reassign_owner("old", "new")
        self.assertEqual(store.get(b.storyboard_id).owner_id, "new")
        store.close()


class ParseTimeTests(unittest.TestCase):
    def test_accepts_browser_and_naive_timestamps(self):
        self.assertEqual(parse_time("2026-01-02T03:04:05.123Z").utcoffset(), timedelta(0))
        self.assertEqual(parse_time("2026-01-02T03:04:05").utcoffset(), timedelta(0))
        self.assertEqual(parse_time("2026-01-02T03:04:05+00:00"), parse_time("2026-01-02T03:04:05Z"))
        for bad in ("", "yesterday", None, 5):
            with self.assertRaises(ValueError):
                parse_time(bad)


class SyncQueueTests(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.queue = SyncQueue(self.path)

    def tearDown(self):
        self.queue.close()
        os.remove(self.path)

    def test_each_storyboard_appears_once_with_its_latest_operation(self):
        self.queue.put("u1", "a")
        self.queue.put("u1", "a")
        self.queue.delete("u1", "a")
        self.queue.put("u1", "b")
        self.queue.put("u2", "c")
        self.assertEqual([(c.storyboard_id, c.op) for c in self.queue.pending("u1")],
                         [("a", DELETE), ("b", PUT)])
        self.assertEqual(self.queue.count("u1"), 2)
        self.assertEqual(self.queue.count("u2"), 1)

    def test_done_keeps_a_change_made_after_it_was_read(self):
        self.queue.put("u1", "a")
        sent = self.queue.pending("u1")[0]
        self.queue.put("u1", "a")             # edited again while the upload was running
        self.queue.done(sent)
        self.assertEqual(self.queue.count("u1"), 1)
        self.queue.done(self.queue.pending("u1")[0])
        self.assertEqual(self.queue.count("u1"), 0)

    def test_survives_reopening_the_database(self):
        self.queue.put("u1", "a")
        self.queue.close()
        self.queue = SyncQueue(self.path)
        self.assertEqual(self.queue.count("u1"), 1)

    def test_reassign_owner(self):
        self.queue.put("old", "a")
        self.queue.reassign_owner("old", "new")
        self.assertEqual(self.queue.count("new"), 1)
        self.assertEqual(self.queue.count("old"), 0)


if __name__ == "__main__":
    unittest.main()
