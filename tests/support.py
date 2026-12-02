"""Test helpers: a fake network, and "devices" that each have their own local
database but share one real Flask server, to test sync end to end."""
import os
import tempfile
from datetime import timedelta

from auth.auth import AuthService
from data.storyboard_store import StoryboardStore
from data.sync_queue import SyncQueue
from data.user_store import UserStore
from storyboard.storyboard import StoryboardEditor
from sync.account import CloudAccount
from sync.cloud_client import CloudClient, OfflineError
from sync.sync_manager import SyncManager
from server.app import create_app


class Network:
    """Wires devices to one server app, and can be switched off to simulate no connection."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.app = create_app(os.path.join(self.tmp.name, "server.db"))
        self.up = True

    def transport(self):
        client = self.app.test_client()

        def send(method, path, token, body):
            if not self.up:
                raise OfflineError("network is down")
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            response = client.open(path, method=method, json=body, headers=headers)
            return response.status_code, response.get_json(silent=True)

        return send

    def device(self, name="device"):
        return Device(self, name)

    def close(self):
        self.tmp.cleanup()


class Device:
    """One computer running the desktop app's non-visual parts."""

    def __init__(self, network: Network, name: str):
        self.network = network
        self.db_path = os.path.join(network.tmp.name, f"{name}.db")
        self.users = UserStore(self.db_path)
        self.boards = StoryboardStore(self.db_path)
        self.queue = SyncQueue(self.db_path)
        self.auth = AuthService(self.users)
        self.cloud = CloudClient(transport=network.transport())
        self.account = CloudAccount(self.auth, self.users, self.boards, self.queue, self.cloud)
        self.sync = None
        self.editor = StoryboardEditor(
            self.auth, self.boards,
            on_change=lambda b: self.sync and self.sync.queue_change(b),
            on_delete=lambda i: self.sync and self.sync.queue_delete(i),
        )

    def register(self, email="ann@example.com", password="correct horse"):
        return self._started(self.account.register(email, password))

    def login(self, email="ann@example.com", password="correct horse"):
        return self._started(self.account.login(email, password))

    def _started(self, user):
        if self.sync is not None:
            self.sync.close()
        self.sync = SyncManager(self.db_path, user.user_id, self.cloud, self.account.ensure_token)
        return user

    def edit_at(self, storyboard_id, when, title=None):
        """Change a storyboard and stamp it with `when`, so tests control which edit is newer."""
        board = self.boards.get(storyboard_id)
        if title is not None:
            board.title = title
        board.last_modified = when
        self.boards.save(board)
        self.sync.queue_change(board)

    def close(self):
        if self.sync is not None:
            self.sync.close()
        for store in (self.users, self.boards, self.queue):
            store.close()


def later(base, seconds):
    return base + timedelta(seconds=seconds)
