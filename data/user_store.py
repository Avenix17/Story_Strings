"""SQLite persistence for User accounts (the only place password hashes are stored)."""
import sqlite3
from typing import Optional

from models import User


class DuplicateEmailError(Exception):
    pass


class UserStore:
    def __init__(self, db_path: str = "storystrings.db"):
        self._conn = sqlite3.connect(db_path)
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS users (
                   user_id TEXT PRIMARY KEY,
                   email TEXT NOT NULL UNIQUE,
                   password_hash TEXT NOT NULL
               )"""
        )
        self._conn.commit()

    def add(self, user: User) -> None:
        try:
            self._conn.execute(
                "INSERT INTO users (user_id, email, password_hash) VALUES (?, ?, ?)",
                (user.user_id, user.email, user.password_hash),
            )
            self._conn.commit()
        except sqlite3.IntegrityError:
            raise DuplicateEmailError(user.email) from None

    def get_by_email(self, email: str) -> Optional[User]:
        row = self._conn.execute(
            "SELECT user_id, email, password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
        return self._row_to_user(row)

    def get_by_id(self, user_id: str) -> Optional[User]:
        row = self._conn.execute(
            "SELECT user_id, email, password_hash FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        return self._row_to_user(row)

    def link_to_cloud(self, email: str, user_id: str, password_hash: str) -> None:
        """Make this device's account for `email` use the cloud account's user ID.

        The ID has to match so that storyboards belong to the same user on
        every device. Creates the account if this device does not have it yet.
        """
        with self._conn:
            cur = self._conn.execute(
                "UPDATE users SET user_id = ?, password_hash = ? WHERE email = ?",
                (user_id, password_hash, email),
            )
            if cur.rowcount == 0:
                self._conn.execute(
                    "INSERT INTO users (user_id, email, password_hash) VALUES (?, ?, ?)",
                    (user_id, email, password_hash),
                )

    def delete(self, user_id: str) -> None:
        self._conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    @staticmethod
    def _row_to_user(row) -> Optional[User]:
        if row is None:
            return None
        return User(user_id=row[0], email=row[1], password_hash=row[2])
