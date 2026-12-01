import json
import os
import tempfile
import unittest

from auth.auth import AuthService, InvalidCredentialsError
from data.storyboard_store import StoryboardStore
from data.user_store import UserStore
from export.export import (BACKUP_FORMAT, ExportService, InvalidBackupError,
                           StoryboardNotFoundError)
from storyboard.storyboard import StoryboardEditor


class ExportServiceTests(unittest.TestCase):
    def setUp(self):
        self.users = UserStore(":memory:")
        self.boards = StoryboardStore(":memory:")
        self.auth = AuthService(self.users)
        self.editor = StoryboardEditor(self.auth, self.boards)
        self.changes = []
        self.export = ExportService(self.auth, self.boards, on_change=self.changes.append)
        self.auth.register("ann@example.com", "correct horse")
        self.auth.register("bob@example.com", "correct horse")
        self.auth.login("ann@example.com", "correct horse")

        self.board = self.editor.create_storyboard("The Long Road")
        bid = self.board.storyboard_id
        self.hero = self.editor.add_element(bid, "Mara", "character", "A reluctant guide.")
        self.town = self.editor.add_element(bid, "Ashford", "setting")
        self.myth = self.editor.add_element(bid, "The Drowned King", "mythology")
        self.editor.link_elements(bid, self.hero.element_id, self.town.element_id, "grew up in")
        self.editor.link_elements(bid, self.myth.element_id, self.town.element_id)

        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.users.close()
        self.boards.close()
        self.tmp.cleanup()

    def _path(self, name):
        return os.path.join(self.tmp.name, name)

    def _switch_to_bob(self):
        self.auth.logout()
        self.auth.login("bob@example.com", "correct horse")

    # Backups
    def test_backup_contains_only_my_storyboards(self):
        self._switch_to_bob()
        self.editor.create_storyboard("Bob's")
        backup = self.export.create_backup()
        self.assertEqual(backup["format"], BACKUP_FORMAT)
        self.assertEqual(backup["user"]["email"], "bob@example.com")
        self.assertEqual([b["title"] for b in backup["storyboards"]], ["Bob's"])
        self.assertNotIn("password_hash", json.dumps(backup))

    def test_backup_file_round_trip_restores_deleted_storyboard(self):
        path = self.export.write_backup(self._path("backup.json"))
        original = self.editor.open_storyboard(self.board.storyboard_id).to_dict()
        self.editor.delete_storyboard(self.board.storyboard_id)

        result = self.export.restore_backup(self.export.read_backup(path))
        self.assertEqual(result.restored, ["The Long Road"])
        self.assertEqual(result.skipped, [])
        self.assertEqual(self.editor.open_storyboard(self.board.storyboard_id).to_dict(), original)
        self.assertEqual(len(self.changes), 1)

    def test_restore_replaces_changed_storyboard(self):
        backup = self.export.create_backup()
        self.editor.remove_element(self.board.storyboard_id, self.hero.element_id)
        self.export.restore_backup(backup)
        restored = self.editor.open_storyboard(self.board.storyboard_id)
        self.assertIn(self.hero.element_id, restored.elements)
        self.assertEqual(len(restored.links), 2)

    def test_restore_never_overwrites_another_users_storyboard(self):
        backup = self.export.create_backup()
        self._switch_to_bob()
        result = self.export.restore_backup(backup)
        self.assertEqual(result.restored, [])
        self.assertEqual(result.skipped, ["The Long Road"])
        self.assertEqual(self.boards.get(self.board.storyboard_id).owner_id,
                         self.users.get_by_email("ann@example.com").user_id)
        self.assertEqual(self.editor.list_storyboards(), [])

    def test_restore_into_new_account_after_original_deleted(self):
        backup = self.export.create_backup()
        self.editor.delete_storyboard(self.board.storyboard_id)
        self._switch_to_bob()
        result = self.export.restore_backup(backup)
        self.assertEqual(result.restored, ["The Long Road"])
        self.assertEqual([s.title for s in self.editor.list_storyboards()], ["The Long Road"])

    def test_invalid_backups_are_rejected_without_changes(self):
        good = self.export.create_backup()
        damaged = json.loads(json.dumps(good))
        damaged["storyboards"][0]["title"] = "Changed"
        damaged["storyboards"].append({"title": "missing fields"})
        bad_link = json.loads(json.dumps(good))
        bad_link["storyboards"][0]["links"][0]["target_element_id"] = "nope"
        wrong_version = dict(good, version=99)

        for backup in ({}, {"format": "other"}, wrong_version, damaged, bad_link, [1, 2]):
            with self.assertRaises(InvalidBackupError):
                self.export.restore_backup(backup)
        self.assertEqual(self.editor.open_storyboard(self.board.storyboard_id).title,
                         "The Long Road")

    def test_read_backup_rejects_non_json_and_missing_files(self):
        path = self._path("notes.txt")
        with open(path, "w") as f:
            f.write("not json")
        with self.assertRaises(InvalidBackupError):
            self.export.read_backup(path)
        with self.assertRaises(InvalidBackupError):
            self.export.read_backup(self._path("missing.json"))

    def test_requires_login(self):
        self.auth.logout()
        for call in (self.export.create_backup,
                     lambda: self.export.restore_backup({}),
                     lambda: self.export.export_markdown(self.board.storyboard_id)):
            with self.assertRaises(InvalidCredentialsError):
                call()

    # Markdown
    def test_markdown_export(self):
        md = self.export.export_markdown(self.board.storyboard_id)
        self.assertTrue(md.startswith("# The Long Road\n"))
        self.assertIn("## Characters\n\n### Mara\n\nA reluctant guide.", md)
        self.assertIn("## Settings\n\n### Ashford", md)
        self.assertIn("## Mythology\n\n### The Drowned King", md)
        self.assertNotIn("## Plot", md)
        self.assertIn("- **Mara** *grew up in* → **Ashford**", md)
        self.assertIn("- **The Drowned King** → **Ashford**", md)
        self.assertLess(md.index("## Characters"), md.index("## Settings"))

    def test_markdown_for_empty_storyboard(self):
        empty = self.editor.create_storyboard("Blank")
        md = self.export.export_markdown(empty.storyboard_id)
        self.assertIn("_This storyboard is empty._", md)
        self.assertNotIn("## Connections", md)

    def test_write_markdown_keeps_unicode(self):
        self.editor.add_element(self.board.storyboard_id, "Zoë — the café owner", "character")
        path = self.export.write_markdown(self.board.storyboard_id, self._path("story.md"))
        with open(path, encoding="utf-8") as f:
            self.assertIn("### Zoë — the café owner", f.read())
        self.assertEqual(os.listdir(self.tmp.name), ["story.md"])  # no temp files left

    def test_cannot_export_someone_elses_storyboard(self):
        self._switch_to_bob()
        with self.assertRaises(StoryboardNotFoundError):
            self.export.export_markdown(self.board.storyboard_id)


if __name__ == "__main__":
    unittest.main()
