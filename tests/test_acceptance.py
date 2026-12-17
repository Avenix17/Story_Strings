"""Acceptance tests: the acceptance criteria of user stories US-1 to US-3 (SRS 4.1).

Each test name starts with its Test ID in docs/test_report.md.
"""
import os
import tempfile
import unittest

from auth.auth import InvalidCredentialsError
from export.export import ExportService
from models import ElementType
from storyboard.storyboard import InvalidEditError

from tests.support import Network


class AcceptanceTestCase(unittest.TestCase):
    def setUp(self):
        self.net = Network()
        self.addCleanup(self.net.close)
        self.laptop = self.device("laptop")
        self.laptop.register()

    def device(self, name):
        device = self.net.device(name)
        self.addCleanup(device.close)
        return device

    def story(self):
        """A storyboard holding one element of every type."""
        sid = self.laptop.editor.create_storyboard("Novel").storyboard_id
        ids = {t: self.laptop.editor.add_element(sid, f"My {t.value}", t).element_id
               for t in ElementType}
        return sid, ids


class US1OrganizeTests(AcceptanceTestCase):
    """US-1: connect elements, and keep each kind of element in its own section."""

    def test_at01_link_a_character_to_a_plot_point(self):
        sid, ids = self.story()
        self.laptop.editor.link_elements(sid, ids[ElementType.CHARACTER],
                                         ids[ElementType.PLOT], "drives")

        board = self.laptop.editor.open_storyboard(sid)
        link, = board.links
        self.assertEqual((link.source_element_id, link.target_element_id, link.relationship),
                         (ids[ElementType.CHARACTER], ids[ElementType.PLOT], "drives"))

    def test_at02_every_element_is_filed_under_its_own_section(self):
        sid, _ = self.story()
        exporter = ExportService(self.laptop.auth, self.laptop.boards)
        text = exporter.export_markdown(sid)
        for heading, title in (("Characters", "My character"), ("Settings", "My setting"),
                               ("Plot", "My plot"), ("Mythology", "My mythology")):
            self.assertIn(f"## {heading}\n\n### {title}", text)

    def test_at03_error_linking_an_element_to_itself_is_refused(self):
        sid, ids = self.story()
        with self.assertRaises(InvalidEditError):
            self.laptop.editor.link_elements(sid, ids[ElementType.PLOT], ids[ElementType.PLOT])
        self.assertEqual(self.laptop.editor.open_storyboard(sid).links, [])


class US2PrivateAndSafeTests(AcceptanceTestCase):
    """US-2: account and login, automatic save, and a backup to fall back on."""

    def test_at04_error_wrong_password_gives_no_access(self):
        self.story()
        self.laptop.account.logout()
        with self.assertRaises(InvalidCredentialsError):
            self.laptop.account.login("ann@example.com", "wrong password")
        with self.assertRaises(InvalidCredentialsError):
            self.laptop.editor.list_storyboards()

    def test_at05_edits_are_saved_without_a_save_command(self):
        sid, ids = self.story()
        self.laptop.editor.update_element(sid, ids[ElementType.SETTING], description="Foggy")

        again = self.device("laptop")        # the app is opened again on the same computer
        again.login()
        board = again.editor.open_storyboard(sid)
        self.assertEqual(len(board.elements), 4)
        self.assertEqual(board.elements[ids[ElementType.SETTING]].description, "Foggy")

    def test_at06_a_backup_file_restores_a_deleted_storyboard(self):
        sid, _ = self.story()
        exporter = ExportService(self.laptop.auth, self.laptop.boards)
        with tempfile.TemporaryDirectory() as folder:
            path = exporter.write_backup(os.path.join(folder, "backup.json"))
            self.laptop.editor.delete_storyboard(sid)
            self.assertEqual(self.laptop.editor.list_storyboards(), [])
            exporter.restore_backup(exporter.read_backup(path))

        self.assertEqual(len(self.laptop.editor.open_storyboard(sid).elements), 4)


class US3AnywhereTests(AcceptanceTestCase):
    """US-3: the same work from another device. (The web app is tested by hand.)"""

    def test_at07_work_saved_on_one_device_opens_on_another(self):
        sid, _ = self.story()
        self.laptop.sync.sync_now()

        desktop = self.device("desktop")
        desktop.login()
        desktop.sync.sync_now()
        self.assertEqual(len(desktop.editor.open_storyboard(sid).elements), 4)

    def test_at08_edge_a_new_account_has_an_empty_list(self):
        self.story()
        self.laptop.sync.sync_now()

        other = self.device("other")
        other.register("bob@example.com")
        other.sync.sync_now()
        self.assertEqual(other.editor.list_storyboards(), [])


if __name__ == "__main__":
    unittest.main()
