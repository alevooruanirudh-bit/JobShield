"""The risk formula, its overrides, and its wording."""

import config
from services import risk_engine
from services.result import NOT_CHECKED, VERIFIED, WARNING, make_result

GENUINE = {"available": True, "label": "Genuine", "probability_fake": 0.02}
FAKE = {"available": True, "label": "Fake", "probability_fake": 0.40}
NO_MODEL = {"available": False, "reason": "No job text was available."}


def warn(severity, name="x"):
    return make_result(name, WARNING, f"{name} flagged", {}, severity)


def test_clean_genuine_is_low():
    risk = risk_engine.assess(GENUINE, [make_result("a", VERIFIED, "ok", {})])
    assert risk["level"] == "Low"
    assert risk["score"] == round(0.02 * config.RISK_ML_MAX_POINTS, 1)


def test_score_formula_is_visible_in_breakdown():
    risk = risk_engine.assess(GENUINE, [warn("medium"), warn("low", "y")])
    breakdown = risk["breakdown"]
    assert breakdown["rule_points_raw"] == config.RISK_RULE_POINTS["medium"] + config.RISK_RULE_POINTS["low"]
    assert risk["score"] == round(breakdown["ml_points"] + breakdown["rule_points"], 1)


def test_rule_points_are_capped():
    risk = risk_engine.assess(GENUINE, [warn("medium", str(i)) for i in range(10)])
    assert risk["breakdown"]["rule_points"] == config.RISK_RULE_CAP


def test_high_severity_forces_high():
    risk = risk_engine.assess(GENUINE, [warn("high")])
    assert risk["level"] == "High"
    assert risk["breakdown"]["overrides"]


def test_fake_prediction_is_never_low():
    assert risk_engine.assess(FAKE, [])["level"] == "Medium"


def test_level_bands():
    almost_high = {"available": True, "label": "Fake", "probability_fake": 1.0}
    assert risk_engine.assess(almost_high, [])["level"] == "High"


def test_without_model_level_is_not_assessed():
    risk = risk_engine.assess(NO_MODEL, [make_result("a", VERIFIED, "ok", {})])
    assert risk["level"] == risk_engine.NOT_ASSESSED


def test_without_model_rules_can_still_give_high():
    assert risk_engine.assess(NO_MODEL, [warn("high")])["level"] == "High"


def test_extreme_probabilities_are_not_stated_as_certain():
    certain_fake = {"available": True, "label": "Fake", "probability_fake": 1.0}
    assert "100" not in risk_engine.assess(certain_fake, [])["reasons"][0]
    assert "over 99%" in risk_engine.assess(certain_fake, [])["reasons"][0]


def test_not_checked_scores_nothing_and_is_reported():
    risk = risk_engine.assess(GENUINE, [make_result("whois", NOT_CHECKED, "timeout", {})])
    assert risk["breakdown"]["rule_points"] == 0
    assert risk["not_checked"] == ["whois"]


def test_explanation_lists_reasons_and_never_says_safe():
    risk = risk_engine.assess(GENUINE, [warn("medium", "free_email")])
    assert "free_email flagged" in risk["explanation"]
    assert config.DISCLAIMER in risk["explanation"]
    assert "safe" not in risk["explanation"].lower()
