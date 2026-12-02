"""The desktop app's connection to the StoryStrings server (see server/app.py).

Uses only the standard library. Every network problem becomes an OfflineError,
so the rest of the app can treat "no connection" as a normal situation: work
continues locally and the sync queue catches up later.
"""
import json
import urllib.error
import urllib.request
from datetime import datetime
from typing import Callable, NamedTuple, Optional

from models import Storyboard
from models.utils import parse_time

# A transport sends one request: (method, path, token, json_body) -> (status, json_body).
# Tests swap it for one that talks to the Flask test client.
Transport = Callable[[str, str, Optional[str], Optional[dict]], tuple[int, Optional[dict]]]

DEFAULT_TIMEOUT = 4.0     # seconds; keeps the app responsive when the server is down


class CloudError(Exception):
    """Base class; the message is safe to show to the user."""


class OfflineError(CloudError):
    """The server could not be reached."""


class AuthRequiredError(CloudError):
    """The login token is missing, wrong or expired."""


class ServerError(CloudError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class RemoteSummary(NamedTuple):
    storyboard_id: str
    title: str
    last_modified: datetime


class RemoteTombstone(NamedTuple):
    storyboard_id: str
    deleted_at: datetime


class RemoteIndex(NamedTuple):
    storyboards: list[RemoteSummary]
    deleted: list[RemoteTombstone]


class PutOutcome(NamedTuple):
    status: str                           # "saved" | "newer" | "deleted"
    board: Optional[Storyboard] = None    # "newer": the cloud's copy


def urllib_transport(base_url: str, timeout: float = DEFAULT_TIMEOUT) -> Transport:
    base = base_url.rstrip("/")
    if not base.lower().startswith(("http://", "https://")):
        raise ValueError("The server address must start with http:// or https://")

    def send(method, path, token, body):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(base + path, data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, _decode(response.read())
        except urllib.error.HTTPError as e:      # the server answered with an error status
            return e.code, _decode(e.read())
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise OfflineError("Cannot reach the server.") from e

    return send


def _decode(raw: bytes) -> Optional[dict]:
    try:
        value = json.loads(raw) if raw else None
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _offline_transport(*_args):
    raise OfflineError("Cloud sync is turned off.")


class CloudClient:
    """Talks to the server. `base_url=None` turns the cloud off (always offline)."""

    def __init__(self, base_url: Optional[str] = None, transport: Optional[Transport] = None,
                 timeout: float = DEFAULT_TIMEOUT):
        if transport is not None:
            self._transport = transport
        elif base_url:
            self._transport = urllib_transport(base_url, timeout)
        else:
            self._transport = _offline_transport
        self.token: Optional[str] = None

    # Accounts
    def register(self, email: str, password: str) -> dict:
        """Create a cloud account; returns {user_id, email}."""
        return self._call("POST", "/api/auth/register",
                          {"email": email, "password": password}, auth=False)["user"]

    def login(self, email: str, password: str) -> dict:
        """Log in and remember the token; returns {user_id, email}."""
        body = self._call("POST", "/api/auth/login",
                          {"email": email, "password": password}, auth=False)
        self.token = body["token"]
        return body["user"]

    def logout(self) -> None:
        if self.token:
            try:
                self._call("POST", "/api/auth/logout")
            except CloudError:
                pass          # the token will expire by itself
        self.token = None

    # Storyboards
    def list_storyboards(self) -> RemoteIndex:
        body = self._call("GET", "/api/storyboards")
        return RemoteIndex(
            [RemoteSummary(s["storyboard_id"], s["title"], parse_time(s["last_modified"]))
             for s in body["storyboards"]],
            [RemoteTombstone(t["storyboard_id"], parse_time(t["deleted_at"]))
             for t in body["deleted"]],
        )

    def get_storyboard(self, storyboard_id: str) -> Optional[Storyboard]:
        try:
            return Storyboard.from_dict(
                self._call("GET", f"/api/storyboards/{storyboard_id}")["storyboard"])
        except ServerError as e:
            if e.status == 404:
                return None
            raise

    def put_storyboard(self, board: Storyboard) -> PutOutcome:
        """Upload a storyboard. Never raises for the two expected conflicts."""
        try:
            self._call("PUT", f"/api/storyboards/{board.storyboard_id}",
                       {"storyboard": board.to_dict()})
        except _Conflict as e:
            if e.status == 409 and e.body.get("status") == "newer":
                return PutOutcome("newer", Storyboard.from_dict(e.body["storyboard"]))
            if e.status == 410:
                return PutOutcome("deleted")
            raise ServerError(e.status, e.message) from None
        return PutOutcome("saved")

    def delete_storyboard(self, storyboard_id: str) -> None:
        self._call("DELETE", f"/api/storyboards/{storyboard_id}")

    # Plumbing
    def _call(self, method: str, path: str, body: Optional[dict] = None, auth: bool = True) -> dict:
        token = self.token if auth else None
        status, data = self._transport(method, path, token, body)
        data = data or {}
        if status in (200, 201, 204):
            return data
        message = data.get("error") or f"The server returned an error ({status})."
        if status == 401 and auth:
            raise AuthRequiredError(message)
        if status in (409, 410) and method == "PUT":
            raise _Conflict(status, message, data)
        raise ServerError(status, message)


class _Conflict(ServerError):
    """A PUT the server declined because of a newer cloud copy or a delete."""

    def __init__(self, status: int, message: str, body: dict):
        super().__init__(status, message)
        self.message = message
        self.body = body
