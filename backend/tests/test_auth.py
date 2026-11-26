"""User accounts: registration, login, and keeping each user's data private."""

import json

import pytest
from sqlalchemy import select
from werkzeug.security import check_password_hash

import config
import models
from conftest import PASSWORD, register


@pytest.fixture(scope="module")
def sample_text():
    return json.loads((config.DATA_DIR / "examples.json").read_text(encoding="utf-8"))["genuine"]["description"]


def login(test_client, email="asha@example.com", password=PASSWORD):
    return test_client.post("/api/auth/login", json={"email": email, "password": password})


# ----- Registration -----


def test_register_logs_in_and_hides_the_hash(anonymous_client):
    response = register(anonymous_client, "Asha", "Asha@Example.com")
    assert response.status_code == 201
    assert set(response.get_json()["user"]) == {"id", "name", "email"}
    assert anonymous_client.get("/api/auth/me").get_json()["user"]["email"] == "asha@example.com"


def test_password_is_stored_only_as_a_hash(client):
    with models.session_scope() as session:
        user = session.scalars(select(models.User)).one()
    assert PASSWORD not in user.password_hash
    assert check_password_hash(user.password_hash, PASSWORD)


def test_email_must_be_unique_ignoring_case(client, anonymous_client):
    response = register(anonymous_client, "Copy", "ASHA@example.com")
    assert response.status_code == 409
    assert anonymous_client.get("/api/auth/me").get_json()["user"] is None


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"name": "A", "email": "a@example.com"},
        {"name": "   ", "email": "a@example.com", "password": PASSWORD},
        {"name": "A", "email": "not-an-email", "password": PASSWORD},
        {"name": "A", "email": "a@example.com", "password": "short"},
        {"name": "A", "email": "a@example.com", "password": "x" * (config.MAX_PASSWORD_CHARS + 1)},
        {"name": "A", "email": 5, "password": PASSWORD},
    ],
)
def test_register_rejects_bad_input(anonymous_client, body):
    assert anonymous_client.post("/api/auth/register", json=body).status_code == 400


# ----- Login and logout -----


def test_login_with_correct_password(client, anonymous_client):
    response = login(anonymous_client, email="  ASHA@example.com ")
    assert response.status_code == 200
    assert anonymous_client.get("/api/history").status_code == 200


def test_wrong_password_and_unknown_email_look_the_same(client, anonymous_client):
    wrong_password = login(anonymous_client, password="not-the-password")
    unknown_email = login(anonymous_client, email="nobody@example.com")
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.get_json() == unknown_email.get_json()
    assert anonymous_client.get("/api/auth/me").get_json()["user"] is None


@pytest.mark.parametrize("body", [{}, {"email": "a@example.com"}, {"email": 1, "password": 2}])
def test_login_rejects_bad_input(anonymous_client, body):
    assert anonymous_client.post("/api/auth/login", json=body).status_code == 400


def test_login_rejects_non_json(anonymous_client):
    assert anonymous_client.post("/api/auth/login", data="hello").status_code == 400


def test_logout_ends_access(client):
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/history").status_code == 401
    assert client.get("/api/auth/me").get_json()["user"] is None


def test_repeated_failures_lock_out_even_the_right_password(client, anonymous_client):
    for _ in range(config.MAX_FAILED_LOGINS):
        assert login(anonymous_client, password="not-the-password").status_code == 401
    assert login(anonymous_client).status_code == 429


def test_successful_login_clears_earlier_failures(client, anonymous_client):
    for _ in range(config.MAX_FAILED_LOGINS - 1):
        login(anonymous_client, password="not-the-password")
    assert login(anonymous_client).status_code == 200
    assert login(anonymous_client, password="not-the-password").status_code == 401
    assert login(anonymous_client).status_code == 200


def test_session_cookie_flags(anonymous_client):
    cookie = register(anonymous_client, "Asha", "asha@example.com").headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie


def test_cookie_for_a_replaced_user_is_rejected(client):
    """After a database reset, an old cookie must not log in as the new user with that id."""
    with models.session_scope() as session:
        user = session.scalars(select(models.User)).one()
        user.email = "someone-else@example.com"
    assert client.get("/api/history").status_code == 401
    assert client.get("/api/auth/me").get_json()["user"] is None


# ----- Access control -----


@pytest.mark.parametrize(
    "method, path",
    [
        ("post", "/api/analyze"),
        ("post", "/api/recommend"),
        ("get", "/api/history"),
        ("get", "/api/history/1"),
        ("delete", "/api/history/1"),
    ],
)
def test_private_endpoints_need_login(anonymous_client, method, path):
    response = getattr(anonymous_client, method)(path, json={})
    assert response.status_code == 401
    assert "error" in response.get_json()


@pytest.mark.parametrize("path", ["/api/health", "/api/model-info", "/api/examples"])
def test_public_endpoints_stay_open(anonymous_client, path):
    assert anonymous_client.get(path).status_code == 200


# ----- Each user sees only their own data -----


@pytest.fixture
def ashas_analysis(client, sample_text):
    return client.post("/api/analyze", json={"description": sample_text}).get_json()


def test_analysis_is_stored_under_its_owner(client, ashas_analysis):
    user_id = client.get("/api/auth/me").get_json()["user"]["id"]
    with models.session_scope() as session:
        assert session.get(models.Analysis, ashas_analysis["id"]).user_id == user_id


def test_history_lists_only_your_own(client, other_client, ashas_analysis, sample_text):
    ravis_id = other_client.post("/api/analyze", json={"description": sample_text}).get_json()["id"]
    assert [item["id"] for item in client.get("/api/history").get_json()["items"]] == [ashas_analysis["id"]]
    assert [item["id"] for item in other_client.get("/api/history").get_json()["items"]] == [ravis_id]


def test_cannot_open_another_users_analysis(other_client, ashas_analysis):
    response = other_client.get(f"/api/history/{ashas_analysis['id']}")
    assert response.status_code == 404
    assert response.get_json() == other_client.get("/api/history/999999").get_json()


def test_cannot_delete_another_users_analysis(client, other_client, ashas_analysis):
    assert other_client.delete(f"/api/history/{ashas_analysis['id']}").status_code == 404
    assert client.get(f"/api/history/{ashas_analysis['id']}").status_code == 200


def test_cannot_get_recommendations_from_another_users_analysis(other_client, ashas_analysis):
    body = {"skills": ["python"], "analysis_id": ashas_analysis["id"]}
    assert other_client.post("/api/recommend", json=body).status_code == 404
