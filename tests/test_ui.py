"""Smoke tests for the desktop client. Skipped when no display is available."""
import os
import tempfile
import tkinter as tk
import unittest

try:
    _probe = tk.Tk()
    _probe.destroy()
    HAVE_DISPLAY = True
except tk.TclError:
    HAVE_DISPLAY = False

if HAVE_DISPLAY:
    from sync.cloud_client import CloudClient
    from tests.support import Network
    from ui.ui import App, EditorView, ListView, LoginView


@unittest.skipUnless(HAVE_DISPLAY, "no display available")
class DesktopAppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "test.db")
        self.app = App(db_path=self.db, cloud=CloudClient(None))
        self.app.geometry("1000x760+4000+4000")   # off-screen: nobody can close it mid-test
        self.app.update()

    def tearDown(self):
        self.app._close()

    def _register(self):
        view = self.app.view
        view.set_mode(True)
        view.email.set("ann@example.com")
        view.password.set("correct horse")
        view.on_submit()

    def _open_editor(self):
        self._register()
        self.app.view.title_var.set("My Novel")
        self.app.view.create()
        self.app.update()
        return self.app.view

    def test_starts_on_login_and_rejects_bad_credentials(self):
        self.assertIsInstance(self.app.view, LoginView)
        self.app.view.email.set("nobody@example.com")
        self.app.view.password.set("whatever1")
        self.app.view.on_submit()
        self.assertEqual(self.app.view.error.cget("text"), "Incorrect email or password.")
        self.assertIsInstance(self.app.view, LoginView)

    def test_register_logs_in_and_shows_storyboard_list(self):
        self._register()
        self.assertIsInstance(self.app.view, ListView)
        self.app.logout()
        self.assertIsInstance(self.app.view, LoginView)

    def test_add_move_and_link_are_saved(self):
        editor = self._open_editor()
        self.assertIsInstance(editor, EditorView)
        for type_, title in (("Character", "Ada"), ("Setting", "Paris")):
            editor.type_box.set(type_)
            editor.title_var.set(title)
            editor.add_element()
        ada, paris = list(editor.board.elements)

        editor.on_move(ada, 120, 80)
        editor.editor.link_elements(editor.sid, ada, paris, "lives in")
        editor.refresh()

        saved = editor.editor.open_storyboard(editor.sid)
        self.assertEqual((saved.elements[ada].x, saved.elements[ada].y), (120, 80))
        self.assertEqual([l.relationship for l in saved.links], ["lives in"])

    def test_blank_title_shows_error_instead_of_crashing(self):
        editor = self._open_editor()
        editor.title_var.set("   ")
        editor.add_element()
        self.assertEqual(editor.error.cget("text"), "Title cannot be empty.")

    def test_dragging_a_note_saves_its_position(self):
        editor = self._open_editor()
        editor.title_var.set("Ada")
        editor.add_element()
        self.app.update()
        cork = editor.cork
        cork.redraw()
        self.app.update()
        eid = next(iter(editor.board.elements))
        x, y = cork._pos[eid]
        start = (x + cork.note_w / 2, y + 40 * cork.scale)
        cork.event_generate("<ButtonPress-1>", x=int(start[0]), y=int(start[1]))
        for step in range(1, 6):
            cork.event_generate("<B1-Motion>", x=int(start[0] + 20 * step), y=int(start[1] + 10 * step))
            cork.update()
        cork.event_generate("<ButtonRelease-1>", x=int(start[0] + 100), y=int(start[1] + 50))
        cork.update()
        saved = editor.editor.open_storyboard(editor.sid).elements[eid]
        self.assertIsNotNone(saved.x)
        self.assertGreater(saved.x, 24 + 50)

    def test_data_persists_across_app_restarts(self):
        editor = self._open_editor()
        editor.title_var.set("Ada")
        editor.add_element()
        self.app._close()

        self.app = App(db_path=self.db, cloud=CloudClient(None))
        self.app.view.email.set("ann@example.com")
        self.app.view.password.set("correct horse")
        self.app.view.on_submit()
        summaries = self.app.editor.list_storyboards()
        self.assertEqual([s.title for s in summaries], ["My Novel"])


@unittest.skipUnless(HAVE_DISPLAY, "no display available")
class DesktopSyncTests(unittest.TestCase):
    """The desktop app talking to a real server (through the Flask test client)."""

    def setUp(self):
        self.net = Network()
        self.tmp = tempfile.mkdtemp()
        self.apps = []

    def tearDown(self):
        for app in self.apps:
            app._close()
        self.net.close()

    def open_app(self, name):
        app = App(db_path=os.path.join(self.tmp, f"{name}.db"),
                  cloud=CloudClient(transport=self.net.transport()))
        app.geometry("1000x760+4000+4000")   # off-screen: nobody can close it mid-test
        app.update()
        self.apps.append(app)
        return app

    @staticmethod
    def sign_in(app, register=False):
        view = app.view
        view.set_mode(register)
        view.email.set("ann@example.com")
        view.password.set("correct horse")
        view.on_submit()

    def test_changes_made_on_one_computer_appear_on_another(self):
        first = self.open_app("first")
        self.sign_in(first, register=True)
        self.assertIsInstance(first.view, ListView)
        first.view.title_var.set("Shared novel")
        first.view.create()
        editor = first.view
        editor.title_var.set("Ada")
        editor.add_element()
        first.sync.sync_now()
        self.assertEqual(first.sync.sync_status, "synced")

        second = self.open_app("second")
        self.sign_in(second)
        second.sync.sync_now()
        second.show_home()
        boards = second.editor.list_storyboards()
        self.assertEqual([b.title for b in boards], ["Shared novel"])
        board = second.editor.open_storyboard(boards[0].storyboard_id)
        self.assertEqual([e.title for e in board.elements.values()], ["Ada"])

    def test_a_remote_change_refreshes_the_open_storyboard(self):
        first = self.open_app("first")
        self.sign_in(first, register=True)
        first.view.title_var.set("Novel")
        first.view.create()
        sid = first.view.sid
        first.sync.sync_now()

        second = self.open_app("second")
        self.sign_in(second)
        second.sync.sync_now()
        second.show_editor(sid)
        self.assertEqual(len(second.view.board.elements), 0)

        first.view.title_var.set("Added on the first computer")
        first.view.add_element()
        first.sync.sync_now()

        second.sync.sync_in_background()
        second.sync._thread.join(10)
        second._tick()                      # what the app does once a second
        self.assertEqual([e.title for e in second.view.board.elements.values()],
                         ["Added on the first computer"])
        self.assertEqual(len(second.view.cork.board.elements), 1)

    def test_the_header_shows_the_sync_state(self):
        app = self.open_app("one")
        self.sign_in(app, register=True)
        app.sync.sync_now()
        app._update_sync_label()
        self.assertTrue(app.sync_label.cget("text").startswith("Synced"))

        self.net.up = False
        app.view.title_var.set("Offline board")
        app.view.create()
        app.sync.sync_now()
        app._update_sync_label()
        self.assertEqual(app.sync_label.cget("text"), "Offline - 1 change waiting")

        self.net.up = True
        app.sync.sync_now()
        app._update_sync_label()
        self.assertTrue(app.sync_label.cget("text").startswith("Synced"))

    def test_logging_out_sends_waiting_changes_first(self):
        app = self.open_app("one")
        self.sign_in(app, register=True)
        app.view.title_var.set("Last-minute board")
        app.view.create()
        app.logout()
        self.assertIsInstance(app.view, LoginView)

        other = self.open_app("two")
        self.sign_in(other)
        other.sync.sync_now()
        self.assertEqual([b.title for b in other.editor.list_storyboards()], ["Last-minute board"])

    def test_backup_and_restore_round_trip_through_the_app(self):
        app = self.open_app("one")
        self.sign_in(app, register=True)
        app.view.title_var.set("Precious")
        app.view.create()
        sid = app.view.sid
        path = os.path.join(self.tmp, "backup.json")
        app.exporter.write_backup(path)

        app.editor.delete_storyboard(sid)
        app.sync.sync_now()
        backup = app.exporter.read_backup(path)
        self.assertEqual(app.exporter.preview_restore(backup).new, ["Precious"])
        app.exporter.restore_backup(backup)
        app.sync.sync_now()                 # the restored copy is newer than the delete

        other = self.open_app("two")
        self.sign_in(other)
        other.sync.sync_now()
        self.assertEqual([b.title for b in other.editor.list_storyboards()], ["Precious"])


if __name__ == "__main__":
    unittest.main()
