"""Combine the ML probability and rule results into one risk level.

Formula (weights are in config.py and are shown to the user):
    ML points   = probability of fake x RISK_ML_MAX_POINTS
    Rule points = sum of points per flagged check, limited to RISK_RULE_CAP
    Score       = ML points + rule points (0 to 100)

Level from score: below RISK_MEDIUM_FROM is Low, RISK_HIGH_FROM or above is High.
Three overrides stop the score from hiding a clear signal:
    - any high-severity warning makes the level High;
    - a Fake prediction with a very high calibrated probability makes the level High;
    - a "Fake" prediction makes the level at least Medium.

The numeric weights are design choices made by the team, not learned values.
"""

from __future__ import annotations

import config
from services import explainer
from services.result import FAILED, NOT_CHECKED, VERIFIED, WARNING, severity_of

LEVELS = ["Low", "Medium", "High"]
NOT_ASSESSED = "Not assessed"

VERDICTS = {
    "High": "Likely fake",
    "Medium": "Suspicious: verify before applying",
    "Low": "No strong signs of fraud",
    NOT_ASSESSED: "Could not be assessed",
}
# The four independent views that together decide whether a job looks real.
LAYERS = (
    ("text", "Job ad wording", "The machine learning model reads the description and requirements.", ("ml_prediction",)),
    ("employer", "Employer verification", "Whether the company itself looks real, whichever portal it posted on.", ("employer_profile", "employer_website", "employer_registry", "domain_age", "domain_mx", "safe_browsing", "virustotal")),
    ("consistency", "Consistency cross-checks", "Whether the company name, website, email and listing agree with each other.", ("employer_name_match", "portal_listing", "form_owner", "email_domain_match", "email_mx", "email_syntax", "email_free_provider", "email_disposable")),
    ("behaviour", "Scam behaviour", "Fees, private chats, requests for documents, and unrealistic promises.", ("payment_request", "personal_data_request", "application_form", "off_platform_contact", "suspicious_keywords", "unrealistic_salary")),
)


FAKE, NOT_FAKE, UNKNOWN = "Fake", "Not fake", "Could not be assessed"
CLASSIFICATION_RULE = "Fake if the model predicts fake or the overall risk is High. Otherwise Not fake."


def classify(level: str, prediction_label: str | None) -> str:
    """Give the final two-way answer. 'Not fake' means no evidence of fraud was found."""
    if level == "High" or prediction_label == "Fake":
        return FAKE
    return UNKNOWN if level == NOT_ASSESSED else NOT_FAKE


def _summarize_layers(prediction: dict, checks: list[dict]) -> list[dict]:
    """Count how each layer's checks turned out, so the result shows where concern comes from."""
    by_name = {check["check"]: check for check in checks}
    layers = []
    for key, name, purpose, members in LAYERS:
        present = [by_name[member] for member in members if member in by_name]
        counts = {status: sum(check["status"] == status for check in present) for status in (WARNING, FAILED, VERIFIED, NOT_CHECKED)}
        concerns = [check["details"] for check in present if check["status"] in (WARNING, FAILED)]
        if key == "text" and prediction.get("available"):
            state = "concern" if prediction["label"] == "Fake" else "clear"
            summary = f"Predicted {prediction['label'].lower()} by {prediction.get('model_name', 'the model')}."
        elif concerns:
            state, summary = "concern", f"{len(concerns)} of {len(present)} checks raised a concern."
        elif counts[VERIFIED]:
            state, summary = "clear", f"{counts[VERIFIED]} checks passed and none raised a concern; {counts[NOT_CHECKED]} could not run."
        else:
            state, summary = "unknown", "None of these checks could run."
        layers.append({"key": key, "name": name, "purpose": purpose, "state": state, "summary": summary, "concerns": concerns})
    return layers


def _level_from_score(score: float) -> str:
    if score >= config.RISK_HIGH_FROM:
        return "High"
    return "Medium" if score >= config.RISK_MEDIUM_FROM else "Low"


def flagged_checks(checks: list[dict]) -> list[dict]:
    return [c for c in checks if c["status"] in (WARNING, FAILED) and severity_of(c)]


def has_high_severity(checks: list[dict]) -> bool:
    return any(severity_of(c) == "high" for c in flagged_checks(checks))


def assess(prediction: dict, checks: list[dict]) -> dict:
    """Return {level, score, breakdown, reasons, explanation, disclaimer}."""
    ml_ran = prediction.get("available", False)
    probability = prediction.get("probability_fake") if ml_ran else None
    ml_points = round(probability * config.RISK_ML_MAX_POINTS, 1) if ml_ran else 0.0

    items = [
        {"check": c["check"], "status": c["status"], "severity": severity_of(c), "points": config.RISK_RULE_POINTS[severity_of(c)], "details": c["details"]}
        for c in flagged_checks(checks)
    ]
    rule_raw = sum(item["points"] for item in items)
    rule_points = min(rule_raw, config.RISK_RULE_CAP)
    score = round(ml_points + rule_points, 1)

    overrides = []
    level = _level_from_score(score)
    if has_high_severity(checks) and level != "High":
        level = "High"
        overrides.append("A high-severity warning sets the level to High.")
    if ml_ran and prediction["label"] == "Fake" and probability >= config.RISK_HIGH_PROBABILITY and level != "High":
        level = "High"
        overrides.append(f"The model is at least {round(config.RISK_HIGH_PROBABILITY * 100)}% confident that this is fake, which sets the level to High.")
    if ml_ran and prediction["label"] == "Fake" and level == "Low":
        level = "Medium"
        overrides.append("A Fake prediction sets the level to at least Medium.")
    # Without the model, absence of warnings is too little to call anything low risk.
    if not ml_ran and level != "High":
        level = NOT_ASSESSED
        overrides.append("The ML model did not run, so only High can be assigned from rules alone.")

    reasons = _build_reasons(prediction, items)
    not_checked = [c["check"] for c in checks if c["status"] == NOT_CHECKED]
    layers = _summarize_layers(prediction, checks)
    risk = {
        "classification": classify(level, prediction.get("label") if ml_ran else None),
        "classification_rule": CLASSIFICATION_RULE,
        "level": level,
        "verdict": VERDICTS[level],
        "layers": layers,
        "employer_unverified": next(layer["state"] for layer in layers if layer["key"] == "employer") == "unknown",
        "score": score,
        "breakdown": {
            "formula": f"score = P(fake) x {config.RISK_ML_MAX_POINTS} + min(rule points, {config.RISK_RULE_CAP})",
            "probability_fake": probability,
            "ml_points": ml_points,
            "rule_points_raw": rule_raw,
            "rule_points": rule_points,
            "rule_items": items,
            "level_bands": {"low_below": config.RISK_MEDIUM_FROM, "high_from": config.RISK_HIGH_FROM},
            "overrides": overrides,
        },
        "reasons": reasons,
        "not_checked": not_checked,
        "explanation": _build_explanation(level, reasons, not_checked),
        "disclaimer": config.DISCLAIMER,
    }
    # Plain-language answer to "what made it fake?", built only from checks that fired.
    risk["why"] = explainer.explain(prediction, checks, risk)
    return risk


def _probability_text(probability: float) -> str:
    """Avoid claiming certainty: isotonic calibration can output exactly 0 or 1."""
    if probability >= 0.99:
        return "over 99%"
    if probability <= 0.01:
        return "under 1%"
    return f"{round(probability * 100, 1)}%"


def _build_reasons(prediction: dict, items: list[dict]) -> list[str]:
    reasons = []
    if prediction.get("available"):
        chance = _probability_text(prediction["probability_fake"])
        reasons.append(f"The ML model estimated the probability that this posting is fake at {chance} and classified it as {prediction['label']}.")
    else:
        reasons.append(f"The ML model did not produce a prediction: {prediction.get('reason', 'no text was available')}")
    reasons += [f"{item['details']} ({item['severity']} severity)" for item in items]
    return reasons


def _build_explanation(level: str, reasons: list[str], not_checked: list[str]) -> str:
    if level == NOT_ASSESSED:
        opening = "JobShield could not assess this posting's overall risk."
    else:
        opening = f"JobShield rated this posting {level} risk."
    closing = f" {len(not_checked)} checks could not run and are marked Not checked." if not_checked else ""
    return f"{opening} Reasons: {' '.join(reasons)}{closing} {config.DISCLAIMER}"
