"""Skill matching, listing verification, and honest labelling of data sources."""

import json

import requests

from services import recommender as rec
from services.result import WARNING


def listing(title="Python Developer", description="We use Python, Django and SQL every day. " * 10, url="https://remotive.com/jobs/1", company="Acme", source="Remotive"):
    return {"title": title, "company": company, "description": description, "apply_url": url, "source": source, "location": "", "published": ""}


GENUINE = {"available": True, "label": "Genuine", "confidence": 0.9}


def test_aliases_normalize():
    assert rec.normalize_skill("  ReactJS ") == "react"
    assert rec.normalize_skill("JS") == "javascript"


def test_extract_handles_symbols_and_whole_words():
    found = rec.extract_skills("We need C++, C# and Node.js experience")
    assert {"c++", "c#", "node.js"} <= found
    assert "java" not in rec.extract_skills("JavaScript only")
    assert "r" not in rec.extract_skills("our rare product")


def test_common_english_words_are_not_skills():
    assert "go" not in rec.extract_skills("Ready to go to market, you will excel in sales")
    assert "excel" not in rec.extract_skills("you will excel in sales")
    assert "go" in rec.extract_skills("Backend services in Go and Kafka", ("go",))


def test_escaped_html_is_removed():
    assert rec.html_to_text("&lt;p&gt;Hello&nbsp;&lt;b&gt;team&lt;/b&gt;&lt;/p&gt;") == "Hello team"


def test_repeated_role_is_shown_once(monkeypatch):
    monkeypatch.setattr(rec.ml_predictor, "predict", lambda text: GENUINE)
    copies = [listing(url="https://remotive.com/1"), listing(url="https://remotive.com/2")]
    monkeypatch.setattr(rec, "load_listings", lambda: {"listings": copies, "data_mode": "live", "sources": {}, "cached_at": None})
    assert len(rec.recommend(["python"])["recommendations"]) == 1


def test_extract_includes_user_skill_outside_vocabulary():
    assert "zig" in rec.extract_skills("Must know Zig", ("zig",))


def test_match_percent_is_matched_over_user_skills():
    scored = rec.score_listings(["python", "django", "rust", "go"], [listing()])
    assert scored[0]["match_percent"] == 50.0
    assert scored[0]["matched_skills"] == ["django", "python"]
    assert "sql" in scored[0]["missing_skills"]


def test_listing_with_no_matching_skill_is_dropped():
    assert rec.score_listings(["rust"], [listing()]) == []


def test_ranking_prefers_higher_match():
    weak = listing(title="Backend", description="Python only. " * 10, url="https://remotive.com/2")
    strong = listing(title="Fullstack", description="Python and Django here. " * 10, url="https://remotive.com/3")
    scored = rec.score_listings(["python", "django"], [weak, strong])
    assert scored[0]["title"] == "Fullstack"


def test_verification_excludes_fee_requests(monkeypatch):
    monkeypatch.setattr(rec.ml_predictor, "predict", lambda text: GENUINE)
    bad = listing(description="Python role. A registration fee of Rs 999 is required. " * 8)
    assert rec.verify_listing(bad)["passed"] is False


def test_verification_excludes_predicted_fake(monkeypatch):
    monkeypatch.setattr(rec.ml_predictor, "predict", lambda text: {"available": True, "label": "Fake", "confidence": 0.8})
    assert rec.verify_listing(listing())["passed"] is False


def test_verification_excludes_when_model_cannot_run(monkeypatch):
    monkeypatch.setattr(rec.ml_predictor, "predict", lambda text: {"available": False, "reason": "too short"})
    assert rec.verify_listing(listing())["passed"] is False


def test_verification_badges_include_flags_and_state_network_skipped(monkeypatch):
    monkeypatch.setattr(rec.ml_predictor, "predict", lambda text: GENUINE)
    result = rec.verify_listing(listing(url="https://bit.ly/abc"))
    assert result["network_checks_run"] is False
    assert any(b["check"] == "url_shortener" and b["status"] == WARNING for b in result["badges"])


def test_apply_link_is_unchanged_and_description_not_returned(monkeypatch):
    monkeypatch.setattr(rec.ml_predictor, "predict", lambda text: GENUINE)
    url = "https://remotive.com/jobs/1?utm=abc&x=%20y"
    monkeypatch.setattr(rec, "load_listings", lambda: {"listings": [listing(url=url)], "data_mode": "live", "sources": {}, "cached_at": None})
    item = rec.recommend(["python"])["recommendations"][0]
    assert item["apply_url"] == url
    assert "description" not in item


def test_only_passing_listings_are_shown(monkeypatch):
    monkeypatch.setattr(rec.ml_predictor, "predict", lambda text: GENUINE)
    bad = listing(title="Python scam", description="Python role. Training fee of Rs 999 applies. " * 8, url="https://remotive.com/9")
    monkeypatch.setattr(rec, "load_listings", lambda: {"listings": [listing(), bad], "data_mode": "live", "sources": {}, "cached_at": None})
    outcome = rec.recommend(["python"])
    assert [r["title"] for r in outcome["recommendations"]] == ["Python Developer"]
    assert outcome["excluded"] == 1


def test_link_label_official_only_on_company_domain():
    assert rec.link_label(listing(url="https://www.acme.com/careers/1")) == "Official company career page"
    assert rec.link_label(listing(url="https://remotive.com/jobs/1")) == "via Remotive"
    assert rec.link_label(listing(url="https://other-company.com/j/1")) == "via Remotive"


def test_failed_apis_fall_back_to_labelled_cached_sample(monkeypatch, tmp_path):
    def down():
        raise requests.ConnectionError()

    monkeypatch.setattr(rec, "fetch_remotive", down)
    monkeypatch.setattr(rec, "fetch_arbeitnow", down)
    monkeypatch.setitem(rec._live_cache, "listings", [])
    sample = tmp_path / "sample.json"
    sample.write_text(json.dumps({"fetched_at": "2026-11-08T00:00:00+00:00", "listings": [listing()]}), encoding="utf-8")
    monkeypatch.setattr(rec, "CACHED_SAMPLE_PATH", sample)
    loaded = rec.load_listings()
    assert loaded["data_mode"] == "cached_sample"
    assert loaded["cached_at"].startswith("2026-11-08")


def test_nothing_is_invented_when_no_source_or_sample(monkeypatch, tmp_path):
    def down():
        raise requests.ConnectionError()

    monkeypatch.setattr(rec, "fetch_remotive", down)
    monkeypatch.setattr(rec, "fetch_arbeitnow", down)
    monkeypatch.setitem(rec._live_cache, "listings", [])
    monkeypatch.setattr(rec, "CACHED_SAMPLE_PATH", tmp_path / "absent.json")
    outcome = rec.recommend(["python"])
    assert outcome["recommendations"] == []
    assert outcome["data_mode"] == "unavailable"
