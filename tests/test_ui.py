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
    from ui.ui import App, EditorView, ListView, LoginView


@unittest.skipUnless(HAVE_DISPLAY, "no display available")
class DesktopAppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "test.db")
        self.app = App(db_path=self.db)
        self.app.geometry("1000x760+0+0")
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

        self.app = App(db_path=self.db)
        self.app.view.email.set("ann@example.com")
        self.app.view.password.set("correct horse")
        self.app.view.on_submit()
        summaries = self.app.editor.list_storyboards()
        self.assertEqual([s.title for s in summaries], ["My Novel"])


if __name__ == "__main__":
    unittest.main()
