"""API endpoints, input validation, history, and the recommendation gate."""

import json

import pytest
from sqlalchemy import select

import config
import models
from services import recommender


@pytest.fixture(scope="module")
def examples():
    return json.loads((config.DATA_DIR / "examples.json").read_text(encoding="utf-8"))


def post_analyze(client, **body):
    return client.post("/api/analyze", json=body)


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.get_json()["database"] is True


def test_model_info_comes_from_metadata(client):
    data = client.get("/api/model-info").get_json()
    saved = json.loads((config.MODELS_DIR / "metadata.json").read_text(encoding="utf-8"))
    assert data["metadata"] == saved
    assert len(data["comparison"]) == len(saved["model_key"] and json.loads((config.PROJECT_ROOT / "ml" / "reports" / "metrics.json").read_text(encoding="utf-8"))["models"])


@pytest.mark.parametrize("body", [{}, {"description": "   "}, {"description": 5}, {"url": ["x"]}])
def test_analyze_rejects_bad_input(client, body):
    response = post_analyze(client, **body)
    assert response.status_code == 400
    assert "error" in response.get_json()


def test_analyze_rejects_non_json(client):
    assert client.post("/api/analyze", data="hello").status_code == 400


def test_analyze_rejects_oversized_description(client):
    assert post_analyze(client, description="x" * (config.MAX_DESCRIPTION_CHARS + 1)).status_code == 400


def test_analyze_response_shape(client, examples):
    data = post_analyze(client, description=examples["genuine"]["description"]).get_json()
    assert data["id"] > 0
    assert data["prediction"]["available"] is True
    assert 0 <= data["prediction"]["confidence"] <= 1
    assert data["prediction"]["top_words"]["method"] != "not_available"
    assert data["risk"]["disclaimer"] == config.DISCLAIMER
    for check in data["checks"]:
        assert set(check) == {"check", "status", "details", "evidence"}
        assert check["status"] in {"VERIFIED", "WARNING", "FAILED", "NOT_CHECKED"}


def test_missing_url_is_not_checked_and_never_faked(client, examples):
    data = post_analyze(client, description=examples["genuine"]["description"]).get_json()
    statuses = {c["check"]: c["status"] for c in data["checks"]}
    assert statuses["url_dns"] == "NOT_CHECKED"
    assert statuses["domain_age"] == "NOT_CHECKED"


def test_short_text_gets_no_prediction(client):
    data = post_analyze(client, description="urgent hiring").get_json()
    assert data["prediction"]["available"] is False
    assert data["risk"]["level"] == "Not assessed"
    assert data["recommendations_eligible"] is False


def test_analysis_is_saved_with_checks(client, examples):
    created = post_analyze(client, description=examples["genuine"]["description"]).get_json()
    with models.session_scope() as session:
        stored = session.get(models.Analysis, created["id"])
        assert len(stored.checks) == len(created["checks"])


def test_history_list_get_delete(client, examples):
    created = post_analyze(client, description=examples["genuine"]["description"]).get_json()
    assert client.get("/api/history").get_json()["items"][0]["id"] == created["id"]
    assert client.get(f"/api/history/{created['id']}").get_json() == created

    assert client.delete(f"/api/history/{created['id']}").status_code == 200
    assert client.get(f"/api/history/{created['id']}").status_code == 404
    with models.session_scope() as session:
        assert session.scalars(select(models.CheckResult).where(models.CheckResult.analysis_id == created["id"])).all() == []


def test_unknown_history_ids(client):
    assert client.get("/api/history/999999").status_code == 404
    assert client.delete("/api/history/999999").status_code == 404


def test_model_performance_returns_every_saved_model(anonymous_client):
    data = anonymous_client.get("/api/model-performance").get_json()
    saved = json.loads((config.PROJECT_ROOT / "ml" / "reports" / "metrics.json").read_text(encoding="utf-8"))
    assert {model["key"] for model in data["models"]} == set(saved["models"])
    assert data["deployed"]["key"] == saved["deployed"]["key"]
    for model in data["models"]:
        assert model["metrics"] == saved["models"][model["key"]]["test_metrics"]


def test_analyze_rejects_oversized_company_name(client):
    assert post_analyze(client, description="x", company_name="n" * (config.MAX_COMPANY_NAME_CHARS + 1)).status_code == 400


def test_analyze_rejects_non_text_company_fields(client):
    assert post_analyze(client, description="x", company_website=5).status_code == 400


def test_unknown_route_returns_json(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert "error" in response.get_json()


# ----- Recommendation gate -----


LISTING = {
    "title": "Python Developer", "company": "Acme",
    "description": "Build Python and Django services with SQL. " * 15,
    "apply_url": "https://remotive.com/remote-jobs/software-dev/python-1", "source": "Remotive", "location": "Worldwide", "published": "2026-01-01",
}


@pytest.fixture
def live_listings(monkeypatch):
    monkeypatch.setattr(recommender, "load_listings", lambda: {"listings": [LISTING], "data_mode": "live", "sources": {"Remotive": "ok"}, "cached_at": None})


@pytest.mark.parametrize("body", [{}, {"skills": "python", "analysis_id": 1}, {"skills": [], "analysis_id": 1}, {"skills": ["python"], "analysis_id": "1"}])
def test_recommend_rejects_bad_input(client, body):
    assert client.post("/api/recommend", json=body).status_code == 400


def test_recommend_unknown_analysis(client):
    assert client.post("/api/recommend", json={"skills": ["python"], "analysis_id": 999999}).status_code == 404


def test_recommend_withheld_for_high_severity(client, live_listings, examples):
    text = examples["genuine"]["description"] + "\nA registration fee of Rs 500 is required."
    created = post_analyze(client, description=text).get_json()
    assert created["recommendations_eligible"] is False
    data = client.post("/api/recommend", json={"skills": ["python"], "analysis_id": created["id"]}).get_json()
    assert data["eligible"] is False
    assert data["recommendations"] == []
    assert "reason" in data


def test_recommend_withheld_for_fake_prediction(client, live_listings, examples):
    created = post_analyze(client, description=examples["fake"]["description"]).get_json()
    assert created["prediction"]["label"] == "Fake"
    data = client.post("/api/recommend", json={"skills": ["python"], "analysis_id": created["id"]}).get_json()
    assert data["eligible"] is False


def test_recommend_withheld_is_recorded(client, live_listings, examples):
    created = post_analyze(client, description=examples["fake"]["description"]).get_json()
    client.post("/api/recommend", json={"skills": ["python"], "analysis_id": created["id"]})
    with models.session_scope() as session:
        search = session.scalars(select(models.SkillSearch).where(models.SkillSearch.analysis_id == created["id"])).one()
        assert search.withheld_reason


def test_recommend_allowed_for_qualifying_job(client, live_listings, monkeypatch, examples):
    created = post_analyze(client, description=examples["genuine"]["description"]).get_json()
    assert created["recommendations_eligible"] is True
    monkeypatch.setattr(recommender.ml_predictor, "predict", lambda text: {"available": True, "label": "Genuine", "confidence": 0.9})
    data = client.post("/api/recommend", json={"skills": ["python"], "analysis_id": created["id"]}).get_json()
    assert data["eligible"] is True
    assert data["recommendations"][0]["apply_url"] == LISTING["apply_url"]
    with models.session_scope() as session:
        search = session.scalars(select(models.SkillSearch).where(models.SkillSearch.analysis_id == created["id"])).one()
        assert search.data_mode == "live" and len(search.recommendations) == 1
