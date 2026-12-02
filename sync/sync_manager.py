"""Cloud sync for the desktop app (FR-3, NFR-2).

Edits are always saved to the local database first, so the app works with no
connection. Every change is also written to the sync queue (data/sync_queue.py).
A sync run then:

  1. sends the queued changes to the server (PUT / DELETE),
  2. downloads storyboards that are new or newer in the cloud, and removes
     ones that were deleted on another device,
  3. sends anything that step found had been missed.

Conflicts use last write wins: when both sides changed the same storyboard,
the copy with the later `last_modified` is kept.

SyncEngine does one run. SyncManager is what the UI uses: it records changes,
and runs the engine on a background thread so the window never freezes.
"""
import queue as thread_queue
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

from data.storyboard_store import StoryboardStore
from data.sync_queue import DELETE, SyncQueue
from models import Storyboard
from models.utils import now

from .cloud_client import (AuthRequiredError, CloudClient, CloudError, OfflineError,
                           ServerError)

# EnsureToken(refresh) makes sure the client holds a valid login token, logging
# in again if needed. It raises OfflineError / AuthRequiredError / CloudError.
EnsureToken = Callable[[bool], None]


@dataclass
class SyncResult:
    ok: bool = True
    error: Optional[str] = None        # None | "offline" | "auth" | "error"
    detail: str = ""                   # message for the "error" case
    pushed: list[str] = field(default_factory=list)      # sent to the cloud
    pulled: list[str] = field(default_factory=list)      # new or newer in the cloud, now local
    deleted: list[str] = field(default_factory=list)     # deleted on another device, now gone here
    conflicts: list[str] = field(default_factory=list)   # local edits replaced by a newer cloud copy
    failed: dict[str, str] = field(default_factory=dict)  # storyboard_id -> why the server refused it
    pending: int = 0                   # changes still waiting to be sent

    @property
    def changed_ids(self) -> set[str]:
        """Storyboards whose local contents changed because of this run."""
        return set(self.pulled) | set(self.deleted) | set(self.conflicts)


class SyncEngine:
    """One sync run for one user. Uses the connections it is given, so create
    it on the thread that will run it."""

    def __init__(self, user_id: str, local: StoryboardStore, queue: SyncQueue,
                 cloud: CloudClient):
        self.user_id = user_id
        self._local = local
        self._queue = queue
        self._cloud = cloud

    def sync(self) -> SyncResult:
        result = SyncResult()
        try:
            self._push(result)
            self._pull(result)
            if self._queue.count(self.user_id):
                self._push(result)         # things pull found had been missed
        except OfflineError:
            result.ok, result.error = False, "offline"
        except AuthRequiredError:
            result.ok, result.error = False, "auth"
        except CloudError as e:
            result.ok, result.error, result.detail = False, "error", str(e)
        if result.ok and result.failed:
            result.ok, result.error = False, "error"
            result.detail = next(iter(result.failed.values()))
        result.pending = self._queue.count(self.user_id)
        return result

    # 1. Send local changes
    def _push(self, result: SyncResult) -> None:
        for change in self._queue.pending(self.user_id):
            if change.storyboard_id in result.failed:
                continue                     # already refused during this run
            try:
                self._push_one(change, result)
            except ServerError as e:
                # The server refused this storyboard. Keep it queued, but do not let it
                # stop the others from syncing.
                result.failed[change.storyboard_id] = str(e)

    def _push_one(self, change, result: SyncResult) -> None:
        if change.op == DELETE:
            self._cloud.delete_storyboard(change.storyboard_id)
            self._queue.done(change)
            return

        board = self._local.get(change.storyboard_id)
        if board is None or board.owner_id != self.user_id:
            self._queue.done(change)         # deleted since it was queued
            return
        outcome = self._cloud.put_storyboard(board)
        if outcome.status == "saved":
            result.pushed.append(board.storyboard_id)
        elif outcome.status == "newer":
            # Someone edited it more recently on another device: theirs wins.
            if SyncManager.resolve_conflict(board, outcome.board) is outcome.board:
                if self._local.replace_if_unchanged(outcome.board, board.last_modified):
                    result.conflicts.append(board.storyboard_id)
        elif outcome.status == "deleted":
            # Deleted on another device after this edit: the delete wins.
            current = self._local.get(board.storyboard_id)
            if current is not None and current.last_modified == board.last_modified:
                self._local.delete(board.storyboard_id)
                result.deleted.append(board.storyboard_id)
        self._queue.done(change)             # no-op if it changed again meanwhile

    # 2. Bring in cloud changes
    def _pull(self, result: SyncResult) -> None:
        index = self._cloud.list_storyboards()
        waiting = {c.storyboard_id for c in self._queue.pending(self.user_id)}

        remote_ids = set()
        for summary in index.storyboards:
            sid = summary.storyboard_id
            remote_ids.add(sid)
            local = self._local.get(sid)
            if local is not None and local.owner_id != self.user_id:
                continue
            if sid in waiting:
                continue                         # our own change goes first
            if local is None:
                self._download(sid, None, result)
            elif summary.last_modified > local.last_modified:
                self._download(sid, local.last_modified, result)
            elif summary.last_modified < local.last_modified:
                self._queue.put(self.user_id, sid)    # the cloud missed an edit

        deleted_ids = set()
        for tomb in index.deleted:
            sid = tomb.storyboard_id
            deleted_ids.add(sid)
            local = self._local.get(sid)
            if local is None or local.owner_id != self.user_id or sid in remote_ids or sid in waiting:
                continue
            if local.last_modified > tomb.deleted_at:
                self._queue.put(self.user_id, sid)    # edited after the delete: bring it back
            else:
                self._local.delete(sid)
                result.deleted.append(sid)

        # Storyboards the cloud has never heard of (made offline, or before sync existed).
        for summary in self._local.list_for_owner(self.user_id):
            sid = summary.storyboard_id
            if sid not in remote_ids and sid not in deleted_ids and sid not in waiting:
                self._queue.put(self.user_id, sid)

    def _download(self, storyboard_id: str, expected: Optional[datetime],
                  result: SyncResult) -> None:
        board = self._cloud.get_storyboard(storyboard_id)
        if board is None or board.owner_id != self.user_id:
            return
        # Not saved if the user edited it while this was downloading; the next run sorts it out.
        if self._local.replace_if_unchanged(board, expected):
            result.pulled.append(storyboard_id)


class SyncManager:
    """What the UI uses: records changes and syncs in the background.

    Create it on the UI thread. queue_change / queue_delete are meant to be
    passed to StoryboardEditor and ExportService as their `on_change` /
    `on_delete` hooks.
    """

    def __init__(self, db_path: str, user_id: str, cloud: CloudClient,
                 ensure_token: Optional[EnsureToken] = None):
        self.db_path = db_path
        self.user_id = user_id
        self.cloud = cloud
        self.sync_status: str = "idle"     # idle | pending | syncing | synced | offline | signed_out | error
        self.last_sync: Optional[datetime] = None
        self.last_result: Optional[SyncResult] = None
        self._ensure_token = ensure_token
        self._queue = SyncQueue(db_path)   # the UI thread's connection
        self._results: "thread_queue.Queue[SyncResult]" = thread_queue.Queue()
        self._thread: Optional[threading.Thread] = None

    # Recording changes
    def queue_change(self, board: Storyboard) -> None:
        """Remember that a storyboard was created or changed."""
        self._queue.put(board.owner_id, board.storyboard_id)
        if self.sync_status in ("idle", "synced"):
            self.sync_status = "pending"

    def queue_delete(self, storyboard_id: str) -> None:
        """Remember that a storyboard was deleted."""
        self._queue.delete(self.user_id, storyboard_id)
        if self.sync_status in ("idle", "synced"):
            self.sync_status = "pending"

    def pending_count(self) -> int:
        return self._queue.count(self.user_id)

    # Syncing
    @property
    def is_syncing(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def sync_in_background(self) -> bool:
        """Start a sync run on another thread. False if one is already running."""
        if self.is_syncing:
            return False
        self.sync_status = "syncing"
        self._thread = threading.Thread(target=lambda: self._results.put(self._run()),
                                        name="storystrings-sync", daemon=True)
        self._thread.start()
        return True

    def poll(self) -> Optional[SyncResult]:
        """The result of a finished background run, if there is one (call from the UI thread)."""
        try:
            result = self._results.get_nowait()
        except thread_queue.Empty:
            return None
        self._finish(result)
        return result

    def sync_now(self) -> SyncResult:
        """Sync and wait for it to finish."""
        if self._thread is not None:
            self._thread.join()
        result = self._run()
        self._finish(result)
        return result

    def close(self) -> None:
        if self._thread is not None:
            self._thread.join(timeout=2)
        self._queue.close()

    @staticmethod
    def resolve_conflict(local: Storyboard, remote: Storyboard) -> Storyboard:
        """Last write wins: the storyboard edited most recently is the one kept."""
        return local if local.last_modified >= remote.last_modified else remote

    # Internals
    def _finish(self, result: SyncResult) -> None:
        self.last_result = result
        if result.ok:
            self.last_sync = now()
            self.sync_status = "synced" if result.pending == 0 else "pending"
        else:
            self.sync_status = {"offline": "offline", "auth": "signed_out"}.get(result.error, "error")

    def _run(self) -> SyncResult:
        """One run with its own database connections (SQLite connections are per thread)."""
        local = StoryboardStore(self.db_path)
        queue = SyncQueue(self.db_path)
        try:
            result = self._attempt(local, queue, refresh=False)
            if result.error == "auth" and self._ensure_token is not None:
                result = self._attempt(local, queue, refresh=True)   # token expired: log in again
            return result
        except Exception as e:                       # never let a sync bug kill the thread silently
            return SyncResult(ok=False, error="error", detail=str(e),
                              pending=queue.count(self.user_id))
        finally:
            local.close()
            queue.close()

    def _attempt(self, local: StoryboardStore, queue: SyncQueue, refresh: bool) -> SyncResult:
        try:
            if self._ensure_token is not None:
                self._ensure_token(refresh)
            return SyncEngine(self.user_id, local, queue, self.cloud).sync()
        except OfflineError:
            return SyncResult(ok=False, error="offline", pending=queue.count(self.user_id))
        except AuthRequiredError:
            return SyncResult(ok=False, error="auth", pending=queue.count(self.user_id))
        except CloudError as e:
            return SyncResult(ok=False, error="error", detail=str(e),
                              pending=queue.count(self.user_id))
