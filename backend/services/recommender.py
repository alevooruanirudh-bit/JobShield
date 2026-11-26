"""Skill-based job recommendations from public job-board APIs.

Listings are never invented. Each comes from an API response, and the apply
link is passed through exactly as the API returned it. If every API is
unreachable, a real saved response is used and labelled "cached sample".
"""

from __future__ import annotations

import html
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import requests
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

import config
from services import ml_predictor, net, text_rules, url_checker
from services.result import FAILED, WARNING, severity_of

CACHED_SAMPLE_PATH = config.DATA_DIR / "cached_jobs.json"

SKILL_ALIASES = {
    "js": "javascript", "ts": "typescript", "py": "python", "reactjs": "react", "react.js": "react",
    "vuejs": "vue", "vue.js": "vue", "angularjs": "angular", "node": "node.js", "nodejs": "node.js",
    "nextjs": "next.js", "postgres": "postgresql", "mongo": "mongodb", "k8s": "kubernetes",
    "ml": "machine learning", "dl": "deep learning", "golang": "go", "amazon web services": "aws",
    "google cloud platform": "gcp", "powerbi": "power bi", "sklearn": "scikit-learn", "ai/ml": "machine learning",
}
TAG_RE = re.compile(r"<[^>]+>")
# These skills are also everyday words ("go to market", "excel in"), so they must
# appear capitalised in a listing to count.
CAPITALISED_ONLY_SKILLS = {"go", "r", "excel", "express", "spring", "swift", "unity", "sketch", "rust", "flask"}

# Live results are kept for a few hours: Remotive asks clients not to poll frequently.
_live_cache: dict = {"at": 0.0, "listings": [], "sources": {}}


def normalize_skill(skill: str) -> str:
    cleaned = re.sub(r"\s+", " ", skill.strip().lower())
    return SKILL_ALIASES.get(cleaned, cleaned)


@lru_cache(maxsize=1)
def vocabulary() -> tuple[str, ...]:
    lines = (config.DATA_DIR / "skills_vocabulary.txt").read_text(encoding="utf-8").splitlines()
    return tuple(line.strip().lower() for line in lines if line.strip() and not line.startswith("#"))


@lru_cache(maxsize=2_000)
def _skill_pattern(skill: str) -> re.Pattern:
    # Plain \b fails around "c++" and ".net", so explicit neighbours are used.
    if skill in CAPITALISED_ONLY_SKILLS:
        return re.compile(rf"(?<![\w+#.]){re.escape(skill.capitalize())}(?![\w+#])")
    return re.compile(rf"(?<![\w+#.]){re.escape(skill)}(?![\w+#])", re.IGNORECASE)


def extract_skills(text: str, extra: tuple[str, ...] = ()) -> set[str]:
    """Find vocabulary skills, plus the user's own skills, in listing text."""
    found = {skill for skill in (*vocabulary(), *extra) if _skill_pattern(skill).search(text)}
    return {SKILL_ALIASES.get(skill, skill) for skill in found}


def html_to_text(value: str) -> str:
    # Some APIs escape their HTML (&lt;p&gt;), so unescape before removing tags.
    return re.sub(r"\s+", " ", html.unescape(TAG_RE.sub(" ", html.unescape(value or "")))).strip()


# ----- API clients. Each returns listings in one common shape. -----


def _get_json(url: str, **kwargs) -> dict:
    response = requests.get(url, timeout=config.NETWORK_TIMEOUT_SECONDS, headers={"User-Agent": config.USER_AGENT}, **kwargs)
    response.raise_for_status()
    return response.json()


def fetch_remotive() -> list[dict]:
    jobs = _get_json("https://remotive.com/api/remote-jobs", params={"limit": config.RECOMMENDER_FETCH_LIMIT}).get("jobs", [])
    return [
        {"title": j.get("title", ""), "company": j.get("company_name", ""), "description": html_to_text(j.get("description", "")),
         "apply_url": j.get("url", ""), "source": "Remotive", "location": j.get("candidate_required_location", ""), "published": j.get("publication_date", "")}
        for j in jobs
    ]


def fetch_arbeitnow() -> list[dict]:
    jobs = _get_json("https://www.arbeitnow.com/api/job-board-api").get("data", [])
    return [
        {"title": j.get("title", ""), "company": j.get("company_name", ""), "description": html_to_text(j.get("description", "")),
         "apply_url": j.get("url", ""), "source": "Arbeitnow", "location": j.get("location", ""), "published": str(j.get("created_at", ""))}
        for j in jobs
    ]


def fetch_adzuna() -> list[dict]:
    """Fetch Indian listings from Adzuna. Used only when a free key is configured."""
    jobs = _get_json(
        "https://api.adzuna.com/v1/api/jobs/in/search/1",
        params={"app_id": config.ADZUNA_APP_ID, "app_key": config.ADZUNA_APP_KEY, "results_per_page": 50, "content-type": "application/json"},
    ).get("results", [])
    return [
        {"title": j.get("title", ""), "company": (j.get("company") or {}).get("display_name", ""), "description": html_to_text(j.get("description", "")),
         "apply_url": j.get("redirect_url", ""), "source": "Adzuna", "location": (j.get("location") or {}).get("display_name", ""), "published": j.get("created", "")}
        for j in jobs
    ]


def fetch_live_listings() -> tuple[list[dict], dict]:
    """Query all sources at once. Returns (listings, {source: "ok" or "unavailable"})."""
    sources = {"Remotive": fetch_remotive, "Arbeitnow": fetch_arbeitnow}
    if config.ADZUNA_APP_ID and config.ADZUNA_APP_KEY:
        sources["Adzuna"] = fetch_adzuna

    listings, status = [], {}
    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        futures = {name: pool.submit(fetcher) for name, fetcher in sources.items()}
    for name, future in futures.items():
        try:
            listings += future.result()
            status[name] = "ok"
        except (requests.RequestException, ValueError):
            status[name] = "unavailable"
    return listings, status


def load_listings() -> dict:
    """Return live listings when possible, otherwise the saved real sample."""
    if time.time() - _live_cache["at"] < config.RECOMMENDER_CACHE_HOURS * 3600 and _live_cache["listings"]:
        return {"listings": _live_cache["listings"], "data_mode": "live", "sources": _live_cache["sources"], "cached_at": None}

    listings, status = fetch_live_listings()
    if listings:
        _live_cache.update(at=time.time(), listings=listings, sources=status)
        return {"listings": listings, "data_mode": "live", "sources": status, "cached_at": None}

    try:
        sample = json.loads(CACHED_SAMPLE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"listings": [], "data_mode": "unavailable", "sources": status, "cached_at": None}
    return {"listings": sample["listings"], "data_mode": "cached_sample", "sources": status, "cached_at": sample["fetched_at"]}


# ----- Matching and verification -----


def score_listings(skills: list[str], listings: list[dict]) -> list[dict]:
    """Add matched and missing skills, match %, and TF-IDF similarity; keep matches only."""
    normalized = list(dict.fromkeys(normalize_skill(s) for s in skills))
    documents = [f"{item['title']} {item['description']}" for item in listings]
    vectorizer = TfidfVectorizer(stop_words="english", sublinear_tf=True)
    matrix = vectorizer.fit_transform(documents)
    similarities = cosine_similarity(vectorizer.transform([" ".join(normalized)]), matrix).ravel()

    scored = []
    for item, document, similarity in zip(listings, documents, similarities):
        listing_skills = extract_skills(document, tuple(normalized))
        matched = sorted(set(normalized) & listing_skills)
        if matched:
            scored.append(
                {
                    **item,
                    "matched_skills": matched,
                    "missing_skills": sorted(listing_skills - set(normalized))[:15],
                    "match_percent": round(100 * len(matched) / len(normalized), 1),
                    "similarity": round(float(similarity), 4),
                }
            )
    scored.sort(key=lambda s: (s["match_percent"], s["similarity"]), reverse=True)
    return scored


def link_label(item: dict) -> str:
    """Say "official" only when the link's domain matches the company's name exactly."""
    domain = net.registered_domain(item["apply_url"])
    company = re.sub(r"[^a-z0-9]", "", item["company"].lower())
    if domain and company and domain not in config.JOB_BOARD_DOMAINS and domain.split(".")[0] == company:
        return "Official company career page"
    return f"via {item['source']}"


def verify_listing(item: dict) -> dict:
    """Run the ML model and the offline rules on one listing.

    Network checks are skipped per listing because dozens of DNS and WHOIS
    calls would make a request take minutes.
    """
    text = f"{item['title']}\n\n{item['description']}"
    format_result = url_checker.check_format(item["apply_url"])
    checks = [format_result, *text_rules.run_text_rules(text)]
    if format_result["status"] != FAILED:
        host = net.urlsplit_host(item["apply_url"])
        checks += [url_checker.check_shortener(host), url_checker.check_ip_host(host), url_checker.check_tld(host)]

    prediction = ml_predictor.predict(text)
    failures = []
    if not prediction["available"]:
        failures.append(f"ML not run: {prediction['reason']}")
    elif prediction["label"] != "Genuine":
        failures.append("Predicted fake by the ML model")
    failures += [c["details"] for c in checks if c["status"] == FAILED]
    failures += [c["details"] for c in checks if c["status"] == WARNING and severity_of(c) == "high"]

    return {
        "passed": not failures,
        "failures": failures,
        "ml_label": prediction.get("label"),
        "ml_confidence": prediction.get("confidence"),
        "badges": [{"check": c["check"], "status": c["status"], "details": c["details"]} for c in checks],
        "network_checks_run": False,
    }


def recommend(skills: list[str]) -> dict:
    """Return only listings that matched the skills and passed verification."""
    loaded = load_listings()
    base = {"data_mode": loaded["data_mode"], "sources": loaded["sources"], "cached_at": loaded["cached_at"]}
    if not loaded["listings"]:
        return {**base, "recommendations": [], "examined": 0, "excluded": 0, "excluded_reasons": [], "message": "No job source is reachable and no saved sample exists."}

    scored = score_listings(skills, loaded["listings"])
    accepted, excluded_reasons, seen = [], [], set()
    for item in scored:
        if len(accepted) >= config.RECOMMENDER_MAX_RESULTS:
            break
        # Boards often repeat one role for several cities.
        identity = (item["title"].lower(), item["company"].lower())
        if identity in seen:
            continue
        seen.add(identity)
        verification = verify_listing(item)
        if verification["passed"]:
            summary = {k: v for k, v in item.items() if k != "description"}
            accepted.append({**summary, "excerpt": item["description"][:220], "verification": verification, "link_label": link_label(item)})
        else:
            excluded_reasons.append({"title": item["title"], "company": item["company"], "reasons": verification["failures"]})

    message = None if accepted else "No listing matched these skills and passed verification."
    return {**base, "recommendations": accepted, "examined": len(accepted) + len(excluded_reasons), "matched_listings": len(scored), "excluded": len(excluded_reasons), "excluded_reasons": excluded_reasons, "message": message}
