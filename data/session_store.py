"""SQLite persistence for server login sessions.

Only a hash of each session token is stored, so someone who reads the
database cannot use it to log in as another user.
"""
import sqlite3
from datetime import datetime
from typing import NamedTuple, Optional


class SessionRecord(NamedTuple):
    user_id: str
    created_at: datetime
    expires_at: datetime


def _iso(when: datetime) -> str:
    # Fixed-width UTC timestamps, so SQL string comparison matches time order.
    return when.isoformat(timespec="microseconds")


class SessionStore:
    def __init__(self, db_path: str = "storystrings.db"):
        self._conn = sqlite3.connect(db_path)
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS sessions (
                   token_hash TEXT PRIMARY KEY,
                   user_id    TEXT NOT NULL,
                   created_at TEXT NOT NULL,
                   expires_at TEXT NOT NULL
               )"""
        )
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)")
        self._conn.commit()

    def add(self, token_hash: str, user_id: str,
            created_at: datetime, expires_at: datetime) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) "
                "VALUES (?, ?, ?, ?)",
                (token_hash, user_id, _iso(created_at), _iso(expires_at)),
            )

    def get(self, token_hash: str) -> Optional[SessionRecord]:
        row = self._conn.execute(
            "SELECT user_id, created_at, expires_at FROM sessions WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if row is None:
            return None
        return SessionRecord(row[0], datetime.fromisoformat(row[1]),
                             datetime.fromisoformat(row[2]))

    def delete(self, token_hash: str) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def delete_for_user(self, user_id: str) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))

    def delete_expired(self, now: datetime) -> int:
        """Remove sessions that expired at or before `now`; returns how many."""
        with self._conn:
            cur = self._conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (_iso(now),))
        return cur.rowcount

    def close(self) -> None:
        self._conn.close()
