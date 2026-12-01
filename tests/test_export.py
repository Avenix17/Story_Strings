import json
import os
import re
import tempfile
import unittest
import zlib
from datetime import datetime, timedelta, timezone

from auth.auth import AuthService, InvalidCredentialsError
from data.storyboard_store import StoryboardStore
from data.user_store import UserStore
from models import Storyboard
from export.export import (BACKUP_FORMAT, ExportError, ExportService,
                           InvalidBackupError, StoryboardNotFoundError,
                           backup_filename, suggested_filename)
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

        backup = self.export.read_backup(path)
        self.assertEqual(self.export.preview_restore(backup).new, ["The Long Road"])
        result = self.export.restore_backup(backup)
        self.assertEqual(result.restored, ["The Long Road"])
        self.assertEqual(result.skipped, [])

        restored = self.editor.open_storyboard(self.board.storyboard_id).to_dict()
        # Restoring counts as a fresh edit, so sync will not undo it.
        self.assertGreater(restored.pop("last_modified"), original.pop("last_modified"))
        self.assertEqual(restored, original)
        self.assertEqual(len(self.changes), 1)

    def test_restore_keeps_storyboards_edited_after_the_backup(self):
        backup = self.export.create_backup()
        self.editor.remove_element(self.board.storyboard_id, self.hero.element_id)

        self.assertEqual(self.export.preview_restore(backup).conflicts, ["The Long Road"])
        result = self.export.restore_backup(backup)
        self.assertEqual(result.kept_newer, ["The Long Road"])
        self.assertEqual(result.restored, [])
        current = self.editor.open_storyboard(self.board.storyboard_id)
        self.assertNotIn(self.hero.element_id, current.elements)
        self.assertEqual(self.changes, [])

    def test_restore_can_overwrite_newer_when_asked(self):
        backup = self.export.create_backup()
        self.editor.remove_element(self.board.storyboard_id, self.hero.element_id)
        result = self.export.restore_backup(backup, overwrite_newer=True)
        self.assertEqual(result.restored, ["The Long Road"])
        restored = self.editor.open_storyboard(self.board.storyboard_id)
        self.assertIn(self.hero.element_id, restored.elements)
        self.assertEqual(len(restored.links), 2)
        # Restoring the same backup again finds nothing to do.
        again = self.export.restore_backup(backup)
        self.assertEqual(again.unchanged, ["The Long Road"])
        self.assertEqual(again.restored, [])

    def test_restore_replaces_older_storyboard(self):
        # A backup from another device that is newer than what is saved here.
        new_backup = self.export.create_backup()
        board = new_backup["storyboards"][0]
        hero = next(e for e in board["elements"] if e["element_id"] == self.hero.element_id)
        hero["description"] = "Changed in the newer backup."
        board["last_modified"] = (Storyboard.from_dict(board).last_modified
                                  + timedelta(hours=1)).isoformat()

        self.assertEqual(self.export.preview_restore(new_backup).updated, ["The Long Road"])
        self.assertEqual(self.export.restore_backup(new_backup).restored, ["The Long Road"])
        current = self.editor.open_storyboard(self.board.storyboard_id)
        self.assertEqual(current.elements[self.hero.element_id].description,
                         "Changed in the newer backup.")

    def test_preview_changes_nothing(self):
        backup = self.export.create_backup()
        self.editor.delete_storyboard(self.board.storyboard_id)
        self.export.preview_restore(backup)
        self.assertEqual(self.editor.list_storyboards(), [])

    def test_restore_never_overwrites_another_users_storyboard(self):
        backup = self.export.create_backup()
        self._switch_to_bob()
        self.assertEqual(self.export.preview_restore(backup).blocked, ["The Long Road"])
        result = self.export.restore_backup(backup, overwrite_newer=True)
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

    def test_markdown_escapes_user_text(self):
        bid = self.board.storyboard_id
        self.editor.add_element(bid, "*Not bold* [not a link]", "plot",
                                "# not a heading\n- not a list\n1. not numbered\nsnake_case <b>")
        md = self.export.export_markdown(bid)
        self.assertIn("### \\*Not bold\\* \\[not a link\\]", md)
        self.assertIn("\\# not a heading\n\\- not a list\n1\\. not numbered\n"
                      "snake\\_case \\<b\\>", md)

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
        with self.assertRaises(StoryboardNotFoundError):
            self.export.export_pdf(self.board.storyboard_id)

    # PDF
    def _builtin_font_export(self):
        return ExportService(self.auth, self.boards, pdf_fonts=None)

    def test_pdf_with_builtin_font_contains_the_story(self):
        self.editor.add_element(self.board.storyboard_id, "Zoë — “the café owner”", "plot")
        pdf = self._builtin_font_export().export_pdf(self.board.storyboard_id)
        self.assertTrue(pdf.startswith(b"%PDF-"))
        text = _pdf_text(pdf)
        for expected in ("The Long Road", "Characters", "Mara", "A reluctant guide.",
                         "Settings", "Ashford", "Mythology", "Connections",
                         "- Mara - grew up in -> Ashford",
                         "- The Drowned King -> Ashford", "Page 1"):
            self.assertIn(expected, text)
        # Characters the built-in font lacks are swapped; accents are kept.
        self.assertIn('Zoë - "the café owner"', text)

    def test_pdf_with_unicode_font(self):
        export = ExportService(self.auth, self.boards)  # auto-detect
        if export._pdf_fonts is None:
            self.skipTest("no Unicode system font installed")
        self.editor.add_element(self.board.storyboard_id, "Ōkami — Λύκος", "mythology")
        pdf = export.export_pdf(self.board.storyboard_id)
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertIn(b"/FontFile2", pdf)  # the TrueType font is embedded

    def test_long_storyboard_spans_pages(self):
        for i in range(40):
            self.editor.add_element(self.board.storyboard_id, f"Scene {i}", "plot",
                                    "Something happens here. " * 30)
        pdf = self._builtin_font_export().export_pdf(self.board.storyboard_id)
        self.assertGreater(pdf.count(b"/Type /Page\n"), 3)
        self.assertIn("Scene 39", _pdf_text(pdf))

    def test_write_pdf_and_empty_storyboard(self):
        empty = self.editor.create_storyboard("Blank")
        path = self._builtin_font_export().write_pdf(empty.storyboard_id, self._path("b.pdf"))
        with open(path, "rb") as f:
            data = f.read()
        self.assertTrue(data.startswith(b"%PDF-"))
        self.assertIn("This storyboard is empty.", _pdf_text(data))
        self.assertEqual(os.listdir(self.tmp.name), ["b.pdf"])

    def test_saving_to_missing_folder_is_a_friendly_error(self):
        missing = os.path.join(self.tmp.name, "nope", "backup.json")
        with self.assertRaises(ExportError) as ctx:
            self.export.write_backup(missing)
        self.assertEqual(str(ctx.exception), "That folder does not exist.")


class FilenameTests(unittest.TestCase):
    def test_suggested_filename(self):
        cases = {
            "The Long Road": "The Long Road.pdf",
            "Act 1: The Fall": "Act 1 The Fall.pdf",
            'What?/Why*  "Now"': "WhatWhy Now.pdf",
            "Ending...": "Ending.pdf",
            "   ": "storyboard.pdf",
            "???": "storyboard.pdf",
            "con": "con_.pdf",
            "LPT1.notes": "LPT1.notes_.pdf",
            "Zoë's café": "Zoë's café.pdf",
        }
        for title, expected in cases.items():
            self.assertEqual(suggested_filename(title, "pdf"), expected, title)
        self.assertEqual(suggested_filename("Notes", ".md"), "Notes.md")
        self.assertEqual(len(suggested_filename("x" * 500, "pdf")), 104)

    def test_backup_filename(self):
        self.assertEqual(backup_filename(datetime(2026, 12, 1, tzinfo=timezone.utc)),
                         "storystrings-backup-2026-12-01.json")
        self.assertRegex(backup_filename(), r"^storystrings-backup-\d{4}-\d\d-\d\d\.json$")


def _pdf_text(pdf: bytes) -> str:
    """The raw text-drawing operators from every page (built-in fonts only)."""
    chunks = []
    for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.S):
        try:
            chunks.append(zlib.decompress(stream).decode("latin-1"))
        except zlib.error:
            pass
    return "".join(chunks)


if __name__ == "__main__":
    unittest.main()
