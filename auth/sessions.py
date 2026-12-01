"""Server-side login sessions (FR-2, US-3).

After a successful login the server hands the client a random bearer token.
The client sends it with every request ("Authorization: Bearer <token>"),
and the server looks it up here to find out who is asking. Tokens expire,
and only their SHA-256 hash is stored.
"""
import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Callable, Optional

from data.session_store import SessionStore
from data.user_store import UserStore
from models import User
from models.utils import now

DEFAULT_LIFETIME = timedelta(days=7)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class SessionManager:
    def __init__(self, sessions: SessionStore, users: UserStore,
                 lifetime: timedelta = DEFAULT_LIFETIME,
                 clock: Callable[[], datetime] = now):
        self._sessions = sessions
        self._users = users
        self._lifetime = lifetime
        self._clock = clock

    def start(self, user: User) -> tuple[str, datetime]:
        """Open a session for `user`; returns (token, expires_at)."""
        token = secrets.token_urlsafe(32)
        created = self._clock()
        expires = created + self._lifetime
        self._sessions.add(_hash(token), user.user_id, created, expires)
        return token, expires

    def user_for(self, token: Optional[str]) -> Optional[User]:
        """The user a token belongs to, or None if it is unknown or expired."""
        if not token:
            return None
        token_hash = _hash(token)
        record = self._sessions.get(token_hash)
        if record is None:
            return None
        if record.expires_at <= self._clock():
            self._sessions.delete(token_hash)
            return None
        user = self._users.get_by_id(record.user_id)
        if user is None:  # account was deleted
            self._sessions.delete(token_hash)
        return user

    def end(self, token: str) -> None:
        """Log out this one session."""
        self._sessions.delete(_hash(token))

    def end_all(self, user_id: str) -> None:
        """Log the user out everywhere (every device)."""
        self._sessions.delete_for_user(user_id)

    def purge_expired(self) -> int:
        return self._sessions.delete_expired(self._clock())
