"""Tests for ml/src/dataset_report.py.

The first group checks the published profile against the real CSV, using the
standard csv module so the check does not depend on the pandas code under
test. The second group uses tiny hand-made CSVs to check edge cases; those
fixtures are test inputs only and never feed any report.
"""

import csv
import hashlib
import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "ml" / "src"))

import dataset_report as report  # noqa: E402

needs_real_data = pytest.mark.skipif(
    not report.RAW_CSV.exists(), reason="fake_job_postings.csv has not been downloaded"
)


@pytest.fixture(scope="module")
def profile():
    return json.loads(report.PROFILE_JSON.read_text(encoding="utf-8"))


def write_csv(path: Path, rows: list[dict]) -> Path:
    """Write a small CSV with the real schema; unspecified cells are blank."""
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=report.EXPECTED_COLUMNS, restval="")
        writer.writeheader()
        writer.writerows(rows)
    return path


# ----- The published profile matches the real file -----


@needs_real_data
def test_row_and_label_counts_match_independent_count(profile):
    csv.field_size_limit(10**8)
    with report.RAW_CSV.open(newline="", encoding="utf-8") as handle:
        labels = [row["fraudulent"] for row in csv.DictReader(handle)]
    assert profile["classes"]["total"] == len(labels)
    assert profile["classes"]["fraudulent"] == labels.count("1")
    assert profile["classes"]["legitimate"] == labels.count("0")


@needs_real_data
def test_recorded_hash_matches_file(profile):
    digest = hashlib.sha256(report.RAW_CSV.read_bytes()).hexdigest()
    assert profile["file"]["sha256"] == digest


@needs_real_data
def test_dataset_matches_published_emscad_counts(profile):
    assert profile["classes"]["matches_source_page"] is True


def test_paper_doc_contains_exactly_the_generated_block(profile):
    document = report.PAPER_DOC.read_text(encoding="utf-8")
    assert report.render_markdown(profile) in document


# ----- Edge cases on small fixtures -----


def test_missing_file_message_gives_exact_location(tmp_path):
    target = tmp_path / "absent.csv"
    with pytest.raises(FileNotFoundError, match=str(target)):
        report.load_dataset(target)


def test_wrong_columns_are_rejected(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unexpected columns"):
        report.load_dataset(path)


def test_invalid_label_is_rejected(tmp_path):
    path = write_csv(tmp_path / "x.csv", [{"job_id": "1", "fraudulent": "maybe"}])
    with pytest.raises(ValueError, match="other than 0 or 1"):
        report.load_dataset(path)


def test_blank_cells_are_missing_but_the_word_none_is_kept(tmp_path):
    path = write_csv(
        tmp_path / "x.csv",
        [{"job_id": "1", "title": "   ", "benefits": "None", "fraudulent": "0"}],
    )
    df = report.load_dataset(path)
    assert df["title"].isna().all()
    assert df.loc[0, "benefits"] == "None"


def test_duplicates_and_conflicting_labels_are_counted(tmp_path):
    path = write_csv(
        tmp_path / "x.csv",
        [
            {"job_id": "1", "title": "Same text", "fraudulent": "0"},
            {"job_id": "2", "title": "Same text", "fraudulent": "1"},
            {"job_id": "3", "title": "Different", "fraudulent": "0"},
        ],
    )
    df = report.load_dataset(path)
    result = report.profile_duplicates(df, report.combine_text(df))
    assert result["duplicate_combined_text_rows"] == 1
    assert result["duplicate_combined_text_rows_fraudulent"] == 1
    assert result["texts_with_conflicting_labels"] == 1
    assert result["unique_combined_texts"] == 2


def test_masked_tokens_are_counted_per_class(tmp_path):
    path = write_csv(
        tmp_path / "x.csv",
        [
            {"job_id": "1", "description": "mail #EMAIL_ab12# or #EMAIL_cd34#", "fraudulent": "1"},
            {"job_id": "2", "description": "no tokens here", "fraudulent": "0"},
        ],
    )
    df = report.load_dataset(path)
    result = report.profile_masking(df, report.combine_text(df))
    assert result["EMAIL"] == {
        "occurrences": 2,
        "rows_pct_legitimate": 0.0,
        "rows_pct_fraudulent": 100.0,
    }
    assert result["URL"]["occurrences"] == 0


def test_update_paper_doc_preserves_hand_written_text(tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text(
        f"intro\n{report.BEGIN_MARKER}\nold\n{report.END_MARKER}\noutro\n", encoding="utf-8"
    )
    report.update_paper_doc("new", doc)
    text = doc.read_text(encoding="utf-8")
    assert text == f"intro\n{report.BEGIN_MARKER}\nnew\n{report.END_MARKER}\noutro\n"
