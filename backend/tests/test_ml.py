"""Cleaning, leakage safeguards, explanations, and a smoke test of the saved model."""

import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import MultinomialNB

import config
from services import ml_predictor

sys.path.insert(0, str(config.ML_SRC_DIR))

import evaluate  # noqa: E402
import explain  # noqa: E402
import preprocess  # noqa: E402
import train  # noqa: E402

REPORTS = config.PROJECT_ROOT / "ml" / "reports"


# ----- Cleaning -----


def test_clean_text_strips_masking_tokens():
    cleaned = preprocess.clean_text("Contact #EMAIL_ab12cd# or #URL_ff00# or #PHONE_123abc# about engineer role")
    assert "email" not in cleaned and "url" not in cleaned and "phone" not in cleaned
    assert "engineer" in cleaned


def test_clean_text_removes_html_urls_digits_punctuation():
    assert preprocess.clean_text("<p>Earn 500!! visit https://x.com/a now</p>") == "earn visit"


def test_clean_text_splits_joined_words_and_removes_stopwords():
    assert preprocess.clean_text("great teamWe are building") == "great team building"


def test_clean_text_lemmatizes():
    assert preprocess.clean_text("engineers") == "engineer"


@pytest.mark.parametrize("value", [None, "", "   ", float("nan")])
def test_clean_text_handles_missing(value):
    assert preprocess.clean_text(value) == ""


# ----- Leakage safeguards -----


@pytest.fixture(scope="module")
def metrics():
    return json.loads((REPORTS / "metrics.json").read_text(encoding="utf-8"))


def test_no_text_is_shared_between_train_and_test(metrics):
    assert metrics["split"]["shared_texts_between_train_and_test"] == 0


def test_processed_data_has_no_duplicates_or_masking_tokens():
    data = pd.read_csv(config.PROJECT_ROOT / "ml" / "data" / "processed" / "clean_dataset.csv")
    assert not data["clean_text"].duplicated().any()
    assert not data["clean_text"].str.contains(r"\b(?:email|url|phone)_[0-9a-f]{6,}", regex=True).any()


def test_every_candidate_fits_tfidf_and_smote_inside_the_pipeline():
    for name, _, pipeline, _ in train.candidate_models().values():
        steps = [step for step, _ in pipeline.steps]
        assert steps[0] == "tfidf" and steps[-1] == "clf", name
        assert type(pipeline).__module__.startswith("imblearn"), name


def test_both_imbalance_strategies_are_compared():
    keys = set(train.candidate_models())
    assert {"mnb_smote", "mnb_no_smote", "lr_smote", "lr_class_weight", "rf_smote", "rf_class_weight", "svm_smote", "svm_class_weight"} <= keys


def test_deployed_model_is_the_training_data_winner_unless_overridden(metrics):
    best = max(model["oof_f1"] for model in metrics["models"].values())
    assert metrics["selection"]["best_by_cv_score"] == best
    assert metrics["models"][metrics["deployed"]["key"]]["oof_f1"] == best


def test_every_model_has_all_scores(metrics):
    for model in metrics["models"].values():
        for name in ("accuracy", "precision_fraud", "recall_fraud", "f1_fraud", "mcc", "roc_auc", "pr_auc", "brier", "log_loss", "r2_probability"):
            assert model["test_metrics"][name] is not None


def test_comparison_csv_matches_metrics_json(metrics):
    table = pd.read_csv(REPORTS / "comparison.csv").set_index("key")
    for key, model in metrics["models"].items():
        for name in ("accuracy", "precision_fraud", "recall_fraud", "f1_fraud", "roc_auc", "pr_auc"):
            assert table.loc[key, name] == pytest.approx(model["test_metrics"][name])


def test_compute_metrics_on_known_values():
    result = evaluate.compute_metrics(np.array([0, 0, 1, 1]), np.array([0, 1, 1, 1]), np.array([0.1, 0.6, 0.7, 0.9]))
    assert result["confusion_matrix"] == {"tn": 1, "fp": 1, "fn": 0, "tp": 2}
    assert result["recall_fraud"] == 1.0
    assert result["precision_fraud"] == pytest.approx(0.6667)


# ----- Explanations -----

TEXTS = ["earn money home fee", "fee money earn easy", "engineer python team", "python developer team"]
LABELS = [1, 1, 0, 0]


def test_naive_bayes_explanation_direction():
    vectorizer = TfidfVectorizer().fit(TEXTS)
    model = MultinomialNB().fit(vectorizer.transform(TEXTS), LABELS)
    result = explain.explain_prediction("fee python", vectorizer, model)
    assert result["toward_fake"][0]["word"] == "fee"
    assert result["toward_genuine"][0]["word"] == "python"


def test_linear_explanation_direction():
    vectorizer = TfidfVectorizer().fit(TEXTS)
    model = LogisticRegression().fit(vectorizer.transform(TEXTS), LABELS)
    result = explain.explain_prediction("fee python", vectorizer, model)
    assert result["method"] == "linear_coefficient"
    assert result["toward_fake"][0]["word"] == "fee"


def test_model_without_word_weights_gives_no_invented_explanation():
    class NoWeights:
        pass

    assert explain.explain_prediction("x", None, NoWeights())["method"] == "not_available"


# ----- Saved model -----


def test_saved_files_load_and_agree():
    model = joblib.load(config.MODELS_DIR / "final_model.joblib")
    vectorizer = joblib.load(config.MODELS_DIR / "tfidf_vectorizer.joblib")
    assert len(vectorizer.vocabulary_) == len(model.calibrated_classifiers_[0].estimator.named_steps["tfidf"].vocabulary_)


def test_metadata_matches_metrics(metrics):
    metadata = json.loads((config.MODELS_DIR / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["test_metrics"] == metrics["deployed"]["test_metrics_at_threshold"]
    assert metadata["threshold"] == metrics["deployed"]["threshold"]
    assert metadata["dataset_sha256"] == metrics["dataset"]["sha256"]


def test_prediction_probability_is_valid():
    text = "We are looking for an experienced software engineer to join our team and build web services. " * 3
    result = ml_predictor.predict(text)
    assert result["available"] is True
    assert 0 <= result["probability_fake"] <= 1
    assert result["label"] in ("Fake", "Genuine")


def test_examples_are_classified_as_labelled():
    examples = json.loads((config.DATA_DIR / "examples.json").read_text(encoding="utf-8"))
    assert ml_predictor.predict(examples["fake"]["description"])["label"] == "Fake"
    assert ml_predictor.predict(examples["genuine"]["description"])["label"] == "Genuine"


def test_non_english_text_gets_no_prediction():
    dutch = (
        "Wij zoeken een ervaren medewerker voor onze klantenservice in Utrecht. Je werkt samen met collega's "
        "aan projecten voor grote organisaties en je krijgt een goed salaris met uitstekende arbeidsvoorwaarden. "
        "Heb jij ervaring met het begeleiden van klanten en vind je het leuk om problemen op te lossen? Solliciteer dan vandaag nog."
    )
    assert ml_predictor.predict(dutch)["available"] is False


def test_examples_contain_no_replacement_word_from_masking():
    examples = json.loads((config.DATA_DIR / "examples.json").read_text(encoding="utf-8"))
    assert "[removed]" not in examples["fake"]["description"] + examples["genuine"]["description"]


def test_employer_signals_change_the_score():
    text = "We are looking for an experienced software engineer to join our team and build web services. " * 3
    plain = ml_predictor.predict(text)
    weak = ml_predictor.predict(text, {"has_logo": False, "has_profile": False})
    strong = ml_predictor.predict(text, {"has_logo": True, "has_profile": True})
    assert plain["employer_signals_used"] is False and strong["employer_signals_used"] is True
    assert weak["probability_fake"] > strong["probability_fake"]


def test_too_short_text_gets_no_prediction():
    assert ml_predictor.predict("short text")["available"] is False
