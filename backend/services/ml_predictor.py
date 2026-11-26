"""Load the trained model and make explained predictions.

The model's probabilities are calibrated during training, so the confidence
shown to users comes only from calibrated values.
"""

from __future__ import annotations

import json
import sys
import threading

import joblib
import numpy as np

import config

# The cleaning and explanation code is shared with the training scripts.
if str(config.ML_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(config.ML_SRC_DIR))

from explain import explain_prediction  # noqa: E402
from preprocess import clean_text, ensure_nltk_data  # noqa: E402

_lock = threading.Lock()
_bundle = None


class ModelUnavailable(Exception):
    """The model files are missing or cannot be read."""


def load_bundle() -> dict:
    """Load the model once and keep it in memory for later requests."""
    global _bundle
    with _lock:
        if _bundle is None:
            try:
                calibrated = joblib.load(config.MODELS_DIR / "final_model.joblib")
                combiner = joblib.load(config.MODELS_DIR / "employer_combiner.joblib")
                metadata = json.loads((config.MODELS_DIR / "metadata.json").read_text(encoding="utf-8"))
            except (OSError, ValueError, ImportError, AttributeError) as error:
                raise ModelUnavailable(f"Model files could not be loaded: {type(error).__name__}") from error
            ensure_nltk_data()
            pipeline = calibrated.calibrated_classifiers_[0].estimator
            _bundle = {
                "calibrated": calibrated,
                "employer_combiner": combiner,
                "vectorizer": pipeline.named_steps["tfidf"],
                "classifier": pipeline.named_steps["clf"],
                "metadata": metadata,
            }
        return _bundle


def is_available() -> bool:
    try:
        load_bundle()
        return True
    except ModelUnavailable:
        return False


def vocabulary_coverage(cleaned: str, vectorizer) -> float:
    """Return the share of the cleaned words that the model saw during training."""
    tokens = cleaned.split()
    return sum(token in vectorizer.vocabulary_ for token in tokens) / len(tokens) if tokens else 0.0


def _with_employer_signals(bundle: dict, text_probability: float, signals: dict) -> float:
    """Adjust the text score using whether the portal's company page has a logo and an About section."""
    clipped = np.clip(text_probability, 1e-6, 1 - 1e-6)
    row = [[float(np.log(clipped / (1 - clipped))), int(signals["has_logo"]), int(signals["has_profile"])]]
    return float(bundle["employer_combiner"].predict_proba(row)[0, 1])


def predict(text: str, employer_signals: dict | None = None) -> dict:
    """Classify text. Returns available=False with a reason when a prediction would be meaningless.

    employer_signals is given only when a job portal's company page was actually read.
    """
    try:
        bundle = load_bundle()
    except ModelUnavailable as error:
        return {"available": False, "reason": str(error)}

    cleaned = clean_text(text)
    if len(text.split()) < config.MIN_ML_WORDS:
        return {"available": False, "reason": f"The text is too short for a prediction (minimum {config.MIN_ML_WORDS} words)."}
    known_words = bundle["vectorizer"].transform([cleaned]).nnz
    if known_words < config.MIN_ML_VOCABULARY_HITS:
        return {"available": False, "reason": "Too few words in this text were seen during training for a reliable prediction."}
    if vocabulary_coverage(cleaned, bundle["vectorizer"]) < config.MIN_ML_VOCABULARY_COVERAGE:
        return {"available": False, "reason": "Too many words were not seen during training. The model was trained on English job ads, so this text may be in another language."}

    text_probability = float(bundle["calibrated"].predict_proba([cleaned])[0, 1])
    metadata = bundle["metadata"]
    if employer_signals:
        probability_fake = _with_employer_signals(bundle, text_probability, employer_signals)
        threshold = metadata["employer_combiner"]["threshold"]
    else:
        probability_fake, threshold = text_probability, metadata["threshold"]
    is_fake = probability_fake >= threshold
    return {
        "available": True,
        "label": "Fake" if is_fake else "Genuine",
        "probability_fake": round(probability_fake, 4),
        # Confidence is the calibrated probability of the predicted class.
        "confidence": round(probability_fake if is_fake else 1 - probability_fake, 4),
        "threshold": threshold,
        "model_name": metadata["model_name"],
        "employer_signals_used": bool(employer_signals),
        "text_probability_fake": round(text_probability, 4),
        "top_words": explain_prediction(cleaned, bundle["vectorizer"], bundle["classifier"], top_n=10),
    }
