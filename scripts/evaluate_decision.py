"""Score the app's final Fake / Not fake answer on the held-out test set.

The Model Performance page scores the model alone. This scores what the user actually
sees: the model plus the wording rules, combined by the risk engine. Network checks
cannot be replayed on a dataset from years ago, so the employer and link layers are
not included. It uses the same split as train.py and changes nothing in the app.

Run from the project root:  .venv/bin/python scripts/evaluate_decision.py
"""

import json
import sys
from pathlib import Path

from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_score, recall_score
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "ml" / "src")]

from preprocess import prepare_dataset  # noqa: E402
from services import ml_predictor, risk_engine, text_rules  # noqa: E402
from train import SEED, TEST_SIZE  # noqa: E402

OUTPUT = ROOT / "ml" / "reports" / "decision_metrics.json"


def scores(y_true: list[int], y_pred: list[int]) -> dict:
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    return {
        "accuracy": round(accuracy_score(y_true, y_pred), 4),
        "precision": round(precision_score(y_true, y_pred, zero_division=0), 4),
        "recall": round(recall_score(y_true, y_pred, zero_division=0), 4),
        "f1": round(f1_score(y_true, y_pred, zero_division=0), 4),
        "tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp),
    }


def main() -> None:
    df, _ = prepare_dataset()
    _, test_df = train_test_split(df, test_size=TEST_SIZE, stratify=df["label"], random_state=SEED)

    y_true, model_only, final, unassessed = test_df["label"].tolist(), [], [], 0
    for text in test_df["combined_text"]:
        prediction = ml_predictor.predict(text)
        checks = text_rules.run_text_rules(text)
        classification = risk_engine.assess(prediction, checks)["classification"]
        unassessed += classification == risk_engine.UNKNOWN
        model_only.append(int(prediction.get("label") == "Fake"))
        final.append(int(classification == risk_engine.FAKE))

    report = {
        "rule": risk_engine.CLASSIFICATION_RULE,
        "test_rows": len(y_true),
        "test_fraud": sum(y_true),
        "could_not_be_assessed": unassessed,
        "model_only": scores(y_true, model_only),
        "final_decision": scores(y_true, final),
        "note": "Uses the model and the wording rules. Employer and link checks need live websites and are not part of this score. Ads that could not be assessed count as not flagged.",
    }
    OUTPUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
