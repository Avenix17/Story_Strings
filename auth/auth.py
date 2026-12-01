"""AuthService: registration, login, and the current session (FR-2, US-2)."""
import base64
import hashlib
import hmac
import os
import re
import secrets
from functools import cache
from typing import Optional

from data.user_store import DuplicateEmailError, UserStore
from models import User

MIN_PASSWORD_LENGTH = 8
# scrypt is slow on purpose; a cap stops huge "passwords" from tying up the server.
MAX_PASSWORD_LENGTH = 1024
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# scrypt parameters (stdlib, no extra dependency). They are stored in the hash
# string so they can be raised later without breaking existing accounts.
_N, _R, _P = 2**14, 8, 1


class AuthError(Exception):
    """Base class; the message is safe to show to the user."""


class InvalidInputError(AuthError):
    pass


class EmailTakenError(AuthError):
    pass


class InvalidCredentialsError(AuthError):
    pass


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return "scrypt${}${}${}${}${}".format(
        _N, _R, _P,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        actual = hashlib.scrypt(
            password.encode(), salt=salt, n=int(n), r=int(r), p=int(p), dklen=len(expected)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


@cache
def _dummy_hash() -> str:
    """A real hash to check against when the email is unknown, so a failed
    login takes the same time whether or not the account exists."""
    return hash_password(secrets.token_urlsafe(16))


class AuthService:
    def __init__(self, store: UserStore):
        self._store = store
        self._current_user: Optional[User] = None
        self.session_token: Optional[str] = None

    @staticmethod
    def _normalize_email(email: str) -> str:
        return email.strip().lower()

    def register(self, email: str, password: str) -> User:
        email = self._normalize_email(email)
        if not _EMAIL_RE.match(email):
            raise InvalidInputError("Please enter a valid email address.")
        if len(password) < MIN_PASSWORD_LENGTH:
            raise InvalidInputError(
                f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
            )
        if len(password) > MAX_PASSWORD_LENGTH:
            raise InvalidInputError(
                f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
            )
        user = User(email=email, password_hash=hash_password(password))
        try:
            self._store.add(user)
        except DuplicateEmailError:
            raise EmailTakenError("An account with that email already exists.") from None
        return user

    def verify_credentials(self, email: str, password: str) -> User:
        """Check an email and password without starting a session.

        The server uses this (it tracks sessions with SessionManager);
        the desktop app uses login(), which also remembers the user.
        """
        # Same error, and roughly the same time, for an unknown email and a
        # wrong password, so accounts cannot be probed.
        failed = InvalidCredentialsError("Incorrect email or password.")
        if len(password) > MAX_PASSWORD_LENGTH:
            raise failed
        user = self._store.get_by_email(self._normalize_email(email))
        if user is None:
            verify_password(password, _dummy_hash())
            raise failed
        if not verify_password(password, user.password_hash):
            raise failed
        return user

    def login(self, email: str, password: str) -> User:
        user = self.verify_credentials(email, password)
        user.is_online = True
        self._current_user = user
        self.session_token = secrets.token_urlsafe(32)
        return user

    def logout(self) -> None:
        if self._current_user:
            self._current_user.is_online = False
        self._current_user = None
        self.session_token = None

    def current_user(self) -> Optional[User]:
        return self._current_user

    def require_user(self) -> User:
        if self._current_user is None:
            raise InvalidCredentialsError("You must be logged in.")
        return self._current_user
