"""Explain one prediction: which words pushed it toward "fake" or "genuine".

Each word's contribution is its TF-IDF weight in this document multiplied by
how strongly the model associates that word with fraud:
  - Naive Bayes: log P(word | fake) - log P(word | genuine)
  - Logistic Regression and Linear SVM: the word's learned coefficient
Positive contributions push toward "fake"; negative ones toward "genuine".

  - Ensembles: the average of their members' weights, each scaled to the same size

Tree, neighbour and neural models have no per-word weights of this kind, so they
return method "not_available" rather than an invented explanation.
"""

from __future__ import annotations

import numpy as np


def _word_weights(classifier) -> np.ndarray | None:
    """Return one fraud-association weight per vocabulary word, if the model has them."""
    if hasattr(classifier, "feature_log_prob_"):
        return classifier.feature_log_prob_[1] - classifier.feature_log_prob_[0]
    if hasattr(classifier, "coef_"):
        return np.asarray(classifier.coef_).ravel()
    if hasattr(classifier, "estimators_"):  # Voting or stacking ensemble.
        members = [weights for weights in map(_word_weights, classifier.estimators_) if weights is not None]
        if members:
            return np.mean([weights / np.abs(weights).max() for weights in members], axis=0)
    return None


def explain_prediction(clean_text: str, vectorizer, classifier, top_n: int = 10) -> dict:
    """Return the top words pushing this already-cleaned text each way."""
    weights = _word_weights(classifier)
    if weights is None:
        return {"method": "not_available", "toward_fake": [], "toward_genuine": []}

    document = vectorizer.transform([clean_text]).tocoo()
    vocabulary = vectorizer.get_feature_names_out()
    contributions = [
        {"word": str(vocabulary[index]), "contribution": round(float(value * weights[index]), 4)}
        for index, value in zip(document.col, document.data)
    ]
    contributions.sort(key=lambda item: item["contribution"], reverse=True)

    method = (
        "naive_bayes_log_probability" if hasattr(classifier, "feature_log_prob_")
        else "linear_coefficient" if hasattr(classifier, "coef_")
        else "ensemble_average_weight"
    )
    return {
        "method": method,
        "toward_fake": [c for c in contributions if c["contribution"] > 0][:top_n],
        "toward_genuine": [c for c in reversed(contributions) if c["contribution"] < 0][:top_n],
    }
