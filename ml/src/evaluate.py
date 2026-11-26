"""Metrics, charts and robustness checks for trained models.

Everything here runs on the held-out test set after all model choices have
been made on the training data. Nothing computed here feeds back into training.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # Render to files; no display is needed.
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.calibration import calibration_curve
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    balanced_accuracy_score,
    brier_score_loss,
    cohen_kappa_score,
    confusion_matrix,
    f1_score,
    fbeta_score,
    log_loss,
    matthews_corrcoef,
    precision_recall_curve,
    precision_score,
    r2_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)

from explain import explain_prediction

# Chart styling: a colour-blind-checked palette, thin marks and quiet axes.
SERIES_COLOURS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]
SEQUENTIAL_BLUE = ["#cde2fb", "#86b6ef", "#3987e5", "#1c5cab", "#0d366b"]
INK, INK_SECONDARY, MUTED, GRID, AXIS, SURFACE = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7", "#fcfcfb"

plt.rcParams.update(
    {
        "font.family": "sans-serif",
        "font.size": 10,
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "axes.edgecolor": AXIS,
        "axes.labelcolor": INK_SECONDARY,
        "axes.titlecolor": INK,
        "axes.titlesize": 12,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.color": GRID,
        "grid.linewidth": 0.8,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "legend.frameon": False,
        "savefig.dpi": 150,
        "savefig.bbox": "tight",
    }
)


def compute_metrics(y_true, y_pred, y_score, y_proba=None) -> dict:
    """Return all reported metrics. y_score is any score that ranks fraud higher.

    y_proba, when given, must be real probabilities. It enables three more scores:
      - Brier score and log loss: the error of the probabilities (lower is better).
      - R-squared: 1 - Brier / variance of the labels. R-squared is a regression
        measure, so here it is computed on the probabilities. 1 is perfect and 0 is
        no better than always predicting the overall fraud rate.
    """
    matrix = confusion_matrix(y_true, y_pred, labels=[0, 1])
    (tn, fp), (fn, tp) = matrix.tolist()
    probability_scores = (
        {
            "brier": round(brier_score_loss(y_true, y_proba), 5),
            "log_loss": round(log_loss(y_true, np.clip(y_proba, 1e-6, 1 - 1e-6), labels=[0, 1]), 4),
            "r2_probability": round(r2_score(y_true, y_proba), 4),
        }
        if y_proba is not None
        else {"brier": None, "log_loss": None, "r2_probability": None}
    )
    return {
        **probability_scores,
        "balanced_accuracy": round(balanced_accuracy_score(y_true, y_pred), 4),
        "specificity": round(tn / (tn + fp), 4) if tn + fp else 0.0,
        "f2_fraud": round(fbeta_score(y_true, y_pred, beta=2, pos_label=1, zero_division=0), 4),
        "mcc": round(matthews_corrcoef(y_true, y_pred), 4),
        "cohen_kappa": round(cohen_kappa_score(y_true, y_pred), 4),
        "accuracy": round(accuracy_score(y_true, y_pred), 4),
        "precision_fraud": round(precision_score(y_true, y_pred, pos_label=1, zero_division=0), 4),
        "recall_fraud": round(recall_score(y_true, y_pred, pos_label=1, zero_division=0), 4),
        "f1_fraud": round(f1_score(y_true, y_pred, pos_label=1, zero_division=0), 4),
        "precision_macro": round(precision_score(y_true, y_pred, average="macro", zero_division=0), 4),
        "recall_macro": round(recall_score(y_true, y_pred, average="macro", zero_division=0), 4),
        "f1_macro": round(f1_score(y_true, y_pred, average="macro", zero_division=0), 4),
        "roc_auc": round(roc_auc_score(y_true, y_score), 4),
        "pr_auc": round(average_precision_score(y_true, y_score), 4),
        "confusion_matrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
    }


def bootstrap_f1_interval(y_true, y_pred, resamples: int = 1000, seed: int = 42) -> list[float]:
    """Return a 95% interval for fraud F1 by resampling the test set with replacement.

    It shows how much a score could move by chance, so small gaps are not over-read.
    """
    generator = np.random.default_rng(seed)
    scores = [
        f1_score(y_true[picked], y_pred[picked], pos_label=1, zero_division=0)
        for picked in (generator.integers(0, len(y_true), len(y_true)) for _ in range(resamples))
    ]
    return [round(float(np.percentile(scores, 2.5)), 4), round(float(np.percentile(scores, 97.5)), 4)]


def fraud_scores(model, texts) -> np.ndarray:
    """Return a ranking score: probabilities if available, else SVM margins."""
    if hasattr(model, "predict_proba"):
        return model.predict_proba(texts)[:, 1]
    return model.decision_function(texts)


def majority_baseline(y_test: np.ndarray) -> dict:
    """Score a useless model that always answers "genuine"."""
    predictions = np.zeros_like(y_test)
    return {
        "accuracy": round(accuracy_score(y_test, predictions), 4),
        "recall_fraud": 0.0,
        "f1_fraud": 0.0,
        "note": "Predicts genuine for every posting and detects no fraud.",
    }


def plot_confusion(matrix: dict, title: str, path: Path) -> None:
    grid = np.array([[matrix["tn"], matrix["fp"]], [matrix["fn"], matrix["tp"]]])
    cmap = matplotlib.colors.LinearSegmentedColormap.from_list("blue", SEQUENTIAL_BLUE)
    fig, ax = plt.subplots(figsize=(4.2, 3.6))
    # A log scale keeps the small fraud cells visible beside the very large TN cell.
    ax.imshow(grid + 1, cmap=cmap, norm=matplotlib.colors.LogNorm(vmin=1, vmax=grid.max() + 1))
    ax.grid(False)
    ax.set_xticks([0, 1], ["Genuine", "Fake"])
    ax.set_yticks([0, 1], ["Genuine", "Fake"])
    ax.set_xlabel("Predicted")
    ax.set_ylabel("Actual")
    ax.set_title(title)
    for spine in ax.spines.values():
        spine.set_visible(False)
    for row in range(2):
        for col in range(2):
            value = grid[row, col]
            dark_cell = np.log1p(value) > 0.55 * np.log1p(grid.max())
            ax.text(col, row, str(value), ha="center", va="center", fontsize=13,
                    color="#ffffff" if dark_cell else INK)
    fig.savefig(path)
    plt.close(fig)


def plot_roc_pr(curves: dict, y_test: np.ndarray, reports_dir: Path) -> None:
    """Draw one ROC chart and one precision-recall chart. curves = {label: scores}."""
    fig, ax = plt.subplots(figsize=(5.6, 4.4))
    for colour, (label, scores) in zip(SERIES_COLOURS, curves.items()):
        fpr, tpr, _ = roc_curve(y_test, scores)
        ax.plot(fpr, tpr, color=colour, linewidth=2, label=f"{label} (AUC {roc_auc_score(y_test, scores):.3f})")
    ax.plot([0, 1], [0, 1], color=MUTED, linewidth=1, linestyle="--", label="Random guess")
    ax.set(xlabel="False positive rate", ylabel="True positive rate", title="ROC curves on the test set")
    ax.legend(loc="lower right")
    fig.savefig(reports_dir / "roc_curves.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(5.6, 4.4))
    for colour, (label, scores) in zip(SERIES_COLOURS, curves.items()):
        precision, recall, _ = precision_recall_curve(y_test, scores)
        ap = average_precision_score(y_test, scores)
        ax.plot(recall, precision, color=colour, linewidth=2, label=f"{label} (AP {ap:.3f})")
    prevalence = float(np.mean(y_test))
    ax.axhline(prevalence, color=MUTED, linewidth=1, linestyle="--", label=f"Fraud prevalence ({prevalence:.3f})")
    ax.set(xlabel="Recall (fraud)", ylabel="Precision (fraud)", title="Precision-recall curves on the test set")
    ax.legend(loc="lower left")
    fig.savefig(reports_dir / "pr_curves.png")
    plt.close(fig)


def plot_f1_comparison(comparison: pd.DataFrame, path: Path) -> None:
    ordered = comparison.sort_values("f1_fraud")
    fig, ax = plt.subplots(figsize=(6.8, max(3.8, 0.34 * len(ordered))))
    bars = ax.barh(ordered["model"], ordered["f1_fraud"], color=SERIES_COLOURS[0], height=0.55)
    ax.bar_label(bars, fmt="%.3f", padding=4, color=INK_SECONDARY)
    ax.set_xlim(0, 1)
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", colors=INK_SECONDARY)
    ax.set_xlabel("F1 score for the fraud class")
    ax.set_title("Model comparison on the test set")
    fig.savefig(path)
    plt.close(fig)


def plot_calibration(y_test, raw_scores, calibrated_scores, raw_label: str, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(5.2, 4.4))
    for colour, label, scores in (
        (SERIES_COLOURS[0], f"{raw_label} (uncalibrated)", raw_scores),
        (SERIES_COLOURS[1], "Calibrated", calibrated_scores),
    ):
        observed, predicted = calibration_curve(y_test, scores, n_bins=5, strategy="uniform")
        ax.plot(predicted, observed, color=colour, linewidth=2, marker="o", markersize=5, label=label)
    ax.plot([0, 1], [0, 1], color=MUTED, linewidth=1, linestyle="--", label="Perfect calibration")
    ax.set(xlabel="Predicted probability of fraud", ylabel="Observed fraud rate", title="Calibration on the test set")
    ax.legend(loc="lower right")
    fig.savefig(path)
    plt.close(fig)


def near_duplicate_similarity(vectorizer, train_text, test_text) -> np.ndarray:
    """For each test document, return its highest cosine similarity to any training document.

    Exact duplicates are already gone, but templated ads that differ by a few
    words can remain. High similarity means a test ad is nearly a training ad.
    """
    train_matrix = vectorizer.transform(train_text)
    test_matrix = vectorizer.transform(test_text)
    # TF-IDF vectors are length-normalised, so the dot product is the cosine similarity.
    similarity = test_matrix @ train_matrix.T
    return np.asarray(similarity.max(axis=1).todense()).ravel()


def subset_metrics(y, proba, threshold, mask) -> dict:
    """Score only the rows selected by mask."""
    result = compute_metrics(y[mask], (proba[mask] >= threshold).astype(int), proba[mask], proba[mask])
    result["rows"] = int(mask.sum())
    result["fraud_rows"] = int(y[mask].sum())
    return result


def error_examples(test_df, proba, threshold, vectorizer, classifier, limit=5) -> dict:
    """Return the most confident false positives and false negatives."""
    frame = test_df.assign(proba=proba, predicted=(proba >= threshold).astype(int))

    def describe(rows) -> list[dict]:
        examples = []
        for row in rows.itertuples():
            explanation = explain_prediction(row.clean_text, vectorizer, classifier, top_n=5)
            examples.append(
                {
                    "job_id": str(row.job_id),
                    "title": row.title,
                    "probability_fake": round(float(row.proba), 4),
                    "excerpt": row.description[:300],
                    "top_toward_fake": [w["word"] for w in explanation["toward_fake"]],
                    "top_toward_genuine": [w["word"] for w in explanation["toward_genuine"]],
                }
            )
        return examples

    false_positives = frame[(frame.label == 0) & (frame.predicted == 1)].nlargest(limit, "proba")
    false_negatives = frame[(frame.label == 1) & (frame.predicted == 0)].nsmallest(limit, "proba")
    return {"false_positives": describe(false_positives), "false_negatives": describe(false_negatives)}
