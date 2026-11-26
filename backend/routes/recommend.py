"""POST /api/recommend: job suggestions, only after a posting has qualified."""

import json

from flask import Blueprint, g, jsonify, request

import config
import models
from routes.auth import login_required
from services import recommender

recommend_bp = Blueprint("recommend", __name__)


@recommend_bp.post("/recommend")
@login_required
def recommend():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "Send a JSON object containing skills and analysis_id."}), 400

    skills, analysis_id = body.get("skills"), body.get("analysis_id")
    if not isinstance(skills, list) or not all(isinstance(s, str) for s in skills):
        return jsonify({"error": "skills must be a list of text values."}), 400
    if not isinstance(analysis_id, int) or isinstance(analysis_id, bool):
        return jsonify({"error": "analysis_id must be a number."}), 400
    skills = [s.strip() for s in skills if s.strip()]
    if not skills:
        return jsonify({"error": "Enter at least one skill."}), 400
    if len(skills) > config.MAX_SKILLS:
        return jsonify({"error": f"Enter at most {config.MAX_SKILLS} skills."}), 400

    with models.session_scope() as session:
        analysis = models.get_owned_analysis(session, analysis_id, g.user_id)
        if analysis is None:
            return jsonify({"error": "That analysis does not exist."}), 404

        block_reason = models.recommendation_block_reason(analysis)
        if block_reason:
            session.add(models.SkillSearch(analysis=analysis, skills_json=json.dumps(skills), withheld_reason=block_reason))
            return jsonify({"eligible": False, "reason": block_reason, "recommendations": []})

    outcome = recommender.recommend(skills)

    with models.session_scope() as session:
        search = models.SkillSearch(analysis_id=analysis_id, skills_json=json.dumps(skills), data_mode=outcome["data_mode"])
        session.add(search)
        for rank, item in enumerate(outcome["recommendations"], start=1):
            search.recommendations.append(
                models.Recommendation(
                    title=item["title"][:300], company=item["company"][:300], source=item["source"], apply_url=item["apply_url"],
                    link_label=item["link_label"], match_percent=item["match_percent"], similarity=item["similarity"],
                    rank=rank, payload_json=json.dumps(item),
                )
            )
    return jsonify({"eligible": True, **outcome})
