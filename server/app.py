"""StoryStrings application server: a JSON API for the web and desktop clients.

It handles accounts and login (FR-2, US-3) and stores each user's storyboards
in the cloud so every device sees the same data (FR-3). It also serves the web
app, so after starting it, open http://127.0.0.1:5000/ in a browser. Run it with:

    python -m server.app

Endpoints (JSON in, JSON out; errors are {"error": "<message for the user>"}):
    GET  /api/health            -> {"status": "ok"}
    POST /api/auth/register     {email, password} -> 201 {user}
    POST /api/auth/login        {email, password} -> {token, expires_at, user}
    GET  /api/auth/me           (logged in) -> {user}
    POST /api/auth/logout       (logged in) -> 204, ends this session
    POST /api/auth/logout-all   (logged in) -> 204, ends every session for the user

    GET    /api/storyboards       (logged in) -> {storyboards: [{storyboard_id, title,
                                  last_modified}], deleted: [{storyboard_id, deleted_at}]}
    GET    /api/storyboards/<id>  (logged in) -> {storyboard}, or 404
    PUT    /api/storyboards/<id>  (logged in) {storyboard} -> {status: "saved"}
                                  409 {status: "newer", storyboard}: the cloud copy is newer
                                  410 {status: "deleted"}: it was deleted after this edit
    DELETE /api/storyboards/<id>  (logged in) -> 204 (also when it is already gone)

Sync rule (last write wins): the copy with the later `last_modified` is kept.
Users only ever see their own storyboards; someone else's look like missing ones.

"Logged in" means sending the login token as:  Authorization: Bearer <token>
"""
import os
import sqlite3
from datetime import timedelta
from functools import wraps
from pathlib import Path
from typing import Optional

from flask import Flask, g, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from auth.auth import (AuthError, AuthService, EmailTakenError,
                       InvalidCredentialsError, InvalidInputError)
from auth.sessions import DEFAULT_LIFETIME, SessionManager
from data.cloud_store import CloudStore
from data.session_store import SessionStore
from data.storyboard_store import StoryboardOwnerMismatchError
from data.user_store import UserStore
from models import ElementType, Storyboard, User
from models.utils import now

MAX_REQUEST_BYTES = 10 * 1024 * 1024  # room for large storyboards
WEB_DIR = Path(__file__).resolve().parent.parent / "web"

# Limits that keep one account from filling the database with junk.
MAX_ELEMENTS = 2000
MAX_LINKS = 10000
MAX_TEXT = 100_000
# A device whose clock is far ahead would win every "last write wins" conflict.
MAX_CLOCK_AHEAD = timedelta(hours=24)

_AUTH_ERROR_STATUS = {
    InvalidInputError: 400,
    InvalidCredentialsError: 401,
    EmailTakenError: 409,
}


def default_server_db_path() -> str:
    """~/.storystrings/server.db (STORYSTRINGS_SERVER_DB or STORYSTRINGS_HOME override it)."""
    if os.environ.get("STORYSTRINGS_SERVER_DB"):
        return os.environ["STORYSTRINGS_SERVER_DB"]
    home = Path(os.environ.get("STORYSTRINGS_HOME", Path.home() / ".storystrings"))
    home.mkdir(parents=True, exist_ok=True)
    return str(home / "server.db")


def create_app(db_path: Optional[str] = None,
               session_lifetime: timedelta = DEFAULT_LIFETIME) -> Flask:
    app = Flask(__name__)
    app.config["DB_PATH"] = db_path or default_server_db_path()
    app.config["SESSION_LIFETIME"] = session_lifetime
    app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_BYTES

    # Each request gets its own database connections (SQLite connections
    # cannot be shared between the server's threads); they close afterwards.
    def users() -> UserStore:
        if "users" not in g:
            g.users = UserStore(app.config["DB_PATH"])
        return g.users

    def sessions() -> SessionManager:
        if "sessions" not in g:
            g.session_store = SessionStore(app.config["DB_PATH"])
            g.sessions = SessionManager(g.session_store, users(),
                                        app.config["SESSION_LIFETIME"])
        return g.sessions

    def cloud() -> CloudStore:
        if "cloud" not in g:
            g.cloud = CloudStore(app.config["DB_PATH"])
        return g.cloud

    @app.teardown_appcontext
    def close_connections(_exc):
        for name in ("users", "session_store", "cloud"):
            store = g.pop(name, None)
            if store is not None:
                store.close()

    def login_required(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            scheme, _, token = request.headers.get("Authorization", "").partition(" ")
            user = sessions().user_for(token.strip()) if scheme.lower() == "bearer" else None
            if user is None:
                response = jsonify(error="You must be logged in.")
                response.headers["WWW-Authenticate"] = "Bearer"
                return response, 401
            g.user, g.token = user, token.strip()
            return view(*args, **kwargs)
        return wrapper

    # Errors
    @app.errorhandler(AuthError)
    def auth_error(e: AuthError):
        return jsonify(error=str(e)), _AUTH_ERROR_STATUS.get(type(e), 400)

    @app.errorhandler(HTTPException)
    def http_error(e: HTTPException):
        return jsonify(error=e.description), e.code

    @app.errorhandler(InvalidStoryboardError)
    def invalid_storyboard(e: "InvalidStoryboardError"):
        return jsonify(error=str(e)), 400

    @app.errorhandler(Exception)
    def unexpected_error(e: Exception):
        app.logger.exception("Unhandled error")
        return jsonify(error="Something went wrong on the server."), 500

    # The API uses bearer tokens, not cookies, so other origins (such as the
    # web app opened straight from a file) can call it without being able to
    # ride on anyone's login.
    @app.after_request
    def allow_other_origins(response):
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
        return response

    # Routes
    @app.get("/api/health")
    def health():
        return jsonify(status="ok")

    @app.post("/api/auth/register")
    def register():
        email, password = _credentials()
        user = AuthService(users()).register(email, password)
        return jsonify(user=_public(user)), 201

    @app.post("/api/auth/login")
    def login():
        email, password = _credentials()
        user = AuthService(users()).verify_credentials(email, password)
        token, expires_at = sessions().start(user)
        return jsonify(token=token, expires_at=expires_at.isoformat(), user=_public(user))

    @app.get("/api/auth/me")
    @login_required
    def me():
        return jsonify(user=_public(g.user))

    @app.post("/api/auth/logout")
    @login_required
    def logout():
        sessions().end(g.token)
        return "", 204

    @app.post("/api/auth/logout-all")
    @login_required
    def logout_all():
        sessions().end_all(g.user.user_id)
        return "", 204

    # Storyboards (FR-3)
    @app.get("/api/storyboards")
    @login_required
    def list_storyboards():
        owner = g.user.user_id
        return jsonify(
            storyboards=[{"storyboard_id": s.storyboard_id, "title": s.title,
                          "last_modified": s.last_modified.isoformat()}
                         for s in cloud().list_for_owner(owner)],
            deleted=[{"storyboard_id": t.storyboard_id, "deleted_at": t.deleted_at.isoformat()}
                     for t in cloud().deleted_for_owner(owner)],
        )

    @app.get("/api/storyboards/<storyboard_id>")
    @login_required
    def get_storyboard(storyboard_id):
        board = cloud().get_for_owner(g.user.user_id, storyboard_id)
        if board is None:
            return jsonify(error="Storyboard not found."), 404
        return jsonify(storyboard=board.to_dict())

    @app.put("/api/storyboards/<storyboard_id>")
    @login_required
    def put_storyboard(storyboard_id):
        board = _parse_storyboard(storyboard_id, g.user.user_id)
        try:
            result = cloud().put(board)
        except StoryboardOwnerMismatchError:
            return jsonify(error="That storyboard ID is not available."), 409
        except sqlite3.IntegrityError:
            raise InvalidStoryboardError("The storyboard has duplicate or unknown IDs.") from None
        if result.status == "newer":
            return jsonify(status="newer", error="The cloud copy is newer.",
                           storyboard=result.board.to_dict()), 409
        if result.status == "deleted":
            return jsonify(status="deleted", error="This storyboard was deleted.",
                           deleted_at=result.deleted_at.isoformat()), 410
        return jsonify(status="saved", last_modified=board.last_modified.isoformat())

    @app.delete("/api/storyboards/<storyboard_id>")
    @login_required
    def delete_storyboard(storyboard_id):
        cloud().delete_for_owner(g.user.user_id, storyboard_id)
        return "", 204        # deleting something already gone is not an error

    # The web app
    @app.get("/")
    def web_index():
        return send_from_directory(WEB_DIR, "index.html")

    @app.get("/<any(index.html, app.js, style.css):filename>")
    def web_file(filename):
        return send_from_directory(WEB_DIR, filename)

    return app


class InvalidStoryboardError(Exception):
    """The storyboard a client sent is malformed. The message is safe to show."""


def _parse_storyboard(storyboard_id: str, owner_id: str) -> Storyboard:
    """Build a Storyboard from a PUT body, checking everything the client sent.

    The owner always becomes the logged-in user; whatever `owner_id` the
    client wrote is ignored.
    """
    data = request.get_json(silent=True)
    raw = data.get("storyboard") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        raise InvalidStoryboardError("Please send the storyboard as JSON.")
    if raw.get("storyboard_id") != storyboard_id:
        raise InvalidStoryboardError("The storyboard ID does not match the address.")
    elements, links = raw.get("elements", []), raw.get("links", [])
    if not isinstance(elements, list) or not isinstance(links, list):
        raise InvalidStoryboardError("The storyboard's elements and links must be lists.")
    if len(elements) > MAX_ELEMENTS or len(links) > MAX_LINKS:
        raise InvalidStoryboardError("The storyboard is too large.")

    raw = {**raw, "owner_id": owner_id}
    try:
        board = Storyboard.from_dict(raw)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise InvalidStoryboardError("The storyboard is not in the expected format.") from None

    def text(value, name, *, required=False, limit=MAX_TEXT):
        if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
            raise InvalidStoryboardError(f"Invalid {name}.")

    text(board.title, "title", required=True, limit=300)
    text(board.storyboard_id, "storyboard ID", required=True, limit=64)
    for element in board.elements.values():
        text(element.element_id, "element ID", required=True, limit=64)
        text(element.title, "element title", required=True, limit=300)
        text(element.description, "element description")
        for coordinate in (element.x, element.y):
            if coordinate is not None and (isinstance(coordinate, bool)
                                           or not isinstance(coordinate, (int, float))):
                raise InvalidStoryboardError("Invalid element position.")
    for link in board.links:
        text(link.link_id, "link ID", required=True, limit=64)
        text(link.source_element_id, "link", required=True, limit=64)
        text(link.target_element_id, "link", required=True, limit=64)
        text(link.relationship, "relationship", limit=1000)
    if board.last_modified > now() + MAX_CLOCK_AHEAD:
        raise InvalidStoryboardError("Your device's clock looks wrong; please correct the date and time.")
    return board


def _credentials() -> tuple[str, str]:
    data = request.get_json(silent=True)
    if (not isinstance(data, dict) or not isinstance(data.get("email"), str)
            or not isinstance(data.get("password"), str)):
        raise InvalidInputError("Please enter an email and password.")
    return data["email"], data["password"]


def _public(user: User) -> dict:
    """What clients may see about a user (never the password hash)."""
    return {"user_id": user.user_id, "email": user.email}


if __name__ == "__main__":
    # Local development only. A real deployment runs behind HTTPS (NFR-3: TLS 1.3).
    # By default only this computer can connect. To let other computers on the same
    # network use it, set STORYSTRINGS_HOST=0.0.0.0 (traffic is not encrypted).
    create_app().run(host=os.environ.get("STORYSTRINGS_HOST", "127.0.0.1"),
                     port=int(os.environ.get("PORT", "5000")))
