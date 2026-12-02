import os
import tempfile
import unittest
from datetime import timedelta

from models import ElementType, Storyboard
from models.utils import now
from server.app import create_app


def new_board(title="Novel", owner="ignored"):
    board = Storyboard(title=title, owner_id=owner)
    hero = board.add_element("Hero", ElementType.CHARACTER, "brave")
    town = board.add_element("Town", ElementType.SETTING)
    hero.move_to(10, 20)
    board.link_elements(hero.element_id, town.element_id, "lives in")
    return board


class StoryboardApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.client = create_app(os.path.join(self.tmp.name, "server.db")).test_client()
        self.ann = self.token("ann@example.com")
        self.bob = self.token("bob@example.com")

    def tearDown(self):
        self.tmp.cleanup()

    def token(self, email):
        self.client.post("/api/auth/register", json={"email": email, "password": "correct horse"})
        return self.client.post("/api/auth/login", json={
            "email": email, "password": "correct horse"}).get_json()["token"]

    @staticmethod
    def auth(token):
        return {"Authorization": f"Bearer {token}"}

    def put(self, board, token=None, **overrides):
        body = {**board.to_dict(), **overrides}
        return self.client.put(f"/api/storyboards/{board.storyboard_id}",
                               json={"storyboard": body}, headers=self.auth(token or self.ann))

    def get(self, storyboard_id, token=None):
        return self.client.get(f"/api/storyboards/{storyboard_id}", headers=self.auth(token or self.ann))

    # Access
    def test_everything_requires_login(self):
        board = new_board()
        for r in (self.client.get("/api/storyboards"),
                  self.client.get("/api/storyboards/x"),
                  self.client.put("/api/storyboards/x", json={}),
                  self.client.delete("/api/storyboards/x")):
            self.assertEqual(r.status_code, 401)
        bad = self.client.get("/api/storyboards", headers=self.auth("not-a-token"))
        self.assertEqual(bad.status_code, 401)

    # Round trip
    def test_put_get_and_list(self):
        board = new_board()
        r = self.put(board)
        self.assertEqual((r.status_code, r.get_json()["status"]), (200, "saved"))

        got = self.get(board.storyboard_id).get_json()["storyboard"]
        self.assertEqual(got["title"], "Novel")
        self.assertEqual([e["title"] for e in got["elements"]], ["Hero", "Town"])
        self.assertEqual((got["elements"][0]["x"], got["elements"][0]["y"]), (10, 20))
        self.assertEqual(got["links"][0]["relationship"], "lives in")

        listing = self.client.get("/api/storyboards", headers=self.auth(self.ann)).get_json()
        self.assertEqual([s["storyboard_id"] for s in listing["storyboards"]], [board.storyboard_id])
        self.assertEqual(listing["deleted"], [])

    def test_the_owner_comes_from_the_login_not_the_request(self):
        board = new_board()
        self.put(board, owner_id="someone-else")
        self.assertEqual(self.get(board.storyboard_id).status_code, 200)
        self.assertEqual(self.get(board.storyboard_id, self.bob).status_code, 404)

    def test_browser_style_timestamps_are_accepted(self):
        board = new_board()
        r = self.put(board, last_modified="2026-01-02T03:04:05.123Z", created_date="2026-01-01T00:00:00.000Z")
        self.assertEqual(r.status_code, 200)

    # Privacy
    def test_users_cannot_see_or_change_each_others_storyboards(self):
        board = new_board()
        self.put(board)
        self.assertEqual(self.get(board.storyboard_id, self.bob).status_code, 404)
        self.assertEqual(self.client.get("/api/storyboards", headers=self.auth(self.bob)
                                         ).get_json()["storyboards"], [])
        self.assertEqual(self.put(board, self.bob, title="Mine now").status_code, 409)
        self.assertEqual(self.client.delete(f"/api/storyboards/{board.storyboard_id}",
                                            headers=self.auth(self.bob)).status_code, 204)
        self.assertEqual(self.get(board.storyboard_id).get_json()["storyboard"]["title"], "Novel")

    # Conflicts
    def test_stale_upload_gets_the_newer_cloud_copy(self):
        board = new_board()
        board.last_modified = now()
        self.put(board)
        r = self.put(board, title="Stale", last_modified=(board.last_modified - timedelta(minutes=1)).isoformat())
        self.assertEqual(r.status_code, 409)
        body = r.get_json()
        self.assertEqual((body["status"], body["storyboard"]["title"]), ("newer", "Novel"))

    def test_delete_then_stale_edit_then_newer_edit(self):
        board = new_board()
        board.last_modified = now() - timedelta(minutes=5)
        self.put(board)
        self.assertEqual(self.client.delete(f"/api/storyboards/{board.storyboard_id}",
                                            headers=self.auth(self.ann)).status_code, 204)
        self.assertEqual(self.get(board.storyboard_id).status_code, 404)
        listing = self.client.get("/api/storyboards", headers=self.auth(self.ann)).get_json()
        self.assertEqual([d["storyboard_id"] for d in listing["deleted"]], [board.storyboard_id])

        self.assertEqual(self.put(board).status_code, 410)             # edit older than the delete
        r = self.put(board, last_modified=(now() + timedelta(seconds=30)).isoformat())
        self.assertEqual(r.status_code, 200)                           # edited after: restored
        self.assertEqual(self.get(board.storyboard_id).status_code, 200)

    def test_deleting_twice_or_deleting_nothing_is_fine(self):
        for _ in range(2):
            r = self.client.delete("/api/storyboards/never-existed", headers=self.auth(self.ann))
            self.assertEqual(r.status_code, 204)

    # Bad input
    def test_malformed_storyboards_are_rejected(self):
        board = new_board()
        element = board.to_dict()["elements"][0]
        cases = {
            "wrong id in body": dict(storyboard_id="other"),
            "blank title": dict(title="   "),
            "title not text": dict(title=5),
            "missing title": dict(title=None),
            "bad timestamp": dict(last_modified="yesterday"),
            "elements not a list": dict(elements="nope"),
            "unknown element type": dict(elements=[{**element, "type": "dragon"}]),
            "blank element title": dict(elements=[{**element, "title": ""}]),
            "bad position": dict(elements=[{**element, "x": "left"}]),
            "link to nothing": dict(links=[{"link_id": "l1", "source_element_id": element["element_id"],
                                            "target_element_id": "ghost", "relationship": ""}]),
            "link to itself": dict(links=[{"link_id": "l1", "source_element_id": element["element_id"],
                                           "target_element_id": element["element_id"], "relationship": ""}]),
            "clock far in the future": dict(last_modified=(now() + timedelta(days=30)).isoformat()),
        }
        for name, overrides in cases.items():
            with self.subTest(name):
                r = self.put(board, **overrides)
                self.assertEqual(r.status_code, 400, r.get_json())
                self.assertIn("error", r.get_json())
                self.assertEqual(self.get(board.storyboard_id).status_code, 404)  # nothing saved

    def test_non_json_and_wrong_shapes_are_rejected(self):
        board = new_board()
        for kwargs in ({"data": "not json", "content_type": "application/json"},
                       {"json": ["list"]}, {"json": {"storyboard": "text"}}, {"json": {}}):
            r = self.client.put(f"/api/storyboards/{board.storyboard_id}",
                                headers=self.auth(self.ann), **kwargs)
            self.assertEqual(r.status_code, 400)

    def test_an_element_id_from_another_storyboard_is_rejected(self):
        first = new_board()
        self.put(first)
        second = new_board("Second")
        clash = second.to_dict()
        clash["elements"][0]["element_id"] = first.to_dict()["elements"][0]["element_id"]
        clash["links"] = []
        r = self.client.put(f"/api/storyboards/{second.storyboard_id}",
                            json={"storyboard": clash}, headers=self.auth(self.bob))
        self.assertEqual(r.status_code, 400)

    # The web app and cross-origin access
    def test_serves_the_web_app_and_only_the_web_app(self):
        index = self.client.get("/")
        self.assertEqual(index.status_code, 200)
        self.assertIn(b"StoryStrings", index.data)
        index.close()
        for name in ("app.js", "style.css"):
            r = self.client.get(f"/{name}")
            self.assertEqual(r.status_code, 200)
            r.close()
        for path in ("/server/app.py", "/../server/app.py", "/README.md", "/web/app.js"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_cors_headers_and_preflight(self):
        r = self.client.options("/api/storyboards", headers={
            "Origin": "null", "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,content-type"})
        self.assertIn(r.status_code, (200, 204))
        self.assertEqual(r.headers["Access-Control-Allow-Origin"], "*")
        self.assertIn("Authorization", r.headers["Access-Control-Allow-Headers"])
        self.assertIn("PUT", r.headers["Access-Control-Allow-Methods"])


if __name__ == "__main__":
    unittest.main()
