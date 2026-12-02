"""The server's copy of every user's storyboards (FR-3).

It is a StoryboardStore plus a record of deleted storyboards, so a device that
was offline when a storyboard was deleted elsewhere can still find out.
Conflicts use last write wins: the copy with the later `last_modified` is kept.
"""
import sqlite3
from datetime import datetime
from typing import NamedTuple, Optional

from models import Storyboard
from models.utils import now, parse_time

from .storyboard_store import StoryboardOwnerMismatchError, StoryboardStore


class Tombstone(NamedTuple):
    storyboard_id: str
    deleted_at: datetime


class PutResult(NamedTuple):
    status: str                          # "saved" | "newer" | "deleted"
    board: Optional[Storyboard] = None   # "newer": the copy the cloud kept
    deleted_at: Optional[datetime] = None  # "deleted": when it was deleted


class CloudStore(StoryboardStore):
    def __init__(self, db_path: str = "storystrings.db"):
        super().__init__(db_path)
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS deleted_storyboards (
                storyboard_id TEXT PRIMARY KEY,
                owner_id      TEXT NOT NULL,
                deleted_at    TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_deleted_owner ON deleted_storyboards(owner_id);
        """)
        self._conn.commit()

    def put(self, board: Storyboard) -> PutResult:
        """Store a storyboard sent by a client, unless the cloud has something newer.

        Raises StoryboardOwnerMismatchError if the ID belongs to another account.
        """
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            tomb = self._conn.execute(
                "SELECT owner_id, deleted_at FROM deleted_storyboards WHERE storyboard_id = ?",
                (board.storyboard_id,),
            ).fetchone()
            if tomb is not None:
                if tomb[0] != board.owner_id:
                    raise StoryboardOwnerMismatchError(board.storyboard_id)
                deleted_at = parse_time(tomb[1])
                if deleted_at > board.last_modified:
                    self._conn.rollback()          # the delete happened after this edit
                    return PutResult("deleted", deleted_at=deleted_at)
                self._conn.execute("DELETE FROM deleted_storyboards WHERE storyboard_id = ?",
                                   (board.storyboard_id,))   # edited after the delete: bring it back

            row = self._conn.execute(
                "SELECT owner_id, last_modified FROM storyboards WHERE storyboard_id = ?",
                (board.storyboard_id,),
            ).fetchone()
            if row is not None:
                if row[0] != board.owner_id:
                    raise StoryboardOwnerMismatchError(board.storyboard_id)
                if parse_time(row[1]) > board.last_modified:
                    self._conn.rollback()
                    return PutResult("newer", board=self.get(board.storyboard_id))
            self._write(board)
            self._conn.commit()
            return PutResult("saved")
        except BaseException:
            self._conn.rollback()
            raise

    def get_for_owner(self, owner_id: str, storyboard_id: str) -> Optional[Storyboard]:
        """The storyboard, or None if it does not exist or is someone else's."""
        board = self.get(storyboard_id)
        return board if board is not None and board.owner_id == owner_id else None

    def delete_for_owner(self, owner_id: str, storyboard_id: str) -> bool:
        """Delete a storyboard and remember that it was deleted.
        Returns False (and changes nothing) if it is missing or someone else's."""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            row = self._conn.execute(
                "SELECT owner_id FROM storyboards WHERE storyboard_id = ?", (storyboard_id,)
            ).fetchone()
            if row is None or row[0] != owner_id:
                self._conn.rollback()
                return False
            self._conn.execute("DELETE FROM storyboards WHERE storyboard_id = ?", (storyboard_id,))
            self._conn.execute(
                "INSERT OR REPLACE INTO deleted_storyboards (storyboard_id, owner_id, deleted_at) "
                "VALUES (?, ?, ?)",
                (storyboard_id, owner_id, now().isoformat()),
            )
            self._conn.commit()
            return True
        except BaseException:
            self._conn.rollback()
            raise

    def deleted_for_owner(self, owner_id: str) -> list[Tombstone]:
        rows = self._conn.execute(
            "SELECT storyboard_id, deleted_at FROM deleted_storyboards WHERE owner_id = ?",
            (owner_id,),
        ).fetchall()
        return [Tombstone(r[0], parse_time(r[1])) for r in rows]
