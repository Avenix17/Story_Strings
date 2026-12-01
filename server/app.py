"""StoryStrings application server: a JSON API for the web and desktop clients.

So far it handles accounts and login (FR-2, US-3); storyboard sync (FR-3)
comes next. Run it locally with:

    python -m server.app

Endpoints (JSON in, JSON out; errors are {"error": "<message for the user>"}):
    GET  /api/health            -> {"status": "ok"}
    POST /api/auth/register     {email, password} -> 201 {user}
    POST /api/auth/login        {email, password} -> {token, expires_at, user}
    GET  /api/auth/me           (logged in) -> {user}
    POST /api/auth/logout       (logged in) -> 204, ends this session
    POST /api/auth/logout-all   (logged in) -> 204, ends every session for the user

"Logged in" means sending the login token as:  Authorization: Bearer <token>
"""
import os
from datetime import timedelta
from functools import wraps
from pathlib import Path
from typing import Optional

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

from auth.auth import (AuthError, AuthService, EmailTakenError,
                       InvalidCredentialsError, InvalidInputError)
from auth.sessions import DEFAULT_LIFETIME, SessionManager
from data.session_store import SessionStore
from data.user_store import UserStore
from models import User

MAX_REQUEST_BYTES = 10 * 1024 * 1024  # room for large storyboards once sync exists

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

    @app.teardown_appcontext
    def close_connections(_exc):
        for name in ("users", "session_store"):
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

    return app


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
    create_app().run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")))
