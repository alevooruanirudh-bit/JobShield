"""Generate the numeric documents from the saved reports.

Numbers in the docs are never typed by hand. Templates in docs/templates/ use
placeholders that this script fills from ml/reports/ and backend/config.py:

  {{m.deployed.threshold}}     a value from metrics.json
  {{p.classes.total}}          a value from dataset_profile.json
  {{cfg.NEW_DOMAIN_DAYS}}      a value from backend/config.py
  {{pct:m.split...}}           a 0-1 value shown as a percentage
  {{table:comparison}}         a generated table or sentence

Run from the project root:  python scripts/build_docs.py
"""

import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import config  # noqa: E402

DOCS = ROOT / "docs"
TEMPLATES = DOCS / "templates"
REPORTS = ROOT / "ml" / "reports"
PLACEHOLDER_RE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
PAPER_BEGIN = "<!-- BEGIN GENERATED: build_docs.py -->"
PAPER_END = "<!-- END GENERATED: build_docs.py -->"


def load_context() -> dict:
    return {
        "m": json.loads((REPORTS / "metrics.json").read_text(encoding="utf-8")),
        "p": json.loads((REPORTS / "dataset_profile.json").read_text(encoding="utf-8")),
        "cfg": {name: getattr(config, name) for name in dir(config) if name.isupper() and isinstance(getattr(config, name), (int, float, dict, str))},
    }


def lookup(context: dict, path: str):
    value = context
    for part in path.split("."):
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def markdown_table(headers: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(cell).replace("|", "/").replace("\n", " ") for cell in row) + " |" for row in rows]
    return "\n".join(lines)


METRIC_HEADERS = ["Accuracy", "Precision (fraud)", "Recall (fraud)", "F1 (fraud)", "Macro F1", "MCC", "ROC-AUC", "PR-AUC", "R-squared", "Brier"]
METRIC_KEYS = ["accuracy", "precision_fraud", "recall_fraud", "f1_fraud", "f1_macro", "mcc", "roc_auc", "pr_auc", "r2_probability", "brier"]


def table_comparison(c):
    rows = [[r["name"], r["cv_f1"], r["oof_f1"], *[r["test_metrics"][k] for k in METRIC_KEYS], " to ".join(map(str, r["f1_95_interval"])), r["refit_seconds"]] for r in c["m"]["models"].values()]
    return markdown_table(["Model", "CV F1 (default cut-off)", "Out-of-fold F1 (own threshold, used for selection)", *METRIC_HEADERS, "Test F1 95% range", "Training time (s)"], rows)


def table_harder_by_model(c):
    labels = (("excluding_near_duplicates", "No near-copies"), ("title_description", "Title + description"), ("description_only", "Description only"), ("with_company_profile", "With company profile"))
    rows = [[r["name"], r["test_metrics"]["f1_fraud"], *[r["harder_conditions"][k] for k, _ in labels]] for r in c["m"]["models"].values()]
    return markdown_table(["Model", "Full ad", *[name for _, name in labels]], rows)


def table_extra_signals(c):
    rows = [[r["name"], r["oof_f1"], r["test_metrics"]["f1_fraud"], r["test_metrics"]["precision_fraud"], r["test_metrics"]["recall_fraud"], " to ".join(map(str, r["f1_95_interval"]))] for r in c["m"]["extra_signals"].values()]
    return markdown_table(["Inputs", "Out-of-fold F1", "Test F1", "Precision (fraud)", "Recall (fraud)", "Test F1 95% range"], rows)


def table_model_count(c):
    return str(len(c["m"]["models"]))


def table_confusions(c):
    rows = []
    for r in c["m"]["models"].values():
        cm = r["test_metrics"]["confusion_matrix"]
        rows.append([r["name"], cm["tn"], cm["fp"], cm["fn"], cm["tp"]])
    return markdown_table(["Model", "True negatives", "False positives", "False negatives", "True positives"], rows)


def table_smote(c):
    models = c["m"]["models"]
    rows = []
    for family, name, other in (("mnb", "Naive Bayes", "no_smote"), ("lr", "Logistic Regression", "class_weight"), ("rf", "Random Forest", "class_weight"), ("svm", "Linear SVM", "class_weight")):
        plain, smote = models[f"{family}_{other}"], models[f"{family}_smote"]
        rows.append([name, plain["cv_f1"], smote["cv_f1"], plain["test_metrics"]["f1_fraud"], smote["test_metrics"]["f1_fraud"]])
    return markdown_table(["Model", "CV F1, no SMOTE / class weight", "CV F1, SMOTE", "Test F1, no SMOTE / class weight", "Test F1, SMOTE"], rows)


def table_deployed(c):
    d = c["m"]["deployed"]
    rows = [[label, *[source[k] for k in METRIC_KEYS]] for label, source in ((f"Threshold {d['threshold']}", d["test_metrics_at_threshold"]), ("Threshold 0.5", d["test_metrics_at_0_5"]))]
    return markdown_table(["Operating point", *METRIC_HEADERS], rows)


def table_robustness(c):
    m = c["m"]
    r = m["robustness"]
    conditions = [
        ("Full ad: title, description, requirements, benefits (headline)", {**m["deployed"]["test_metrics_at_threshold"], "rows": m["split"]["test_rows"]}),
        ("Excluding test ads with a near-duplicate in training", r["near_duplicates"]["metrics_excluding_near_duplicates"]),
        ("Title and description only", r["title_description"]),
        ("Description field only", r["description_only"]),
        ("Company profile added to the text", r["with_company_profile"]),
    ]
    return markdown_table(["Condition", "Rows", "Precision (fraud)", "Recall (fraud)", "F1 (fraud)", "PR-AUC"], [[n, v["rows"], v["precision_fraud"], v["recall_fraud"], v["f1_fraud"], v["pr_auc"]] for n, v in conditions])


def table_hyperparameters(c):
    return markdown_table(["Model", "Best hyperparameters (5-fold CV on training data)"], [[r["name"], ", ".join(f"{k.split('__')[-1]}={v}" for k, v in r["best_params"].items())] for r in c["m"]["models"].values()])


def table_packages(c):
    env = c["m"]["environment"]
    rows = [["Python", env["python"]], *[[name, ver] for name, ver in env["packages"].items()], ["Platform", env["platform"]], ["Processor", env["processor"]]]
    return markdown_table(["Component", "Version"], rows)


def _error_rows(kind):
    errors = json.loads((REPORTS / "error_analysis.json").read_text(encoding="utf-8"))[kind]
    return markdown_table(
        ["Job ID", "Title", "P(fake)", "Top words toward fake", "Top words toward genuine"],
        [[e["job_id"], e["title"], e["probability_fake"], ", ".join(e["top_toward_fake"]), ", ".join(e["top_toward_genuine"])] for e in errors],
    )


def table_false_positives(c):
    return _error_rows("false_positives")


def table_false_negatives(c):
    return _error_rows("false_negatives")


def table_better_model(c):
    """State plainly which model won on training data, and how the others compare on the test set."""
    m = c["m"]
    deployed = m["models"][m["deployed"]["key"]]
    top_test_key = max(m["models"], key=lambda key: m["models"][key]["test_metrics"]["f1_fraud"])
    top_test = m["models"][top_test_key]
    naive_bayes = m["models"]["mnb_no_smote"]
    sentence = (
        f"{deployed['name']} had the highest out-of-fold F1 on the training data ({deployed['oof_f1']}), which is the rule used to choose the deployed model. "
        f"Naive Bayes, the original baseline, scored {naive_bayes['oof_f1']}. "
    )
    if top_test_key == m["deployed"]["key"]:
        return sentence + "It also had the highest F1 on the test set."
    return sentence + (
        f"On the test set, {top_test['name']} scored higher (F1 {top_test['test_metrics']['f1_fraud']} against {deployed['test_metrics']['f1_fraud']}), "
        f"but it was not selected, because choosing by test score would make that score unreliable. The two 95% ranges "
        f"({' to '.join(map(str, top_test['f1_95_interval']))} and {' to '.join(map(str, deployed['f1_95_interval']))}) overlap, so the gap may be chance."
    )


def table_brier_note(c):
    d = c["m"]["deployed"]
    before, after = d["brier_uncalibrated"], d["brier_calibrated"]
    if before is None:
        return f"Calibrated Brier score: {after}."
    change = "lowered" if after < before else "did not lower"
    return f"Calibration {change} the test-set Brier score, from {before} to {after} (lower is better; the difference is {round(abs(before - after), 5)})."


TABLES = {name[len("table_"):]: value for name, value in globals().items() if name.startswith("table_")}


def render(template: str, context: dict) -> str:
    def replace(match):
        key = match.group(1)
        if key.startswith("table:"):
            return TABLES[key[len("table:"):]](context)
        if key.startswith("pct:"):
            return f"{lookup(context, key[len('pct:'):]) * 100:.1f}%"
        return str(lookup(context, key))

    return PLACEHOLDER_RE.sub(replace, template)


def build_all() -> dict[Path, str]:
    """Return {output path: full new content}, without writing anything."""
    context = load_context()
    outputs = {}
    for name in ("EVALUATION_REPORT.md", "VIVA_QA.md", "MODULES.md"):
        outputs[DOCS / name] = render((TEMPLATES / name).read_text(encoding="utf-8"), context)

    paper_path = DOCS / "IEEE_PAPER_SUPPORT.md"
    paper = paper_path.read_text(encoding="utf-8")
    generated = render((TEMPLATES / "ieee_sections.md").read_text(encoding="utf-8"), context)
    block = f"{PAPER_BEGIN}\n{generated}\n{PAPER_END}"
    if PAPER_BEGIN in paper:
        pattern = re.compile(re.escape(PAPER_BEGIN) + ".*?" + re.escape(PAPER_END), re.S)
        paper = pattern.sub(lambda _: block, paper)
    else:
        paper = paper.rstrip() + "\n\n" + block + "\n"
    outputs[paper_path] = paper
    return outputs


def main() -> None:
    for path, content in build_all().items():
        path.write_text(content, encoding="utf-8")
        print(f"Wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
