import unittest
from datetime import timezone

from models import ElementLink, ElementType, StoryElement, Storyboard, User


class StoryElementTests(unittest.TestCase):
    def test_round_trip(self):
        element = StoryElement("Hero", ElementType.CHARACTER, "brave")
        copy = StoryElement.from_dict(element.to_dict())
        self.assertEqual(copy, element)
        self.assertIs(copy.type, ElementType.CHARACTER)

    def test_update_details_with_nothing_changes_nothing(self):
        element = StoryElement("Hero", ElementType.CHARACTER, "brave")
        element.update_details(None, None)
        self.assertEqual((element.title, element.description), ("Hero", "brave"))

    def test_update_details_rejects_blank_title(self):
        element = StoryElement("Hero", ElementType.CHARACTER)
        with self.assertRaises(ValueError):
            element.update_details(title="   ")
        self.assertEqual(element.title, "Hero")


class ElementLinkTests(unittest.TestCase):
    def test_round_trip(self):
        link = ElementLink("a", "b", "loves")
        self.assertEqual(ElementLink.from_dict(link.to_dict()), link)

    def test_cannot_link_element_to_itself(self):
        with self.assertRaises(ValueError):
            ElementLink("a", "a")

    def test_involves(self):
        link = ElementLink("a", "b")
        self.assertTrue(link.involves("a"))
        self.assertTrue(link.involves("b"))
        self.assertFalse(link.involves("c"))


class StoryboardTests(unittest.TestCase):
    def setUp(self):
        self.board = Storyboard(title="Novel", owner_id="u1")
        self.a = self.board.add_element("A", ElementType.CHARACTER)
        self.b = self.board.add_element("B", ElementType.SETTING)

    def test_round_trip_keeps_utc_timestamps(self):
        self.board.link_elements(self.a.element_id, self.b.element_id, "lives in")
        copy = Storyboard.from_dict(self.board.to_dict())
        self.assertEqual(copy.to_dict(), self.board.to_dict())
        self.assertEqual(copy.created_date.tzinfo, timezone.utc)
        self.assertEqual(copy.last_modified.tzinfo, timezone.utc)

    def test_changes_update_last_modified(self):
        before = self.board.last_modified
        self.board.update_element(self.a.element_id, description="changed")
        self.assertGreaterEqual(self.board.last_modified, before)

    def test_link_requires_existing_elements(self):
        with self.assertRaises(KeyError):
            self.board.link_elements(self.a.element_id, "missing")
        self.assertEqual(self.board.links, [])

    def test_remove_unknown_link_raises(self):
        with self.assertRaises(KeyError):
            self.board.remove_link("missing")

    def test_remove_element_drops_its_links(self):
        c = self.board.add_element("C", ElementType.PLOT)
        self.board.link_elements(self.a.element_id, self.b.element_id)
        keep = self.board.link_elements(self.b.element_id, c.element_id)
        self.board.remove_element(self.a.element_id)
        self.assertEqual(self.board.links, [keep])
        self.assertEqual(self.board.links_for(self.b.element_id), [keep])


class UserTests(unittest.TestCase):
    def test_to_dict_hides_hash_unless_asked(self):
        user = User(email="a@b.co", password_hash="scrypt$x")
        self.assertNotIn("password_hash", user.to_dict())
        self.assertEqual(User.from_dict(user.to_dict(include_hash=True)), user)


if __name__ == "__main__":
    unittest.main()
