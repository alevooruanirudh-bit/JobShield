"""Profile the raw EMSCAD dataset and publish the results.

What this script does:
  1. Loads ml/data/raw/fake_job_postings.csv and checks its structure.
  2. Measures it: class balance, missing values, duplicates, masked tokens.
  3. Saves the measurements to ml/reports/dataset_profile.json.
  4. Rewrites the generated part of docs/IEEE_PAPER_SUPPORT.md from that JSON,
     so no dataset number in the paper notes is ever typed by hand.

Run from the project root:  python ml/src/dataset_report.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_CSV = PROJECT_ROOT / "ml" / "data" / "raw" / "fake_job_postings.csv"
PROFILE_JSON = PROJECT_ROOT / "ml" / "reports" / "dataset_profile.json"
PAPER_DOC = PROJECT_ROOT / "docs" / "IEEE_PAPER_SUPPORT.md"

# The generated part of the paper notes sits between these two markers.
BEGIN_MARKER = "<!-- BEGIN GENERATED: dataset_report.py -->"
END_MARKER = "<!-- END GENERATED: dataset_report.py -->"

LABEL = "fraudulent"
# The five free-text fields that Phase 2 joins into one input for the model.
TEXT_COLUMNS = ["title", "company_profile", "description", "requirements", "benefits"]

# Column name -> description. Wording is quoted from the EMSCAD project page
# (archived copy, see docs/IEEE_PAPER_SUPPORT.md), including its original typos.
COLUMN_DESCRIPTIONS = {
    "job_id": "Not described on the source page. Row identifier in the Kaggle copy.",
    "title": "The title of the job ad entry.",
    "location": "Geographical location of the job ad.",
    "department": "Corporate department (e.g. sales).",
    "salary_range": "Indicative salary range (e.g. $50,000-$60,000)",
    "company_profile": "A brief company description.",
    "description": "The details description of the job ad.",
    "requirements": "Enlisted requirements for the job opening.",
    "benefits": "Enlisted offered benefits by the employer.",
    "telecommuting": "True for telecommuting positions.",
    "has_company_logo": "True if company logo is present.",
    "has_questions": "True if screening questions are present.",
    "employment_type": "Full-type, Part-time, Contract, etc.",
    "required_experience": "Executive, Entry level, Intern, etc.",
    "required_education": "Doctorate, Master's Degree, Bachelor, etc.",
    "industry": "Automotive, IT, Health care, Real estate, etc.",
    "function": "Consulting, Engineering, Research, Sales etc.",
    "fraudulent": "Classification attribute.",
}
EXPECTED_COLUMNS = list(COLUMN_DESCRIPTIONS)

# Counts published on the EMSCAD page. We compare against them; we never use
# them as results.
SOURCE_PAGE_COUNTS = {"total": 17880, "legitimate": 17014, "fraudulent": 866}


def percent(part: int, whole: int) -> float:
    """Return part/whole as a percentage rounded to 2 places (0 if whole is 0)."""
    return round(100 * part / whole, 2) if whole else 0.0


def sha256_of_file(path: Path) -> str:
    """Hash a file in chunks so the whole file need not be in memory."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_dataset(path: Path) -> pd.DataFrame:
    """Read the CSV, validate its structure, and mark blank cells as missing.

    Every column is read as text with pandas' default NA guessing turned off,
    because job text can legitimately contain words such as "None" or "NA".
    """
    if not path.exists():
        raise FileNotFoundError(
            f"Dataset not found. Place fake_job_postings.csv at: {path}\n"
            "Run scripts/download_dataset.py, or download it manually from "
            "https://www.kaggle.com/datasets/shivamb/real-or-fake-fake-jobposting-prediction"
        )

    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    if list(df.columns) != EXPECTED_COLUMNS:
        raise ValueError(f"Unexpected columns in {path.name}: {list(df.columns)}")

    # Empty or whitespace-only cells become NaN.
    df = df.apply(lambda column: column.where(column.str.strip().ne("")))

    invalid_labels = ~df[LABEL].isin(["0", "1"])
    if invalid_labels.any():
        raise ValueError(f"{int(invalid_labels.sum())} rows have a label other than 0 or 1")
    df[LABEL] = df[LABEL].astype(int)
    return df


def combine_text(df: pd.DataFrame) -> pd.Series:
    """Join the five text fields for each row, treating missing fields as empty."""
    return df[TEXT_COLUMNS].fillna("").agg(" ".join, axis=1).str.strip()


def profile_classes(df: pd.DataFrame) -> dict:
    """Count legitimate and fraudulent rows and compare with the source page."""
    total = len(df)
    fraud = int(df[LABEL].sum())
    legit = total - fraud
    return {
        "total": total,
        "legitimate": legit,
        "fraudulent": fraud,
        "legitimate_pct": percent(legit, total),
        "fraudulent_pct": percent(fraud, total),
        "matches_source_page": {"total": total, "legitimate": legit, "fraudulent": fraud}
        == SOURCE_PAGE_COUNTS,
    }


def profile_columns(df: pd.DataFrame) -> list[dict]:
    """Report missing values per column, overall and within each class."""
    is_fraud = df[LABEL] == 1
    rows = []
    for name in df.columns:
        missing = df[name].isna()
        rows.append(
            {
                "column": name,
                "description": COLUMN_DESCRIPTIONS[name],
                "missing": int(missing.sum()),
                "missing_pct": percent(int(missing.sum()), len(df)),
                "missing_pct_legitimate": percent(int(missing[~is_fraud].sum()), int((~is_fraud).sum())),
                "missing_pct_fraudulent": percent(int(missing[is_fraud].sum()), int(is_fraud.sum())),
                "unique_values": int(df[name].nunique(dropna=True)),
            }
        )
    return rows


def profile_duplicates(df: pd.DataFrame, text: pd.Series) -> dict:
    """Measure duplicates on the raw combined text.

    Phase 2 repeats this on the cleaned text, which can only merge more rows,
    so these counts are a lower bound on what will be removed there.
    """
    grouped_labels = df[LABEL].groupby(text).nunique()
    duplicate_rows = text.duplicated(keep="first")
    return {
        "duplicate_rows_excluding_job_id": int(df.drop(columns="job_id").duplicated().sum()),
        "duplicate_combined_text_rows": int(duplicate_rows.sum()),
        "duplicate_combined_text_rows_fraudulent": int(df.loc[duplicate_rows, LABEL].sum()),
        "unique_combined_texts": int(text.nunique()),
        "texts_with_conflicting_labels": int((grouped_labels > 1).sum()),
        "empty_combined_text_rows": int(text.eq("").sum()),
    }


def profile_masking(df: pd.DataFrame, text: pd.Series) -> dict:
    """Count the anonymisation tokens, per kind and per class."""
    is_fraud = df[LABEL] == 1
    result = {}
    for kind in ("EMAIL", "PHONE", "URL"):
        pattern = rf"#{kind}_[0-9a-fA-F]+#"
        has_token = text.str.contains(pattern, regex=True)
        result[kind] = {
            "occurrences": int(text.str.count(pattern).sum()),
            "rows_pct_legitimate": percent(int(has_token[~is_fraud].sum()), int((~is_fraud).sum())),
            "rows_pct_fraudulent": percent(int(has_token[is_fraud].sum()), int(is_fraud.sum())),
        }
    return result


def profile_text_length(df: pd.DataFrame, text: pd.Series) -> dict:
    """Report median combined text length per class, in characters."""
    lengths = text.str.len()
    return {
        "median_chars_legitimate": int(lengths[df[LABEL] == 0].median()),
        "median_chars_fraudulent": int(lengths[df[LABEL] == 1].median()),
    }


def build_profile(df: pd.DataFrame, csv_path: Path) -> dict:
    """Collect every measurement into one JSON-ready dictionary."""
    text = combine_text(df)
    return {
        "file": {
            "name": csv_path.name,
            "size_bytes": csv_path.stat().st_size,
            "sha256": sha256_of_file(csv_path),
        },
        "shape": {"rows": len(df), "columns": df.shape[1]},
        "classes": profile_classes(df),
        "columns": profile_columns(df),
        "duplicates": profile_duplicates(df, text),
        "masked_tokens": profile_masking(df, text),
        "text_length": profile_text_length(df, text),
    }


def render_markdown(profile: dict) -> str:
    """Turn the profile into the Markdown block placed in the paper notes."""
    classes = profile["classes"]
    duplicates = profile["duplicates"]
    lines = [
        "_This block is generated by `ml/src/dataset_report.py`. Do not edit it by hand._",
        "",
        "#### File identity",
        "",
        "| Property | Value |",
        "|---|---|",
        f"| File | `{profile['file']['name']}` |",
        f"| Size (bytes) | {profile['file']['size_bytes']} |",
        f"| SHA-256 | `{profile['file']['sha256']}` |",
        f"| Rows | {profile['shape']['rows']} |",
        f"| Columns | {profile['shape']['columns']} |",
        "",
        "#### Class distribution",
        "",
        "| Class | Count | Share (%) |",
        "|---|---|---|",
        f"| Legitimate (0) | {classes['legitimate']} | {classes['legitimate_pct']} |",
        f"| Fraudulent (1) | {classes['fraudulent']} | {classes['fraudulent_pct']} |",
        f"| **Total** | **{classes['total']}** | 100 |",
        "",
        f"Counts match those published on the EMSCAD page: **{'yes' if classes['matches_source_page'] else 'NO'}**.",
        "",
        "#### Columns and missing values",
        "",
        "Descriptions are quoted from the EMSCAD page, including its original wording.",
        "",
        "| Column | Description | Missing | Missing (%) | Missing in legitimate (%) | Missing in fraudulent (%) | Unique values |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in profile["columns"]:
        lines.append(
            f"| `{row['column']}` | {row['description']} | {row['missing']} | {row['missing_pct']} "
            f"| {row['missing_pct_legitimate']} | {row['missing_pct_fraudulent']} | {row['unique_values']} |"
        )
    lines += [
        "",
        "#### Duplicates (raw combined text of the five text fields)",
        "",
        "| Measure | Count |",
        "|---|---|",
        f"| Duplicate rows, ignoring `job_id` | {duplicates['duplicate_rows_excluding_job_id']} |",
        f"| Rows repeating an earlier combined text | {duplicates['duplicate_combined_text_rows']} |",
        f"| ...of which labelled fraudulent | {duplicates['duplicate_combined_text_rows_fraudulent']} |",
        f"| Unique combined texts | {duplicates['unique_combined_texts']} |",
        f"| Texts appearing with both labels | {duplicates['texts_with_conflicting_labels']} |",
        f"| Rows with no text at all | {duplicates['empty_combined_text_rows']} |",
        "",
        "#### Masked tokens inserted by the dataset authors",
        "",
        "| Token | Occurrences | Legitimate rows containing it (%) | Fraudulent rows containing it (%) |",
        "|---|---|---|---|",
    ]
    for kind, stats in profile["masked_tokens"].items():
        lines.append(
            f"| `#{kind}_...#` | {stats['occurrences']} | {stats['rows_pct_legitimate']} | {stats['rows_pct_fraudulent']} |"
        )
    lines += [
        "",
        "#### Combined text length",
        "",
        "| Class | Median characters |",
        "|---|---|",
        f"| Legitimate | {profile['text_length']['median_chars_legitimate']} |",
        f"| Fraudulent | {profile['text_length']['median_chars_fraudulent']} |",
    ]
    return "\n".join(lines)


def update_paper_doc(markdown: str, doc_path: Path) -> None:
    """Replace only the text between the markers; hand-written notes stay intact."""
    document = doc_path.read_text(encoding="utf-8")
    if BEGIN_MARKER not in document or END_MARKER not in document:
        raise ValueError(f"Generated-section markers are missing from {doc_path}")
    before = document.split(BEGIN_MARKER)[0]
    after = document.split(END_MARKER)[1]
    doc_path.write_text(f"{before}{BEGIN_MARKER}\n{markdown}\n{END_MARKER}{after}", encoding="utf-8")


def main() -> int:
    try:
        df = load_dataset(RAW_CSV)
    except FileNotFoundError as error:
        print(error, file=sys.stderr)
        return 2

    profile = build_profile(df, RAW_CSV)
    PROFILE_JSON.parent.mkdir(parents=True, exist_ok=True)
    PROFILE_JSON.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
    update_paper_doc(render_markdown(profile), PAPER_DOC)

    classes = profile["classes"]
    print(f"Rows: {classes['total']}  Columns: {profile['shape']['columns']}")
    print(f"Legitimate: {classes['legitimate']} ({classes['legitimate_pct']}%)")
    print(f"Fraudulent: {classes['fraudulent']} ({classes['fraudulent_pct']}%)")
    print(f"Matches EMSCAD page counts: {classes['matches_source_page']}")
    print(f"Duplicates: {json.dumps(profile['duplicates'])}")
    print(f"Masked tokens: {json.dumps(profile['masked_tokens'])}")
    print(f"Text length: {json.dumps(profile['text_length'])}")
    print(f"Wrote {PROFILE_JSON.relative_to(PROJECT_ROOT)} and updated {PAPER_DOC.relative_to(PROJECT_ROOT)}")
    return 0 if classes["matches_source_page"] else 1


if __name__ == "__main__":
    sys.exit(main())
