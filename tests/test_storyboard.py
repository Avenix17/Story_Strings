import os
import tempfile
import unittest

from auth.auth import AuthService, InvalidCredentialsError
from data.storyboard_store import StoryboardOwnerMismatchError, StoryboardStore
from data.user_store import UserStore
from models import ElementType, Storyboard
from storyboard.storyboard import InvalidEditError, NotFoundError, StoryboardEditor


class StoryboardEditorTests(unittest.TestCase):
    def setUp(self):
        self.users = UserStore(":memory:")
        self.boards = StoryboardStore(":memory:")
        self.auth = AuthService(self.users)
        self.changes = []
        self.editor = StoryboardEditor(self.auth, self.boards, on_change=self.changes.append)
        self.auth.register("ann@example.com", "correct horse")
        self.auth.register("bob@example.com", "correct horse")
        self.auth.login("ann@example.com", "correct horse")

    def tearDown(self):
        self.users.close()
        self.boards.close()

    def _switch_to_bob(self):
        self.auth.logout()
        self.auth.login("bob@example.com", "correct horse")

    def test_requires_login(self):
        board = self.editor.create_storyboard("Novel")
        self.auth.logout()
        with self.assertRaises(InvalidCredentialsError):
            self.editor.create_storyboard("Another")
        with self.assertRaises(InvalidCredentialsError):
            self.editor.open_storyboard(board.storyboard_id)
        with self.assertRaises(InvalidCredentialsError):
            self.editor.list_storyboards()

    def test_elements_and_links_are_saved(self):
        board = self.editor.create_storyboard("  Novel  ")
        hero = self.editor.add_element(board.storyboard_id, "Hero", "character", "brave")
        town = self.editor.add_element(board.storyboard_id, "Town", ElementType.SETTING)
        link = self.editor.link_elements(board.storyboard_id, hero.element_id,
                                         town.element_id, "lives in")

        loaded = self.editor.open_storyboard(board.storyboard_id)
        self.assertEqual(loaded.title, "Novel")
        self.assertEqual([e.title for e in loaded.elements.values()], ["Hero", "Town"])
        self.assertEqual(loaded.elements[hero.element_id].type, ElementType.CHARACTER)
        self.assertEqual(loaded.elements[hero.element_id].description, "brave")
        self.assertEqual(len(loaded.links), 1)
        self.assertEqual(loaded.links[0].link_id, link.link_id)
        self.assertEqual(loaded.links[0].relationship, "lives in")
        self.assertEqual(loaded.to_dict(), self.boards.get(board.storyboard_id).to_dict())

    def test_data_survives_reopening_the_database(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            store = StoryboardStore(path)
            board = Storyboard(title="Saga", owner_id="u1")
            a = board.add_element("A", ElementType.PLOT)
            b = board.add_element("B", ElementType.MYTHOLOGY)
            board.link_elements(a.element_id, b.element_id, "causes")
            store.save(board)
            store.close()

            store = StoryboardStore(path)
            self.assertEqual(store.get(board.storyboard_id).to_dict(), board.to_dict())
            store.close()
        finally:
            os.remove(path)

    def test_update_element(self):
        board = self.editor.create_storyboard("Novel")
        hero = self.editor.add_element(board.storyboard_id, "Hero", "character")
        self.editor.update_element(board.storyboard_id, hero.element_id, description="tall")
        loaded = self.editor.open_storyboard(board.storyboard_id)
        self.assertEqual(loaded.elements[hero.element_id].title, "Hero")
        self.assertEqual(loaded.elements[hero.element_id].description, "tall")

        self.editor.update_element(board.storyboard_id, hero.element_id, title="  Heroine  ")
        loaded = self.editor.open_storyboard(board.storyboard_id)
        self.assertEqual(loaded.elements[hero.element_id].title, "Heroine")
        self.assertEqual(loaded.elements[hero.element_id].description, "tall")

    def test_invalid_edits_are_rejected_and_not_saved(self):
        board = self.editor.create_storyboard("Novel")
        hero = self.editor.add_element(board.storyboard_id, "Hero", "character")
        with self.assertRaises(InvalidEditError):
            self.editor.create_storyboard("   ")
        with self.assertRaises(InvalidEditError):
            self.editor.add_element(board.storyboard_id, "", "character")
        with self.assertRaises(InvalidEditError):
            self.editor.add_element(board.storyboard_id, "Dragon", "monster")
        with self.assertRaises(InvalidEditError):
            self.editor.update_element(board.storyboard_id, hero.element_id, title=" ")
        with self.assertRaises(InvalidEditError):
            self.editor.link_elements(board.storyboard_id, hero.element_id, hero.element_id)
        with self.assertRaises(NotFoundError):
            self.editor.link_elements(board.storyboard_id, hero.element_id, "missing")
        with self.assertRaises(NotFoundError):
            self.editor.remove_link(board.storyboard_id, "missing")

        loaded = self.editor.open_storyboard(board.storyboard_id)
        self.assertEqual(len(loaded.elements), 1)
        self.assertEqual(loaded.elements[hero.element_id].title, "Hero")
        self.assertEqual(loaded.links, [])

    def test_remove_element_removes_its_links(self):
        board = self.editor.create_storyboard("Novel")
        a = self.editor.add_element(board.storyboard_id, "A", "character")
        b = self.editor.add_element(board.storyboard_id, "B", "setting")
        c = self.editor.add_element(board.storyboard_id, "C", "plot")
        self.editor.link_elements(board.storyboard_id, a.element_id, b.element_id)
        keep = self.editor.link_elements(board.storyboard_id, b.element_id, c.element_id)
        self.editor.link_elements(board.storyboard_id, c.element_id, a.element_id)

        self.editor.remove_element(board.storyboard_id, a.element_id)
        loaded = self.editor.open_storyboard(board.storyboard_id)
        self.assertNotIn(a.element_id, loaded.elements)
        self.assertEqual([l.link_id for l in loaded.links], [keep.link_id])

    def test_remove_link(self):
        board = self.editor.create_storyboard("Novel")
        a = self.editor.add_element(board.storyboard_id, "A", "character")
        b = self.editor.add_element(board.storyboard_id, "B", "setting")
        link = self.editor.link_elements(board.storyboard_id, a.element_id, b.element_id)
        self.editor.remove_link(board.storyboard_id, link.link_id)
        self.assertEqual(self.editor.open_storyboard(board.storyboard_id).links, [])

    def test_users_only_see_their_own_storyboards(self):
        mine = self.editor.create_storyboard("Ann's")
        hero = self.editor.add_element(mine.storyboard_id, "Hero", "character")
        self._switch_to_bob()
        self.editor.create_storyboard("Bob's")

        self.assertEqual([s.title for s in self.editor.list_storyboards()], ["Bob's"])
        attempts = [
            lambda: self.editor.open_storyboard(mine.storyboard_id),
            lambda: self.editor.rename_storyboard(mine.storyboard_id, "Stolen"),
            lambda: self.editor.add_element(mine.storyboard_id, "X", "plot"),
            lambda: self.editor.update_element(mine.storyboard_id, hero.element_id, "X"),
            lambda: self.editor.remove_element(mine.storyboard_id, hero.element_id),
            lambda: self.editor.delete_storyboard(mine.storyboard_id),
        ]
        for attempt in attempts:
            with self.assertRaises(NotFoundError):
                attempt()
        self.assertEqual(self.boards.get(mine.storyboard_id).title, "Ann's")
        self.assertIn(hero.element_id, self.boards.get(mine.storyboard_id).elements)

    def test_list_is_most_recent_first_and_rename_works(self):
        first = self.editor.create_storyboard("First")
        self.editor.create_storyboard("Second")
        self.editor.rename_storyboard(first.storyboard_id, "First (renamed)")
        self.assertEqual([s.title for s in self.editor.list_storyboards()],
                         ["First (renamed)", "Second"])

    def test_delete_storyboard_removes_elements_and_links(self):
        board = self.editor.create_storyboard("Novel")
        a = self.editor.add_element(board.storyboard_id, "A", "character")
        b = self.editor.add_element(board.storyboard_id, "B", "setting")
        self.editor.link_elements(board.storyboard_id, a.element_id, b.element_id)
        self.editor.delete_storyboard(board.storyboard_id)

        with self.assertRaises(NotFoundError):
            self.editor.open_storyboard(board.storyboard_id)
        conn = self.boards._conn
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM elements").fetchone()[0], 0)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM links").fetchone()[0], 0)

    def test_store_refuses_to_overwrite_another_users_storyboard(self):
        board = self.editor.create_storyboard("Novel")
        hijack = Storyboard(title="Mine now", owner_id="someone-else",
                            storyboard_id=board.storyboard_id)
        with self.assertRaises(StoryboardOwnerMismatchError):
            self.boards.save(hijack)
        self.assertEqual(self.boards.get(board.storyboard_id).title, "Novel")

    def test_on_change_receives_each_saved_storyboard(self):
        board = self.editor.create_storyboard("Novel")
        self.editor.add_element(board.storyboard_id, "Hero", "character")
        self.assertEqual(len(self.changes), 2)
        self.assertEqual(len(self.changes[-1].elements), 1)


if __name__ == "__main__":
    unittest.main()
