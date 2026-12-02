"""Signing in on the desktop: the server is the source of truth for accounts
(US-3: the same account on every device), but the app still works offline.

  * Register / log in go to the server first. On success the device keeps a
    local copy of the account (with the server's user ID and a local password
    hash), so you can still sign in later with no connection.
  * With no connection, login falls back to that local copy. The password is
    then kept in memory only, for this session, so sync can sign in to the
    cloud as soon as the connection returns. It is never written to disk.
  * An account made before the server existed, or while offline, is created in
    the cloud the first time you sign in online, and its storyboards move over
    to the cloud account's user ID.
"""
from typing import Optional

from auth.auth import (AuthError, AuthService, EmailTakenError, InvalidCredentialsError,
                       InvalidInputError, hash_password)
from data.storyboard_store import StoryboardStore
from data.sync_queue import SyncQueue
from data.user_store import UserStore
from models import User

from .cloud_client import AuthRequiredError, CloudClient, CloudError, OfflineError, ServerError


class CloudAccount:
    def __init__(self, auth: AuthService, users: UserStore, boards: StoryboardStore,
                 queue: SyncQueue, cloud: CloudClient):
        self._auth = auth
        self._users = users
        self._boards = boards
        self._queue = queue
        self.cloud = cloud
        self.online = False                    # did the last login reach the server?
        self._password: Optional[str] = None   # memory only; see the module docstring

    # Accounts
    def register(self, email: str, password: str) -> User:
        """Create an account and log in. With no connection, the account is
        created on this device only and moves to the cloud at the next online login."""
        try:
            self.cloud.register(email, password)
        except OfflineError:
            self._auth.register(email, password)
            return self._login_offline(email, password)
        except ServerError as e:
            raise _auth_error(e) from None
        return self.login(email, password)

    def login(self, email: str, password: str) -> User:
        try:
            cloud_user = self.cloud.login(email, password)
        except OfflineError:
            return self._login_offline(email, password)
        except ServerError as e:
            if e.status != 401:
                raise _auth_error(e) from None
            cloud_user = self._create_cloud_account_from_local(email, password)
        return self._finish_login(cloud_user, password)

    def logout(self) -> None:
        self.cloud.logout()
        self._password = None
        self.online = False
        self._auth.logout()

    def ensure_token(self, refresh: bool = False) -> None:
        """Make sure the cloud client has a valid token (called before each sync).

        Raises OfflineError if the server cannot be reached, or AuthRequiredError
        if there is no way to sign in (an offline login whose session has no password).
        """
        if refresh:
            self.cloud.token = None
        if self.cloud.token:
            return
        user = self._auth.current_user()
        if user is None or self._password is None:
            raise AuthRequiredError("Please sign in again to sync.")
        try:
            self.cloud.login(user.email, self._password)
        except ServerError as e:
            raise AuthRequiredError(str(e)) from None
        self.online = True

    # Internals
    def _login_offline(self, email: str, password: str) -> User:
        user = self._auth.login(email, password)        # raises InvalidCredentialsError
        self.online = False
        self._password = password
        return user

    def _create_cloud_account_from_local(self, email: str, password: str) -> dict:
        """The server did not know this email/password. If it is a valid local
        account (made offline, or before cloud sync), create it in the cloud."""
        self._auth.verify_credentials(email, password)   # raises InvalidCredentialsError
        try:
            self.cloud.register(email, password)
        except ServerError as e:
            if e.status == 409:
                raise InvalidCredentialsError(
                    "That email already has a cloud account with a different password.") from None
            raise _auth_error(e) from None
        return self.cloud.login(email, password)

    def _finish_login(self, cloud_user: dict, password: str) -> User:
        """Give the local account the cloud's user ID, then log in locally."""
        email, user_id = cloud_user["email"], cloud_user["user_id"]
        existing = self._users.get_by_email(email)
        if existing is not None and existing.user_id != user_id:
            # A local-only account: its storyboards (and queued changes) move to the cloud ID.
            self._boards.reassign_owner(existing.user_id, user_id)
            self._queue.reassign_owner(existing.user_id, user_id)
        self._users.link_to_cloud(email, user_id, hash_password(password))
        self._auth.logout()
        user = self._auth.login(email, password)
        self.online = True
        self._password = password
        return user


def _auth_error(e: ServerError) -> AuthError:
    """Turn a server error into the error type the login screen already shows."""
    if e.status == 409:
        return EmailTakenError(str(e))
    if e.status == 401:
        return InvalidCredentialsError(str(e))
    if e.status == 400:
        return InvalidInputError(str(e))
    return AuthError(str(e))
