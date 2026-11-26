"""POST /api/analyze: check one job posting and save the result."""

from flask import Blueprint, g, jsonify, request

import config
import models
from routes.auth import login_required
from services import analyzer

analyze_bp = Blueprint("analyze", __name__)


def _validate(body) -> tuple[str, str, str | None]:
    """Return (description, url, error message or None)."""
    if not isinstance(body, dict):
        return "", "", "Send a JSON object containing description and/or url."
    description, url = body.get("description") or "", body.get("url") or ""
    if not isinstance(description, str) or not isinstance(url, str):
        return "", "", "description and url must be text."
    description, url = description.strip(), url.strip()
    if not description and not url:
        return "", "", "Provide a job description, a URL, or both."
    if len(description) > config.MAX_DESCRIPTION_CHARS:
        return "", "", f"The description is too long (maximum {config.MAX_DESCRIPTION_CHARS} characters)."
    if len(url) > config.MAX_URL_CHARS:
        return "", "", f"The URL is too long (maximum {config.MAX_URL_CHARS} characters)."
    return description, url, None


def _validate_company(body) -> tuple[str, str, str | None]:
    """Return (company name, company website, error message or None). Both are optional."""
    if not isinstance(body, dict):
        return "", "", None
    name, website = body.get("company_name") or "", body.get("company_website") or ""
    if not isinstance(name, str) or not isinstance(website, str):
        return "", "", "company_name and company_website must be text."
    if len(name) > config.MAX_COMPANY_NAME_CHARS or len(website) > config.MAX_URL_CHARS:
        return "", "", "The company name or website is too long."
    return name.strip(), website.strip(), None


@analyze_bp.post("/analyze")
@login_required
def analyze_job():
    body = request.get_json(silent=True)
    description, url, error = _validate(body)
    company_name, company_website, company_error = _validate_company(body)
    if error or company_error:
        return jsonify({"error": error or company_error}), 400

    result = analyzer.analyze(description, url, company_name, company_website)
    with models.session_scope() as session:
        analysis = models.save_analysis(session, result, g.user_id)
        response = models.analysis_to_dict(analysis)
    return jsonify(response), 201
