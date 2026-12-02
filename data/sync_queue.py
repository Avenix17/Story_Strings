"""The list of local changes that still have to reach the cloud (FR-3, NFR-2).

It lives in the local database, so edits made offline are not lost when the
app is closed. Each storyboard appears at most once, as either a "put"
(create or change) or a "delete"; the cloud always gets the latest copy.

Every entry has a `seq` number. A sync run only removes an entry if its `seq`
is still the one it sent, so a change made while the upload was in progress
stays queued instead of being forgotten.
"""
import sqlite3
from typing import NamedTuple

PUT = "put"
DELETE = "delete"


class PendingChange(NamedTuple):
    storyboard_id: str
    owner_id: str
    op: str          # PUT or DELETE
    seq: int


class SyncQueue:
    def __init__(self, db_path: str = "storystrings.db"):
        self._conn = sqlite3.connect(db_path, timeout=10)
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS sync_queue (
                   storyboard_id TEXT PRIMARY KEY,
                   owner_id      TEXT NOT NULL,
                   op            TEXT NOT NULL,
                   seq           INTEGER NOT NULL
               )"""
        )
        self._conn.commit()

    def put(self, owner_id: str, storyboard_id: str) -> None:
        """Remember that a storyboard was created or changed."""
        self._set(owner_id, storyboard_id, PUT)

    def delete(self, owner_id: str, storyboard_id: str) -> None:
        """Remember that a storyboard was deleted."""
        self._set(owner_id, storyboard_id, DELETE)

    def _set(self, owner_id: str, storyboard_id: str, op: str) -> None:
        with self._conn:
            self._conn.execute(
                """INSERT OR REPLACE INTO sync_queue (storyboard_id, owner_id, op, seq)
                   VALUES (?, ?, ?, (SELECT COALESCE(MAX(seq), 0) + 1 FROM sync_queue))""",
                (storyboard_id, owner_id, op),
            )

    def pending(self, owner_id: str) -> list[PendingChange]:
        rows = self._conn.execute(
            "SELECT storyboard_id, owner_id, op, seq FROM sync_queue "
            "WHERE owner_id = ? ORDER BY seq",
            (owner_id,),
        ).fetchall()
        return [PendingChange(*r) for r in rows]

    def count(self, owner_id: str) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM sync_queue WHERE owner_id = ?", (owner_id,)
        ).fetchone()[0]

    def done(self, change: PendingChange) -> None:
        """The cloud has this change. Does nothing if it was changed again since."""
        with self._conn:
            self._conn.execute(
                "DELETE FROM sync_queue WHERE storyboard_id = ? AND seq = ?",
                (change.storyboard_id, change.seq),
            )

    def reassign_owner(self, old_owner_id: str, new_owner_id: str) -> None:
        with self._conn:
            self._conn.execute("UPDATE sync_queue SET owner_id = ? WHERE owner_id = ?",
                               (new_owner_id, old_owner_id))

    def close(self) -> None:
        self._conn.close()
