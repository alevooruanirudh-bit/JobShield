"""End-to-end training: raw CSV -> model study -> calibrated deployed model -> reports.

Order of work (the order is what prevents leakage):
  1. Clean the data and remove duplicates.
  2. Split 80/20. The test set is then left alone.
  3. Tune every candidate with cross-validation on the training set only.
  4. Choose the deployed model and its threshold from training data only.
  5. Evaluate everything once on the test set and save the reports.

Usage:
  python ml/src/train.py                         full run
  python ml/src/train.py --skip-search           reuse saved best hyperparameters
  python ml/src/train.py --deploy-model mnb_no_smote   deploy a chosen model instead
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import sys
import time
from datetime import datetime, timezone
from importlib.metadata import version

import joblib
import numpy as np
import pandas as pd
from imblearn.over_sampling import SMOTE
from imblearn.pipeline import Pipeline
from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.decomposition import TruncatedSVD
from sklearn.ensemble import (
    ExtraTreesClassifier,
    HistGradientBoostingClassifier,
    RandomForestClassifier,
    StackingClassifier,
    VotingClassifier,
)
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression, SGDClassifier
from sklearn.metrics import average_precision_score, brier_score_loss, f1_score, precision_recall_curve
from sklearn.model_selection import GridSearchCV, StratifiedKFold, cross_val_predict, train_test_split
from sklearn.naive_bayes import ComplementNB, MultinomialNB
from sklearn.neighbors import KNeighborsClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.svm import LinearSVC
from sklearn.tree import DecisionTreeClassifier

import dataset_report
import evaluate as ev
from preprocess import AD_COLUMNS, MASK_TOKEN_RE, clean_text, prepare_dataset

SEED = 42
TEST_SIZE = 0.20
CV_FOLDS = 5
MAX_FEATURES = 50_000
SVD_COMPONENTS = 300

ROOT = dataset_report.PROJECT_ROOT
REPORTS = ROOT / "ml" / "reports"
MODELS = ROOT / "ml" / "models"
PROCESSED = ROOT / "ml" / "data" / "processed"
BEST_PARAMS_JSON = REPORTS / "best_params.json"
EXAMPLES_JSON = ROOT / "backend" / "data" / "examples.json"
NOT_JSON = ("estimator", "platt")  # Fitted objects that cannot be written to a report.


def make_pipeline(classifier, use_smote: bool, use_svd: bool = False) -> Pipeline:
    """Build TF-IDF -> (optional SVD) -> (optional SMOTE) -> classifier.

    Because every step is inside the pipeline, cross-validation re-fits them on
    each training fold, so validation folds never influence them. The imblearn
    Pipeline applies SMOTE during fit only, never during prediction.

    SVD compresses the sparse word features to a few hundred dense ones, which
    gradient boosting and neural networks need.
    """
    steps = [
        (
            "tfidf",
            TfidfVectorizer(
                lowercase=False,  # clean_text() has already lower-cased.
                token_pattern=r"(?u)\b\w+\b",
                sublinear_tf=True,
                min_df=2,
                max_features=MAX_FEATURES,
            ),
        )
    ]
    if use_svd:
        steps.append(("svd", TruncatedSVD(n_components=SVD_COMPONENTS, random_state=SEED)))
    if use_smote:
        steps.append(("smote", SMOTE(random_state=SEED)))
    steps.append(("clf", classifier))
    return Pipeline(steps)


def _lr(**kwargs):
    return LogisticRegression(solver="liblinear", max_iter=2000, random_state=SEED, **kwargs)


def _svm(**kwargs):
    return LinearSVC(dual="auto", max_iter=5000, random_state=SEED, **kwargs)


def _sgd(**kwargs):
    return SGDClassifier(loss="modified_huber", class_weight="balanced", max_iter=2000, random_state=SEED, **kwargs)


def candidate_models() -> dict:
    """Return {key: (display name, family, pipeline, hyperparameter grid)}."""
    ngrams = {"tfidf__ngram_range": [(1, 1), (1, 2)]}
    unigrams = {"tfidf__ngram_range": [(1, 1)]}  # Used by the slowest models.
    alphas = {"clf__alpha": [0.01, 0.1, 0.5, 1.0]}
    lr_c = {"clf__C": [0.1, 1, 10, 100]}
    svm_c = {"clf__C": [0.01, 0.1, 1, 10]}
    forest_grid = {**unigrams, "clf__max_depth": [None, 100], "clf__min_samples_leaf": [1, 2]}

    def forest(**kwargs):
        return RandomForestClassifier(n_estimators=200, n_jobs=1, random_state=SEED, **kwargs)

    extra_trees = ExtraTreesClassifier(n_estimators=200, n_jobs=1, class_weight="balanced", random_state=SEED)
    tree = DecisionTreeClassifier(class_weight="balanced", random_state=SEED)
    neighbours = KNeighborsClassifier(metric="cosine", algorithm="brute", weights="distance")
    # early_stopping defaults to "auto", which switches on only above 10,000 rows. That would make
    # the cross-validation folds and the final fit train differently, so it is set explicitly.
    boosting = HistGradientBoostingClassifier(class_weight="balanced", early_stopping=False, random_state=SEED)
    network = MLPClassifier(hidden_layer_sizes=(128,), early_stopping=True, max_iter=300, random_state=SEED)

    return {
        # MultinomialNB has no class_weight; its equivalent is a uniform prior (fit_prior=False).
        "mnb_no_smote": ("Naive Bayes (no SMOTE)", "mnb", make_pipeline(MultinomialNB(), False), {**ngrams, **alphas, "clf__fit_prior": [True, False]}),
        "mnb_smote": ("Naive Bayes (SMOTE)", "mnb", make_pipeline(MultinomialNB(), True), {**ngrams, **alphas}),
        "cnb": ("Complement Naive Bayes", "cnb", make_pipeline(ComplementNB(), False), {**ngrams, **alphas}),
        "lr_class_weight": ("Logistic Regression (class weight)", "lr", make_pipeline(_lr(class_weight="balanced"), False), {**ngrams, **lr_c}),
        "lr_smote": ("Logistic Regression (SMOTE)", "lr", make_pipeline(_lr(), True), {**ngrams, **lr_c}),
        "svm_class_weight": ("Linear SVM (class weight)", "svm", make_pipeline(_svm(class_weight="balanced"), False), {**ngrams, **svm_c}),
        "svm_smote": ("Linear SVM (SMOTE)", "svm", make_pipeline(_svm(), True), {**ngrams, **svm_c}),
        "sgd": ("SGD Classifier (modified Huber)", "sgd", make_pipeline(_sgd(), False), {**ngrams, "clf__alpha": [1e-6, 1e-5, 1e-4]}),
        "rf_class_weight": ("Random Forest (class weight)", "rf", make_pipeline(forest(class_weight="balanced"), False), forest_grid),
        "rf_smote": ("Random Forest (SMOTE)", "rf", make_pipeline(forest(), True), forest_grid),
        "extra_trees": ("Extra Trees (class weight)", "trees", make_pipeline(extra_trees, False), forest_grid),
        "decision_tree": ("Decision Tree (class weight)", "tree", make_pipeline(tree, False), {**unigrams, "clf__max_depth": [20, 50, None]}),
        "knn": ("k-Nearest Neighbours (cosine)", "knn", make_pipeline(neighbours, False), {**unigrams, "clf__n_neighbors": [3, 5, 11]}),
        "svd_boosting": ("Gradient Boosting (on SVD features)", "boosting", make_pipeline(boosting, False, use_svd=True), {**unigrams, "clf__learning_rate": [0.05, 0.1]}),
        "svd_mlp": ("Neural Network (MLP on SVD, SMOTE)", "mlp", make_pipeline(network, True, use_svd=True), {**unigrams, "clf__alpha": [1e-4, 1e-2]}),
    }


def ensemble_candidates(results: dict) -> dict:
    """Combine the tuned linear models. Built after tuning, using their best settings."""

    def best(key: str, name: str):
        return results[key]["best_params"][f"clf__{name}"]

    def members() -> dict:
        return {
            "lr": _lr(class_weight="balanced", C=best("lr_class_weight", "C")),
            "cnb": ComplementNB(alpha=best("cnb", "alpha")),
            "sgd": _sgd(alpha=best("sgd", "alpha")),
            "svm": _svm(class_weight="balanced", C=best("svm_class_weight", "C")),
        }

    both_ngrams = {"tfidf__ngram_range": [(1, 2)]}
    probability_members = [(name, model) for name, model in members().items() if name != "svm"]  # Soft voting needs probabilities.
    stack_members = [(name, model) for name, model in members().items() if name != "sgd"]
    voting = VotingClassifier(probability_members, voting="soft")
    stacking = StackingClassifier(stack_members, final_estimator=LogisticRegression(class_weight="balanced", max_iter=2000), cv=3)
    return {
        "voting": ("Voting Ensemble (LR + CNB + SGD)", "ensemble", make_pipeline(voting, False), both_ngrams),
        "stacking": ("Stacking Ensemble (LR + CNB + SVM)", "ensemble", make_pipeline(stacking, False), both_ngrams),
    }


def json_safe_params(params: dict) -> dict:
    """Convert tuples to lists so hyperparameters can be stored as JSON."""
    return {key: (list(value) if isinstance(value, tuple) else value) for key, value in params.items()}


def restore_params(params: dict) -> dict:
    """Undo json_safe_params: scikit-learn expects ngram_range to be a tuple."""
    return {key: (tuple(value) if isinstance(value, list) else value) for key, value in params.items()}


def tune_models(candidates: dict, x_train, y_train) -> dict:
    """Grid-search every candidate on the training set, scoring fraud-class F1."""
    results = {}
    cv = StratifiedKFold(n_splits=CV_FOLDS, shuffle=True, random_state=SEED)
    for key, (name, family, pipeline, grid) in candidates.items():
        started = time.perf_counter()
        search = GridSearchCV(pipeline, grid, scoring="f1", cv=cv, n_jobs=-1, refit=True)
        search.fit(x_train, y_train)
        results[key] = {
            "name": name,
            "family": family,
            "estimator": search.best_estimator_,
            "best_params": json_safe_params(search.best_params_),
            "cv_f1": round(float(search.best_score_), 4),
            "cv_f1_std": round(float(search.cv_results_["std_test_score"][search.best_index_]), 4),
            "refit_seconds": round(float(search.refit_time_), 2),
            "search_seconds": round(time.perf_counter() - started, 2),
        }
        print(f"  {name}: CV F1 {results[key]['cv_f1']} in {results[key]['search_seconds']}s  {results[key]['best_params']}", flush=True)
    return results


def refit_with_saved_params(candidates: dict, x_train, y_train) -> dict:
    """Skip the grid search and refit using a previous run's best hyperparameters."""
    saved = json.loads(BEST_PARAMS_JSON.read_text(encoding="utf-8"))
    results = {}
    for key, (name, family, pipeline, _) in candidates.items():
        started = time.perf_counter()
        estimator = clone(pipeline).set_params(**restore_params(saved[key]["best_params"]))
        estimator.fit(x_train, y_train)
        elapsed = round(time.perf_counter() - started, 2)
        results[key] = {**saved[key], "name": name, "family": family, "estimator": estimator, "refit_seconds": elapsed}
        print(f"  {name}: refit in {elapsed}s", flush=True)
    return results


def best_f1_threshold(y_true, probabilities) -> tuple[float, float]:
    """Return (threshold, F1) for the cut-off that maximises fraud-class F1."""
    precision, recall, thresholds = precision_recall_curve(y_true, probabilities)
    f1 = 2 * precision[:-1] * recall[:-1] / np.clip(precision[:-1] + recall[:-1], 1e-12, None)
    best = int(np.argmax(f1))
    return round(float(thresholds[best]), 4), round(float(f1[best]), 4)


def logit(probability) -> np.ndarray:
    clipped = np.clip(probability, 1e-6, 1 - 1e-6)
    return np.log(clipped / (1 - clipped))


def _as_link(estimator, scores: np.ndarray) -> np.ndarray:
    """Put probabilities and SVM margins on one comparable scale, as a single column."""
    return (logit(scores) if hasattr(estimator, "predict_proba") else scores).reshape(-1, 1)


def score_on_equal_terms(result: dict, x_train, y_train) -> None:
    """Give a model calibrated probabilities and its own threshold, using training data only.

    Models differ in how sensible their default cut-off is, and SVMs output no
    probabilities at all. Out-of-fold scores are mapped to probabilities with one
    logistic curve, and each model gets the threshold that suits it. This is a fair
    basis for comparing every model and for choosing which one to deploy.
    """
    estimator = result["estimator"]
    cv = StratifiedKFold(n_splits=CV_FOLDS, shuffle=True, random_state=SEED)
    method = "predict_proba" if hasattr(estimator, "predict_proba") else "decision_function"
    out_of_fold = cross_val_predict(clone(estimator), x_train, y_train, cv=cv, method=method, n_jobs=-1)
    if method == "predict_proba":
        out_of_fold = out_of_fold[:, 1]
    platt = LogisticRegression(C=1e6, max_iter=2000).fit(_as_link(estimator, out_of_fold), y_train)
    probabilities = platt.predict_proba(_as_link(estimator, out_of_fold))[:, 1]
    result["platt"] = platt
    result["threshold"], result["oof_f1"] = best_f1_threshold(y_train, probabilities)
    result["oof_pr_auc"] = round(float(average_precision_score(y_train, probabilities)), 4)


def equal_terms_probability(result: dict, texts) -> np.ndarray:
    estimator = result["estimator"]
    return result["platt"].predict_proba(_as_link(estimator, ev.fraud_scores(estimator, texts)))[:, 1]


def choose_deploy_key(results: dict, requested: str | None) -> str:
    """Pick the requested model, or the one with the best out-of-fold F1 on training data."""
    if requested:
        if requested not in results:
            sys.exit(f"Unknown model '{requested}'. Choose from: {', '.join(results)}")
        return requested
    return max(results, key=lambda key: results[key]["oof_f1"])


def fit_calibrated(pipeline, x_train, y_train) -> dict:
    """Calibrate the deployed model and choose its decision threshold on training data.

    Isotonic and sigmoid calibration are compared by out-of-fold Brier score.
    ensemble=False gives one pipeline refit on all training data plus one
    calibrator learned from out-of-fold predictions, so the calibrator never
    sees probabilities for documents the model was trained on.
    """
    inner = StratifiedKFold(n_splits=CV_FOLDS, shuffle=True, random_state=SEED)
    outer = StratifiedKFold(n_splits=CV_FOLDS, shuffle=True, random_state=SEED + 1)

    def calibrator(method):
        return CalibratedClassifierCV(clone(pipeline), method=method, cv=inner, ensemble=False)

    out_of_fold = {
        method: cross_val_predict(calibrator(method), x_train, y_train, cv=outer, method="predict_proba", n_jobs=-1)[:, 1]
        for method in ("isotonic", "sigmoid")
    }
    briers = {method: round(float(brier_score_loss(y_train, p)), 5) for method, p in out_of_fold.items()}
    method = min(briers, key=briers.get)
    threshold, oof_f1 = best_f1_threshold(y_train, out_of_fold[method])

    started = time.perf_counter()
    calibrated = calibrator(method).fit(x_train, y_train)
    return {
        "model": calibrated,
        "method": method,
        "oof_brier": briers,
        "oof_probability": out_of_fold[method],
        "threshold": threshold,
        "oof_f1_at_threshold": oof_f1,
        "fit_seconds": round(time.perf_counter() - started, 2),
    }


def style_features(raw_text: pd.Series) -> np.ndarray:
    """Writing-style measurements from the uncleaned ad, for the extra-signals experiment."""

    def measure(text: str) -> list[float]:
        text = MASK_TOKEN_RE.sub(" ", text)
        words = max(len(text.split()), 1)
        letters = max(sum(c.isalpha() for c in text), 1)
        return [
            np.log1p(words),
            sum(c.isupper() for c in text) / letters,
            100 * text.count("!") / words,
            100 * sum(c.isdigit() for c in text) / words,
            100 * len(re.findall(r"[$₹€£]", text)) / words,
        ]

    return np.array([measure(text) for text in raw_text])


def extra_signal_study(train_df, test_df, y_train, y_test, oof_proba, test_proba) -> tuple[dict, dict]:
    """Test whether signals beyond the words improve detection.

    Each variant is a small logistic regression that combines the text model's
    out-of-fold score with the extra signals, so it never sees scores for ads the
    text model was trained on. It is unweighted so that its output stays a probability.
    """

    def employer(frame):
        return frame[["has_company_logo", "has_company_profile"]].to_numpy()

    def text_score(proba):
        return logit(proba).reshape(-1, 1)

    train_style, test_style = style_features(train_df["combined_text"]), style_features(test_df["combined_text"])
    variants = {
        "text": ("Text only", text_score(oof_proba), text_score(test_proba)),
        "text_style": ("Text + writing style", np.c_[text_score(oof_proba), train_style], np.c_[text_score(test_proba), test_style]),
        "text_employer": ("Text + company logo + company profile", np.c_[text_score(oof_proba), employer(train_df)], np.c_[text_score(test_proba), employer(test_df)]),
        "all": ("Text + writing style + employer", np.c_[text_score(oof_proba), train_style, employer(train_df)], np.c_[text_score(test_proba), test_style, employer(test_df)]),
    }
    cv = StratifiedKFold(n_splits=CV_FOLDS, shuffle=True, random_state=SEED)
    report, fitted = {}, {}
    for key, (name, x_tr, x_te) in variants.items():
        combiner = LogisticRegression(max_iter=2000)
        out_of_fold = cross_val_predict(combiner, x_tr, y_train, cv=cv, method="predict_proba")[:, 1]
        threshold, oof_f1 = best_f1_threshold(y_train, out_of_fold)
        combiner.fit(x_tr, y_train)
        probabilities = combiner.predict_proba(x_te)[:, 1]
        predictions = (probabilities >= threshold).astype(int)
        report[key] = {
            "name": name, "oof_f1": oof_f1, "threshold": threshold,
            "test_metrics": ev.compute_metrics(y_test, predictions, probabilities, probabilities),
            "f1_95_interval": ev.bootstrap_f1_interval(y_test, predictions),
        }
        fitted[key] = combiner
        print(f"  {name}: OOF F1 {oof_f1}, test F1 {report[key]['test_metrics']['f1_fraud']}", flush=True)
    return report, fitted


def harder_views(test_df) -> dict[str, pd.Series]:
    """Clean the same test ads again with fewer or more fields, to resemble other inputs."""

    def cleaned(columns: list[str]) -> pd.Series:
        return test_df[columns].agg(" ".join, axis=1).map(clean_text)

    return {
        "title_description": cleaned(["title", "description"]),
        "description_only": cleaned(["description"]),
        "with_company_profile": cleaned(["title", "company_profile", "description", "requirements", "benefits"]),
    }


def save_examples(test_df, proba, threshold) -> None:
    """Save one correctly classified fake and genuine test posting for the demo buttons."""
    frame = test_df.assign(proba=proba, predicted=(proba >= threshold).astype(int))
    frame = frame[(frame.predicted == frame.label) & (frame.description.str.len() > 400)]
    examples = {}
    for label, name in ((1, "fake"), (0, "genuine")):
        row = frame[frame.label == label].sort_values("job_id", key=lambda s: s.astype(int)).iloc[0]
        text = "\n\n".join(part for part in (getattr(row, column) for column in AD_COLUMNS) if part)
        examples[name] = {
            "job_id": str(row.job_id),
            "actual_label": name,
            "source": "EMSCAD held-out test set; correctly classified by the deployed model",
            # Masking tokens are deleted, not replaced by a word the model would then score.
            "description": MASK_TOKEN_RE.sub(" ", text),
        }
    EXAMPLES_JSON.parent.mkdir(parents=True, exist_ok=True)
    EXAMPLES_JSON.write_text(json.dumps(examples, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def environment_info() -> dict:
    packages = ["scikit-learn", "imbalanced-learn", "pandas", "numpy", "nltk", "joblib", "matplotlib"]
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "processor": platform.processor() or platform.machine(),
        "packages": {package: version(package) for package in packages},
        "random_seed": SEED,
        "test_size": TEST_SIZE,
        "cv_folds": CV_FOLDS,
        "tfidf_max_features": MAX_FEATURES,
    }


def public(result: dict) -> dict:
    return {key: value for key, value in result.items() if key not in NOT_JSON}


def main() -> None:
    parser = argparse.ArgumentParser(description="Train and evaluate JobShield models.")
    parser.add_argument("--skip-search", action="store_true", help="reuse ml/reports/best_params.json")
    parser.add_argument("--deploy-model", help="model key to deploy instead of the best by cross-validation")
    args = parser.parse_args()

    for folder in (REPORTS, MODELS, PROCESSED):
        folder.mkdir(parents=True, exist_ok=True)

    print("[1/6] Cleaning data and removing duplicates", flush=True)
    df, prep_stats = prepare_dataset()
    print(f"  {prep_stats}", flush=True)
    df[["job_id", "clean_text", "label"]].to_csv(PROCESSED / "clean_dataset.csv", index=False)

    print("[2/6] Stratified 80/20 split", flush=True)
    train_df, test_df = train_test_split(df, test_size=TEST_SIZE, stratify=df["label"], random_state=SEED)
    x_train, y_train = train_df["clean_text"], train_df["label"].to_numpy()
    x_test, y_test = test_df["clean_text"], test_df["label"].to_numpy()
    split = {
        "train_rows": len(train_df),
        "train_fraud": int(y_train.sum()),
        "test_rows": len(test_df),
        "test_fraud": int(y_test.sum()),
        "shared_texts_between_train_and_test": len(set(x_train) & set(x_test)),
    }
    print(f"  {split}", flush=True)

    print("[3/6] Cross-validating candidate models on the training set", flush=True)
    fit_candidates = refit_with_saved_params if args.skip_search else tune_models
    results = fit_candidates(candidate_models(), x_train, y_train)
    results.update(fit_candidates(ensemble_candidates(results), x_train, y_train))
    if not args.skip_search:
        BEST_PARAMS_JSON.write_text(json.dumps({key: public(r) for key, r in results.items()}, indent=2) + "\n", encoding="utf-8")

    print("[4/6] Scoring every model on equal terms and calibrating the winner", flush=True)
    for result in results.values():
        score_on_equal_terms(result, x_train, y_train)
        print(f"  {result['name']}: out-of-fold F1 {result['oof_f1']} at threshold {result['threshold']}", flush=True)
    deploy_key = choose_deploy_key(results, args.deploy_model)
    deployed = results[deploy_key]
    calibration = fit_calibrated(deployed["estimator"], x_train, y_train)
    calibrated = calibration["model"]
    threshold = calibration["threshold"]
    fitted_pipeline = calibrated.calibrated_classifiers_[0].estimator
    vectorizer = fitted_pipeline.named_steps["tfidf"]
    classifier = fitted_pipeline.named_steps["clf"]
    print(f"  Deployed {deployed['name']}: {calibration['method']} calibration, threshold {threshold}", flush=True)

    print("[5/6] Final evaluation on the test set", flush=True)
    test_df = test_df.reset_index(drop=True)
    views = harder_views(test_df)
    similarity = ev.near_duplicate_similarity(vectorizer, x_train, test_df["clean_text"])
    unseen = similarity < 0.9
    rows, curves = [], {}
    for key, result in results.items():
        cut = result["threshold"]
        probabilities = equal_terms_probability(result, x_test)
        predictions = (probabilities >= cut).astype(int)
        curves[key] = probabilities
        metrics = ev.compute_metrics(y_test, predictions, probabilities, probabilities)
        result["test_metrics"] = metrics
        result["f1_95_interval"] = ev.bootstrap_f1_interval(y_test, predictions)
        result["harder_conditions"] = {
            "excluding_near_duplicates": ev.subset_metrics(y_test, probabilities, cut, unseen)["f1_fraud"],
            **{
                name: ev.compute_metrics(y_test, (scores >= cut).astype(int), scores)["f1_fraud"]
                for name, scores in ((name, equal_terms_probability(result, texts)) for name, texts in views.items())
            },
        }
        ev.plot_confusion(metrics["confusion_matrix"], result["name"], REPORTS / f"confusion_{key}.png")
        rows.append(
            {
                "key": key, "model": result["name"], "cv_f1": result["cv_f1"], "oof_f1": result["oof_f1"], "threshold": cut,
                **{name: value for name, value in metrics.items() if name != "confusion_matrix"},
                **metrics["confusion_matrix"],
                "training_seconds": result["refit_seconds"],
            }
        )
    comparison = pd.DataFrame(rows)
    comparison.to_csv(REPORTS / "comparison.csv", index=False)
    ev.plot_f1_comparison(comparison, REPORTS / "comparison_f1.png")

    # Curves show the four best models by out-of-fold F1, to keep the charts readable.
    top_four = sorted(results, key=lambda key: results[key]["oof_f1"], reverse=True)[:4]
    ev.plot_roc_pr({results[key]["name"]: curves[key] for key in top_four}, y_test, REPORTS)

    # Deployed model: calibrated probabilities.
    proba = calibrated.predict_proba(x_test)[:, 1]
    raw_scores = ev.fraud_scores(deployed["estimator"], x_test)
    raw_is_probability = hasattr(deployed["estimator"], "predict_proba")
    at_tuned = ev.compute_metrics(y_test, (proba >= threshold).astype(int), proba, proba)
    at_half = ev.compute_metrics(y_test, (proba >= 0.5).astype(int), proba, proba)
    ev.plot_confusion(at_tuned["confusion_matrix"], f"Deployed model at threshold {threshold}", REPORTS / "confusion_deployed.png")
    if raw_is_probability:
        ev.plot_calibration(y_test, raw_scores, proba, deployed["name"], REPORTS / "calibration.png")

    everything = np.ones(len(y_test), dtype=bool)
    robustness = {
        "near_duplicates": {
            "threshold_cosine": 0.9,
            "test_rows_with_near_duplicate_in_train": int((~unseen).sum()),
            "metrics_excluding_near_duplicates": ev.subset_metrics(y_test, proba, threshold, unseen),
        },
        **{name: ev.subset_metrics(y_test, calibrated.predict_proba(texts)[:, 1], threshold, everything) for name, texts in views.items()},
    }

    print("[6/6] Testing signals beyond the words of the ad", flush=True)
    extra_signals, combiners = extra_signal_study(train_df, test_df, y_train, y_test, calibration["oof_probability"], proba)

    errors = ev.error_examples(test_df, proba, threshold, vectorizer, classifier)
    (REPORTS / "error_analysis.json").write_text(json.dumps(errors, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    pd.DataFrame(
        {"job_id": test_df["job_id"], "label": y_test, "probability_fake": proba.round(5), "predicted": (proba >= threshold).astype(int)}
    ).to_csv(REPORTS / "test_predictions.csv", index=False)
    save_examples(test_df, proba, threshold)

    dataset_sha = dataset_report.sha256_of_file(dataset_report.RAW_CSV)
    best_key = max(results, key=lambda key: results[key]["oof_f1"])
    employer_row = extra_signals["text_employer"]
    metrics_json = {
        "dataset": {"file": dataset_report.RAW_CSV.name, "sha256": dataset_sha},
        "preprocessing": prep_stats,
        "split": split,
        "majority_baseline": ev.majority_baseline(y_test),
        "models": {key: public(result) for key, result in results.items()},
        "selection": {
            "criterion": "Highest out-of-fold fraud-class F1 on the training set, with each model at its own threshold",
            "best_by_cv": best_key,
            "best_by_cv_score": results[best_key]["oof_f1"],
            "deployed": deploy_key,
            "deployed_cv_score": deployed["oof_f1"],
        },
        "deployed": {
            "key": deploy_key,
            "name": deployed["name"],
            "calibration_method": calibration["method"],
            "calibration_oof_brier": calibration["oof_brier"],
            "threshold": threshold,
            "threshold_source": "Maximum fraud-class F1 on out-of-fold training predictions",
            "oof_f1_at_threshold": calibration["oof_f1_at_threshold"],
            "calibration_fit_seconds": calibration["fit_seconds"],
            "test_metrics_at_threshold": at_tuned,
            "test_metrics_at_0_5": at_half,
            "f1_95_interval": ev.bootstrap_f1_interval(y_test, (proba >= threshold).astype(int)),
            "brier_calibrated": at_tuned["brier"],
            "brier_uncalibrated": round(float(brier_score_loss(y_test, raw_scores)), 5) if raw_is_probability else None,
        },
        "extra_signals": extra_signals,
        "robustness": robustness,
        "environment": environment_info(),
    }
    (REPORTS / "metrics.json").write_text(json.dumps(metrics_json, indent=2) + "\n", encoding="utf-8")

    joblib.dump(calibrated, MODELS / "final_model.joblib")
    joblib.dump(vectorizer, MODELS / "tfidf_vectorizer.joblib")
    joblib.dump(combiners["text_employer"], MODELS / "employer_combiner.joblib")
    metadata = {
        "model_key": deploy_key,
        "model_name": deployed["name"],
        "calibration_method": calibration["method"],
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset_sha256": dataset_sha,
        "threshold": threshold,
        "train_rows": split["train_rows"],
        "test_rows": split["test_rows"],
        "test_metrics": at_tuned,
        "brier_calibrated": at_tuned["brier"],
        "best_by_cv": best_key,
        "employer_combiner": {"threshold": employer_row["threshold"], "test_metrics": employer_row["test_metrics"], "features": ["text score", "company logo", "company profile"]},
    }
    (MODELS / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    print(comparison[["model", "oof_f1", "accuracy", "precision_fraud", "recall_fraud", "f1_fraud", "pr_auc", "r2_probability", "training_seconds"]].to_string(index=False), flush=True)
    print(f"Deployed: {json.dumps(metrics_json['deployed'], indent=2)}", flush=True)
    print(f"Extra signals: {json.dumps({k: v['test_metrics']['f1_fraud'] for k, v in extra_signals.items()})}", flush=True)
    print(f"Robustness: {json.dumps({k: v.get('f1_fraud') for k, v in robustness.items() if k != 'near_duplicates'})}", flush=True)


if __name__ == "__main__":
    main()
