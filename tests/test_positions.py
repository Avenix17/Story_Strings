import os
import sqlite3
import tempfile
import unittest

from auth.auth import AuthService
from data.storyboard_store import StoryboardStore
from data.user_store import UserStore
from models import ElementType, StoryElement, Storyboard
from storyboard.storyboard import NotFoundError, StoryboardEditor


class ElementPositionModelTests(unittest.TestCase):
    def test_new_element_has_no_position(self):
        element = StoryElement("Hero", ElementType.CHARACTER)
        self.assertIsNone(element.x)
        self.assertIsNone(element.y)

    def test_position_round_trips(self):
        element = StoryElement("Hero", ElementType.CHARACTER)
        element.move_to(12.5, 40)
        copy = StoryElement.from_dict(element.to_dict())
        self.assertEqual((copy.x, copy.y), (12.5, 40))

    def test_from_dict_without_position_still_works(self):
        data = StoryElement("Hero", ElementType.CHARACTER).to_dict()
        del data["x"], data["y"]
        self.assertIsNone(StoryElement.from_dict(data).x)

    def test_storyboard_move_element(self):
        board = Storyboard(title="Novel", owner_id="u1")
        hero = board.add_element("Hero", ElementType.CHARACTER)
        board.move_element(hero.element_id, 5, 6)
        self.assertEqual((hero.x, hero.y), (5, 6))
        with self.assertRaises(KeyError):
            board.move_element("missing", 1, 1)


class EditorMoveElementTests(unittest.TestCase):
    def setUp(self):
        self.users = UserStore(":memory:")
        self.boards = StoryboardStore(":memory:")
        self.auth = AuthService(self.users)
        self.editor = StoryboardEditor(self.auth, self.boards)
        self.auth.register("ann@example.com", "correct horse")
        self.auth.login("ann@example.com", "correct horse")

    def tearDown(self):
        self.users.close()
        self.boards.close()

    def test_position_is_saved(self):
        board = self.editor.create_storyboard("Novel")
        hero = self.editor.add_element(board.storyboard_id, "Hero", "character")
        self.editor.move_element(board.storyboard_id, hero.element_id, 120, 80)
        loaded = self.editor.open_storyboard(board.storyboard_id)
        self.assertEqual((loaded.elements[hero.element_id].x,
                          loaded.elements[hero.element_id].y), (120, 80))

    def test_unknown_element(self):
        board = self.editor.create_storyboard("Novel")
        with self.assertRaises(NotFoundError):
            self.editor.move_element(board.storyboard_id, "missing", 1, 1)


class EditorUpdateLinkTests(unittest.TestCase):
    def setUp(self):
        self.users = UserStore(":memory:")
        self.boards = StoryboardStore(":memory:")
        self.auth = AuthService(self.users)
        self.editor = StoryboardEditor(self.auth, self.boards)
        self.auth.register("ann@example.com", "correct horse")
        self.auth.login("ann@example.com", "correct horse")

    def tearDown(self):
        self.users.close()
        self.boards.close()

    def test_label_is_changed_and_saved(self):
        board = self.editor.create_storyboard("Novel")
        a = self.editor.add_element(board.storyboard_id, "Hero", "character")
        b = self.editor.add_element(board.storyboard_id, "Town", "setting")
        link = self.editor.link_elements(board.storyboard_id, a.element_id, b.element_id, "old")
        self.editor.update_link(board.storyboard_id, link.link_id, "  lives in ")
        loaded = self.editor.open_storyboard(board.storyboard_id)
        self.assertEqual(loaded.links[0].relationship, "lives in")
        self.assertEqual(loaded.links[0].link_id, link.link_id)

    def test_unknown_link(self):
        board = self.editor.create_storyboard("Novel")
        with self.assertRaises(NotFoundError):
            self.editor.update_link(board.storyboard_id, "missing", "x")


class SchemaUpgradeTests(unittest.TestCase):
    def test_database_created_before_positions_existed_is_upgraded(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            old = sqlite3.connect(path)
            old.executescript("""
                CREATE TABLE storyboards (storyboard_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL,
                    title TEXT NOT NULL, created_date TEXT NOT NULL, last_modified TEXT NOT NULL);
                CREATE TABLE elements (element_id TEXT PRIMARY KEY, storyboard_id TEXT NOT NULL,
                    position INTEGER NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
                    type TEXT NOT NULL);
            """)
            old.close()

            store = StoryboardStore(path)
            board = Storyboard(title="Novel", owner_id="u1")
            hero = board.add_element("Hero", ElementType.CHARACTER)
            hero.move_to(3, 4)
            store.save(board)
            loaded = store.get(board.storyboard_id)
            self.assertEqual((loaded.elements[hero.element_id].x,
                              loaded.elements[hero.element_id].y), (3, 4))
            store.close()
        finally:
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
