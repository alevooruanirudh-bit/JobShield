"""Service information: health, model metrics, and demo examples."""

import json

from flask import Blueprint, jsonify
from sqlalchemy import text

import config
import models
from services import ml_predictor

meta_bp = Blueprint("meta", __name__)


@meta_bp.get("/health")
def health():
    try:
        with models.session_scope() as session:
            session.execute(text("SELECT 1"))
        database_ok = True
    except Exception:
        database_ok = False
    model_ok = ml_predictor.is_available()
    return jsonify({"status": "ok" if database_ok and model_ok else "degraded", "database": database_ok, "model_loaded": model_ok}), 200


@meta_bp.get("/model-info")
def model_info():
    """Return the saved training metadata and the model comparison, unmodified."""
    try:
        metadata = json.loads((config.MODELS_DIR / "metadata.json").read_text(encoding="utf-8"))
        metrics = json.loads((config.PROJECT_ROOT / "ml" / "reports" / "metrics.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return jsonify({"error": "The model has not been trained yet. Run python ml/src/train.py."}), 503

    comparison = [
        {"key": key, "name": model["name"], "oof_f1": model["oof_f1"], **{m: model["test_metrics"][m] for m in ("accuracy", "precision_fraud", "recall_fraud", "f1_fraud", "pr_auc")}}
        for key, model in metrics["models"].items()
    ]
    return jsonify(
        {
            "metadata": metadata,
            "comparison": comparison,
            "dataset": metrics["preprocessing"],
            "split": metrics["split"],
            "majority_baseline": metrics["majority_baseline"],
            "robustness": metrics["robustness"],
        }
    )


def _final_decision() -> dict | None:
    """Scores of the app's final Fake / Not fake answer, from scripts/evaluate_decision.py."""
    try:
        return json.loads((config.PROJECT_ROOT / "ml" / "reports" / "decision_metrics.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


@meta_bp.get("/model-performance")
def model_performance():
    """Return every model's saved scores for the Model Performance page, unmodified."""
    try:
        metrics = json.loads((config.PROJECT_ROOT / "ml" / "reports" / "metrics.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return jsonify({"error": "The model has not been trained yet. Run python ml/src/train.py."}), 503

    models = [
        {
            "key": key, "name": model["name"], "family": model["family"], "oof_f1": model["oof_f1"], "oof_pr_auc": model["oof_pr_auc"], "threshold": model["threshold"],
            "metrics": model["test_metrics"], "f1_95_interval": model["f1_95_interval"], "harder": model["harder_conditions"], "refit_seconds": model["refit_seconds"],
        }
        for key, model in metrics["models"].items()
    ]
    deployed = metrics["deployed"]
    return jsonify(
        {
            "models": models,
            "selection": metrics["selection"],
            "deployed": {
                "key": deployed["key"], "name": deployed["name"], "calibration_method": deployed["calibration_method"], "threshold": deployed["threshold"],
                "test_metrics": deployed["test_metrics_at_threshold"], "f1_95_interval": deployed["f1_95_interval"],
            },
            "split": metrics["split"],
            "dataset": metrics["preprocessing"],
            "baseline": metrics["majority_baseline"],
            "extra_signals": metrics["extra_signals"],
            "final_decision": _final_decision(),
        }
    )


@meta_bp.get("/examples")
def examples():
    """Return one fake and one genuine sample from the held-out test set."""
    try:
        return jsonify(json.loads((config.DATA_DIR / "examples.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return jsonify({"error": "Examples are created by training. Run python ml/src/train.py."}), 503
