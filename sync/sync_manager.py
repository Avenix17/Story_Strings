from datetime import datetime
from typing import Callable, Optional

from models import Storyboard


class SyncManager:
    """Client-side sync: queues offline changes and pushes them to the cloud."""

    def __init__(self):
        self.sync_status: str = "idle"        # idle | syncing | offline | error
        self.last_sync: Optional[datetime] = None
        self._pending: dict[str, Storyboard] = {}   # storyboard_id -> latest copy

    def queue_change(self, board: Storyboard) -> None:
        """Remember a changed storyboard until it can be synced."""
        self._pending[board.storyboard_id] = board
        self.sync_status = "offline"

    def sync_to_cloud(self, push: Callable[[dict], Optional[dict]]) -> bool:
        """Send every queued storyboard using `push(board_dict)`.

        `push` is supplied by the networking layer. It returns the cloud's
        copy (a dict) if the cloud has a conflicting newer version, else None.
        Returns True if everything synced.
        """
        self.sync_status = "syncing"
        try:
            for board_id, local in list(self._pending.items()):
                remote_data = push(local.to_dict())
                if remote_data is not None:
                    self.resolve_conflict(local, Storyboard.from_dict(remote_data))
                del self._pending[board_id]
        except Exception:
            self.sync_status = "error"
            return False
        self.last_sync = datetime.now()
        self.sync_status = "idle"
        return True

    def resolve_conflict(self, local: Storyboard, remote: Storyboard) -> Storyboard:
        """Last write wins so that there are no conflicts."""
        return local if local.last_modified >= remote.last_modified else remote