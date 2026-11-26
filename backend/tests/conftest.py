"""Shared test setup.

Tests never touch the real database, and no test makes a real network call.
Network functions are replaced with stand-ins using pytest's monkeypatch.
"""

import os
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

# Must be set before config.py is imported by anything below.
_temp_dir = tempfile.mkdtemp(prefix="jobshield-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{_temp_dir}/import.sqlite3"
os.environ["SECRET_KEY"] = "test-only-secret-key"
for key in ("GOOGLE_SAFE_BROWSING_API_KEY", "VIRUSTOTAL_API_KEY", "ADZUNA_APP_ID", "ADZUNA_APP_KEY"):
    os.environ[key] = ""


PASSWORD = "correct-horse-battery"


def register(test_client, name: str, email: str):
    return test_client.post("/api/auth/register", json={"name": name, "email": email, "password": PASSWORD})


@pytest.fixture
def app(tmp_path):
    from app import create_app
    from routes import auth

    auth.clear_failed_logins()
    application = create_app(f"sqlite:///{tmp_path}/test.sqlite3")
    application.testing = False  # Keep JSON error handlers active.
    return application


@pytest.fixture
def anonymous_client(app):
    """A browser that has not logged in. Each test client keeps its own cookies."""
    return app.test_client()


@pytest.fixture
def client(app):
    """A browser logged in as Asha."""
    test_client = app.test_client()
    assert register(test_client, "Asha", "asha@example.com").status_code == 201
    return test_client


@pytest.fixture
def other_client(app):
    """A second browser logged in as a different user."""
    test_client = app.test_client()
    assert register(test_client, "Ravi", "ravi@example.com").status_code == 201
    return test_client


@pytest.fixture(autouse=True)
def block_real_network(monkeypatch):
    """Fail loudly if any test tries to open a real connection."""
    import socket

    from services import browser

    # Headless Chromium runs as a separate program, so the socket guard below cannot stop it.
    monkeypatch.setattr(browser, "render_page", lambda url: None)

    def refuse(*args, **kwargs):
        raise AssertionError("A test attempted a real network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
