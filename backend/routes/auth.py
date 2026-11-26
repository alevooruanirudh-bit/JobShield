"""Registration, login and logout, plus the login_required check used by other routes."""

from __future__ import annotations

import re
import threading
import time
from functools import wraps

from flask import Blueprint, g, jsonify, request, session
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

import config
import models

auth_bp = Blueprint("auth", __name__)

# A basic shape check. Only sending an email could prove an address exists.
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# The same reply for an unknown email and a wrong password, so login cannot be
# used to test whether someone has an account.
BAD_LOGIN = {"error": "Incorrect email or password."}
NOT_LOGGED_IN = {"error": "Please log in to continue."}

# Failed login times, kept in memory: {(ip address, email): [time, time, ...]}.
_failed_logins: dict[tuple[str, str], list[float]] = {}
_failed_logins_lock = threading.Lock()


def clear_failed_logins() -> None:
    with _failed_logins_lock:
        _failed_logins.clear()


def _is_locked_out(key: tuple[str, str]) -> bool:
    """Forget failures older than the lockout window, then check what is left."""
    oldest_allowed = time.monotonic() - config.LOGIN_LOCKOUT_MINUTES * 60
    with _failed_logins_lock:
        recent = [moment for moment in _failed_logins.get(key, []) if moment > oldest_allowed]
        if recent:
            _failed_logins[key] = recent
        else:
            _failed_logins.pop(key, None)
        return len(recent) >= config.MAX_FAILED_LOGINS


def _record_failed_login(key: tuple[str, str]) -> None:
    with _failed_logins_lock:
        _failed_logins.setdefault(key, []).append(time.monotonic())


def _user_json(user: models.User) -> dict:
    """The only account fields ever sent to the browser. Never includes the password hash."""
    return {"id": user.id, "name": user.name, "email": user.email}


def _start_session(user: models.User) -> None:
    session.clear()
    session.permanent = True  # Keeps the cookie for SESSION_LIFETIME_DAYS.
    session["user_id"] = user.id
    session["email"] = user.email


def _logged_in_user(db_session) -> models.User | None:
    """Return the user for this request's cookie, or None.

    Comparing the email as well means a cookie made before the database was reset
    cannot log someone in as whichever new user received the same id.
    """
    user_id = session.get("user_id")
    if user_id is None:
        return None
    user = db_session.get(models.User, user_id)
    return user if user is not None and user.email == session.get("email") else None


def login_required(view):
    """Reject the request with 401 unless logged in. Sets g.user_id for the view."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        with models.session_scope() as db_session:
            user = _logged_in_user(db_session)
            if user is None:
                return jsonify(NOT_LOGGED_IN), 401
            g.user_id = user.id
        return view(*args, **kwargs)

    return wrapped


def _validate_registration(body) -> tuple[str, str, str, str | None]:
    """Return (name, email, password, error message or None)."""
    if not isinstance(body, dict):
        return "", "", "", "Send a JSON object containing name, email and password."
    name, email, password = body.get("name"), body.get("email"), body.get("password")
    if not all(isinstance(value, str) for value in (name, email, password)):
        return "", "", "", "Name, email and password are all required."
    name, email = name.strip(), email.strip().lower()
    if not name or len(name) > config.MAX_NAME_CHARS:
        return "", "", "", f"Enter a name of up to {config.MAX_NAME_CHARS} characters."
    if len(email) > config.MAX_EMAIL_CHARS or not EMAIL_RE.match(email):
        return "", "", "", "Enter a valid email address."
    if not config.MIN_PASSWORD_CHARS <= len(password) <= config.MAX_PASSWORD_CHARS:
        return "", "", "", f"Use a password of {config.MIN_PASSWORD_CHARS} to {config.MAX_PASSWORD_CHARS} characters."
    return name, email, password, None


@auth_bp.post("/auth/register")
def register():
    name, email, password, error = _validate_registration(request.get_json(silent=True))
    if error:
        return jsonify({"error": error}), 400

    user = models.User(name=name, email=email, password_hash=generate_password_hash(password))
    try:
        with models.session_scope() as db_session:
            db_session.add(user)
    except IntegrityError:  # The database enforces one account per email.
        return jsonify({"error": "An account with this email already exists."}), 409

    _start_session(user)
    return jsonify({"user": _user_json(user)}), 201


@auth_bp.post("/auth/login")
def login():
    body = request.get_json(silent=True)
    email = body.get("email") if isinstance(body, dict) else None
    password = body.get("password") if isinstance(body, dict) else None
    if not isinstance(email, str) or not isinstance(password, str):
        return jsonify({"error": "Enter your email and password."}), 400
    email = email.strip().lower()

    attempt_key = (request.remote_addr or "", email)
    if _is_locked_out(attempt_key):
        return jsonify({"error": f"Too many failed attempts. Try again in {config.LOGIN_LOCKOUT_MINUTES} minutes."}), 429

    with models.session_scope() as db_session:
        user = db_session.scalar(select(models.User).where(models.User.email == email))
    if user is None or not check_password_hash(user.password_hash, password):
        _record_failed_login(attempt_key)
        return jsonify(BAD_LOGIN), 401

    with _failed_logins_lock:
        _failed_logins.pop(attempt_key, None)
    _start_session(user)
    return jsonify({"user": _user_json(user)})


@auth_bp.post("/auth/logout")
def logout():
    session.clear()
    return jsonify({"logged_out": True})


@auth_bp.get("/auth/me")
def me():
    """Tells the frontend who is logged in. A logged-out visitor is not an error."""
    with models.session_scope() as db_session:
        user = _logged_in_user(db_session)
        return jsonify({"user": _user_json(user) if user else None})
