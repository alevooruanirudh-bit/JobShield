"""Each user's own past analyses: list, view one, delete one."""

from flask import Blueprint, g, jsonify
from sqlalchemy import select

import models
from routes.auth import login_required
from services import risk_engine

history_bp = Blueprint("history", __name__)

# Another user's analysis gets this same reply, so ids reveal nothing about other accounts.
NOT_FOUND = {"error": "That analysis does not exist."}


@history_bp.get("/history")
@login_required
def list_history():
    with models.session_scope() as session:
        rows = session.scalars(select(models.Analysis).where(models.Analysis.user_id == g.user_id).order_by(models.Analysis.id.desc()).limit(200)).all()
        items = [
            {
                "id": row.id,
                "created_at": models.iso_utc(row.created_at),
                "url": row.url,
                "excerpt": row.analyzed_text[:140],
                "classification": risk_engine.classify(row.risk_level, row.prediction_label),
                "prediction_label": row.prediction_label,
                "confidence": row.confidence,
                "risk_level": row.risk_level,
                "risk_score": row.risk_score,
            }
            for row in rows
        ]
    return jsonify({"items": items})


@history_bp.get("/history/<int:analysis_id>")
@login_required
def get_history_item(analysis_id: int):
    with models.session_scope() as session:
        analysis = models.get_owned_analysis(session, analysis_id, g.user_id)
        if analysis is None:
            return jsonify(NOT_FOUND), 404
        return jsonify(models.analysis_to_dict(analysis))


@history_bp.delete("/history/<int:analysis_id>")
@login_required
def delete_history_item(analysis_id: int):
    with models.session_scope() as session:
        analysis = models.get_owned_analysis(session, analysis_id, g.user_id)
        if analysis is None:
            return jsonify(NOT_FOUND), 404
        session.delete(analysis)
    return jsonify({"deleted": analysis_id})
