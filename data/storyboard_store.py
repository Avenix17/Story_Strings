"""SQLite persistence for Storyboards, their StoryElements, and ElementLinks."""
import sqlite3
from datetime import datetime
from typing import NamedTuple, Optional

from models import ElementLink, ElementType, StoryElement, Storyboard
from models.utils import parse_time

_SCHEMA = """
CREATE TABLE IF NOT EXISTS storyboards (
    storyboard_id TEXT PRIMARY KEY,
    owner_id      TEXT NOT NULL,
    title         TEXT NOT NULL,
    created_date  TEXT NOT NULL,
    last_modified TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_storyboards_owner ON storyboards(owner_id);

CREATE TABLE IF NOT EXISTS elements (
    element_id    TEXT PRIMARY KEY,
    storyboard_id TEXT NOT NULL REFERENCES storyboards(storyboard_id) ON DELETE CASCADE,
    position      INTEGER NOT NULL,
    title         TEXT NOT NULL,
    description   TEXT NOT NULL,
    type          TEXT NOT NULL,
    x             REAL,
    y             REAL
);
CREATE INDEX IF NOT EXISTS idx_elements_board ON elements(storyboard_id);

CREATE TABLE IF NOT EXISTS links (
    link_id           TEXT PRIMARY KEY,
    storyboard_id     TEXT NOT NULL REFERENCES storyboards(storyboard_id) ON DELETE CASCADE,
    position          INTEGER NOT NULL,
    source_element_id TEXT NOT NULL REFERENCES elements(element_id) ON DELETE CASCADE,
    target_element_id TEXT NOT NULL REFERENCES elements(element_id) ON DELETE CASCADE,
    relationship      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_links_board ON links(storyboard_id);
"""


class StoryboardOwnerMismatchError(Exception):
    """Raised when saving would overwrite a storyboard that belongs to someone else."""


class StoryboardSummary(NamedTuple):
    """Lightweight row for listing a user's storyboards (no elements or links)."""
    storyboard_id: str
    title: str
    last_modified: datetime


class StoryboardStore:
    def __init__(self, db_path: str = "storystrings.db"):
        self._conn = sqlite3.connect(db_path)
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        self._upgrade_schema()
        self._conn.commit()

    def _upgrade_schema(self) -> None:
        """Add the board-position columns to databases created before they existed."""
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(elements)")}
        for name in ("x", "y"):
            if name not in columns:
                self._conn.execute(f"ALTER TABLE elements ADD COLUMN {name} REAL")

    def save(self, board: Storyboard) -> None:
        """Insert or fully replace a storyboard, its elements, and its links.

        Runs as one transaction, so a failed save leaves the previous version intact.
        """
        with self._conn:
            self._write(board)

    def _write(self, board: Storyboard) -> None:
        """The statements behind save(); the caller provides the transaction."""
        cur = self._conn.execute(
            """INSERT INTO storyboards
                   (storyboard_id, owner_id, title, created_date, last_modified)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(storyboard_id) DO UPDATE SET
                   title = excluded.title,
                   last_modified = excluded.last_modified
               WHERE storyboards.owner_id = excluded.owner_id""",
            (board.storyboard_id, board.owner_id, board.title,
             board.created_date.isoformat(), board.last_modified.isoformat()),
        )
        if cur.rowcount == 0:
            raise StoryboardOwnerMismatchError(board.storyboard_id)

        self._conn.execute("DELETE FROM links WHERE storyboard_id = ?", (board.storyboard_id,))
        self._conn.execute("DELETE FROM elements WHERE storyboard_id = ?", (board.storyboard_id,))
        self._conn.executemany(
            """INSERT INTO elements
                   (element_id, storyboard_id, position, title, description, type, x, y)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [(e.element_id, board.storyboard_id, i, e.title, e.description,
              e.type.value, e.x, e.y)
             for i, e in enumerate(board.elements.values())],
        )
        self._conn.executemany(
            """INSERT INTO links
                   (link_id, storyboard_id, position, source_element_id,
                    target_element_id, relationship)
               VALUES (?, ?, ?, ?, ?, ?)""",
            [(l.link_id, board.storyboard_id, i, l.source_element_id,
              l.target_element_id, l.relationship)
             for i, l in enumerate(board.links)],
        )

    def replace_if_unchanged(self, board: Storyboard,
                             expected: Optional[datetime]) -> bool:
        """Save `board` only if the stored copy still has the `last_modified`
        the caller read earlier (`None` = it must not exist yet).

        Sync uses this to apply a cloud copy without wiping out an edit the
        user made while the download was in progress. Returns False (and
        saves nothing) if the stored copy changed in the meantime.
        """
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            row = self._conn.execute(
                "SELECT last_modified FROM storyboards WHERE storyboard_id = ?",
                (board.storyboard_id,),
            ).fetchone()
            current = parse_time(row[0]) if row else None
            if current != expected:
                self._conn.rollback()
                return False
            self._write(board)
            self._conn.commit()
            return True
        except BaseException:
            self._conn.rollback()
            raise

    def reassign_owner(self, old_owner_id: str, new_owner_id: str) -> None:
        """Hand every storyboard of one account to another (used when a local
        account is linked to its cloud account and gets the cloud's user ID)."""
        with self._conn:
            self._conn.execute("UPDATE storyboards SET owner_id = ? WHERE owner_id = ?",
                               (new_owner_id, old_owner_id))

    def get(self, storyboard_id: str) -> Optional[Storyboard]:
        row = self._conn.execute(
            """SELECT storyboard_id, owner_id, title, created_date, last_modified
               FROM storyboards WHERE storyboard_id = ?""",
            (storyboard_id,),
        ).fetchone()
        if row is None:
            return None
        board = Storyboard(
            storyboard_id=row[0],
            owner_id=row[1],
            title=row[2],
            created_date=datetime.fromisoformat(row[3]),
            last_modified=datetime.fromisoformat(row[4]),
        )
        for element_id, title, description, type_, x, y in self._conn.execute(
            """SELECT element_id, title, description, type, x, y FROM elements
               WHERE storyboard_id = ? ORDER BY position""",
            (storyboard_id,),
        ):
            board.elements[element_id] = StoryElement(
                title=title, type=ElementType(type_),
                description=description, element_id=element_id, x=x, y=y,
            )
        board.links = [
            ElementLink(source_element_id=src, target_element_id=tgt,
                        relationship=rel, link_id=link_id)
            for link_id, src, tgt, rel in self._conn.execute(
                """SELECT link_id, source_element_id, target_element_id, relationship
                   FROM links WHERE storyboard_id = ? ORDER BY position""",
                (storyboard_id,),
            )
        ]
        return board

    def list_for_owner(self, owner_id: str) -> list[StoryboardSummary]:
        """The owner's storyboards, most recently modified first."""
        rows = self._conn.execute(
            """SELECT storyboard_id, title, last_modified FROM storyboards
               WHERE owner_id = ? ORDER BY last_modified DESC""",
            (owner_id,),
        ).fetchall()
        return [StoryboardSummary(r[0], r[1], datetime.fromisoformat(r[2])) for r in rows]

    def delete(self, storyboard_id: str) -> None:
        """Delete a storyboard; its elements and links go with it (ON DELETE CASCADE)."""
        with self._conn:
            self._conn.execute("DELETE FROM storyboards WHERE storyboard_id = ?", (storyboard_id,))

    def close(self) -> None:
        self._conn.close()
