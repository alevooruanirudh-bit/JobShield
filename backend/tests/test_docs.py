"""Check that generated documents are complete and match the reports."""

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import build_docs  # noqa: E402
import export_schema  # noqa: E402


@pytest.fixture(scope="module")
def built():
    return build_docs.build_all()


def test_no_placeholder_is_left_unfilled(built):
    for path, content in built.items():
        assert "{{" not in content, path.name


def test_documents_on_disk_are_up_to_date(built):
    for path, content in built.items():
        assert path.read_text(encoding="utf-8") == content, f"Run scripts/build_docs.py to refresh {path.name}"


def test_evaluation_report_quotes_the_saved_metrics(built):
    metrics = json.loads((ROOT / "ml" / "reports" / "metrics.json").read_text(encoding="utf-8"))
    report = built[ROOT / "docs" / "EVALUATION_REPORT.md"]
    for model in metrics["models"].values():
        assert f"| {model['name']} | {model['cv_f1']} |" in report
        assert str(model["test_metrics"]["f1_fraud"]) in report
    assert str(metrics["deployed"]["threshold"]) in report


def test_viva_has_at_least_thirty_questions(built):
    assert len(re.findall(r"^\*\*\d+\.", built[ROOT / "docs" / "VIVA_QA.md"], re.M)) >= 30


def test_schema_file_matches_models():
    assert (ROOT / "docs" / "schema.sql").read_text(encoding="utf-8") == export_schema.build_schema()


def test_no_fastapi_dependency_or_import():
    assert "fastapi" not in (ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8").lower()
    for path in (ROOT / "backend").rglob("*.py"):
        if ".venv" not in path.parts and path.parent.name != "tests":
            assert not re.search(r"^\s*(from|import)\s+fastapi", path.read_text(encoding="utf-8"), re.M), path
