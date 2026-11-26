"""The plain-language "why was this marked fake?" explanation."""

from services import explainer, risk_engine
from services.result import NOT_CHECKED, VERIFIED, WARNING, make_result

GENUINE = {"available": True, "label": "Genuine", "probability_fake": 0.05, "threshold": 0.4031, "top_words": {"toward_fake": []}}
FAKE = {"available": True, "label": "Fake", "probability_fake": 0.8, "threshold": 0.4031, "top_words": {"toward_fake": [{"word": "data entry"}, {"word": "weekly pay"}]}}
FEE = make_result("payment_request", WARNING, "The ad asks for money.", {"matches": [{"phrase": "pay a registration fee"}, {"phrase": "Pay a Registration Fee"}]}, "high")
FREE_EMAIL = make_result("email_free_provider", WARNING, "The recruiter uses gmail.com.", {}, "low")


def why(prediction, checks):
    return risk_engine.assess(prediction, checks)["why"]


def test_a_fee_demand_is_named_as_the_deciding_upfront_fee_scam():
    result = why(GENUINE, [FEE, FREE_EMAIL])
    assert result["heading"] == "Why this was marked Fake"
    first = result["points"][0]
    assert first["concept"] == "Upfront fee scam" and first["decisive"] and first["area"] == "Job description"
    assert first["found"] == 'Found in the ad: "pay a registration fee".'  # Duplicates in other case are dropped.
    assert any("upfront fee scam" in line for line in result["decided_by"])


def test_a_fake_model_prediction_explains_the_words_behind_it():
    result = why(FAKE, [])
    assert result["points"][0]["check"] == "ml_prediction" and "data entry" in result["points"][0]["found"]
    assert result["decided_by"][0].startswith("The ML model classified")


def test_not_fake_lists_smaller_signs_without_calling_the_job_genuine():
    result = why(GENUINE, [FREE_EMAIL, make_result("url_https", VERIFIED, "ok", {})])
    assert result["heading"] == "Why this was marked Not fake" and "not that the job is proven genuine" in result["note"]
    assert [p["check"] for p in result["points"]] == ["email_free_provider"] and not result["points"][0]["decisive"]


def test_only_checks_that_raised_a_concern_become_points():
    result = why(GENUINE, [make_result("payment_request", NOT_CHECKED, "No text.", {}), make_result("url_dns", VERIFIED, "ok", {})])
    assert result["points"] == []


def test_many_small_signs_reaching_high_are_explained_as_adding_up():
    medium = [make_result(name, WARNING, "x", {}, "medium") for name in ("unrealistic_salary", "suspicious_keywords", "url_redirects", "domain_age")]
    result = why({**GENUINE, "probability_fake": 0.35}, medium)
    assert any("added up" in line for line in result["decided_by"])


def test_no_text_explains_why_it_could_not_be_assessed():
    result = why({"available": False, "reason": "No job text was available."}, [])
    assert result["heading"] == "Why this could not be assessed"


def test_every_check_that_can_raise_a_concern_has_an_explanation():
    for layer in risk_engine.LAYERS:
        for name in layer[3]:
            assert name in explainer.CONCEPTS, name
