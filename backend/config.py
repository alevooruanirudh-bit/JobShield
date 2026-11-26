"""Central settings for the backend. Every tunable number lives here."""

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
load_dotenv(PROJECT_ROOT / ".env")

DATA_DIR = BACKEND_DIR / "data"
MODELS_DIR = PROJECT_ROOT / "ml" / "models"
ML_SRC_DIR = PROJECT_ROOT / "ml" / "src"
DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'jobshield.sqlite3'}")
SECRET_KEY_FILE = BACKEND_DIR / ".secret_key"

# ----- Optional API keys. Blank means the related check reports NOT_CHECKED. -----
GOOGLE_SAFE_BROWSING_API_KEY = os.environ.get("GOOGLE_SAFE_BROWSING_API_KEY", "").strip()
VIRUSTOTAL_API_KEY = os.environ.get("VIRUSTOTAL_API_KEY", "").strip()
ADZUNA_APP_ID = os.environ.get("ADZUNA_APP_ID", "").strip()
ADZUNA_APP_KEY = os.environ.get("ADZUNA_APP_KEY", "").strip()

# ----- Network limits -----
NETWORK_TIMEOUT_SECONDS = 5
MAX_REDIRECTS = 5
MAX_PAGE_BYTES = 2_000_000
USER_AGENT = "Mozilla/5.0 (compatible; JobShieldAI/1.0; student research project)"

# ----- Input limits -----
MAX_DESCRIPTION_CHARS = 50_000
MAX_URL_CHARS = 2_048
MAX_SKILLS = 30
MAX_COMPANY_NAME_CHARS = 200
# Below these sizes a statistical prediction would be meaningless, so it is not made.
MIN_ML_WORDS = 20
MIN_ML_VOCABULARY_HITS = 10
# Share of a text's words the model must recognise. The model was trained on
# English ads, so a Dutch ad falls below this and gets no prediction.
MIN_ML_VOCABULARY_COVERAGE = 0.75
MIN_SCRAPED_CHARS = 200

# ----- Reading any job page -----
# A page with less text than this, and no job data, is opened in a headless browser.
MIN_READABLE_CHARS = 600
RENDER_TIMEOUT_SECONDS = 15
RENDER_SETTLE_SECONDS = 4
# LinkedIn sends its job pages complete and does not allow browser automation.
NO_RENDER_DOMAINS = {"linkedin.com"}
# A page must use this many different job-ad terms before the model is asked about it.
MIN_JOB_AD_TERMS = 3

# ----- User accounts -----
MIN_PASSWORD_CHARS = 8
MAX_PASSWORD_CHARS = 128
MAX_NAME_CHARS = 100
MAX_EMAIL_CHARS = 254
SESSION_LIFETIME_DAYS = 7
# After this many wrong passwords, the same address and email must wait.
MAX_FAILED_LOGINS = 5
LOGIN_LOCKOUT_MINUTES = 15

# ----- URL heuristics -----
URL_SHORTENERS = {
    "bit.ly", "tinyurl.com", "goo.gl", "t.co", "ow.ly", "is.gd", "buff.ly", "cutt.ly",
    "rebrand.ly", "shorturl.at", "tiny.cc", "rb.gy", "t.ly", "lnkd.in", "shorte.st", "adf.ly",
}
# TLDs often seen in abuse reports. A listed TLD is a weak signal, not proof.
SUSPICIOUS_TLDS = {
    "xyz", "top", "click", "loan", "work", "icu", "tk", "ml", "ga", "cf", "gq",
    "buzz", "rest", "cam", "monster", "cyou", "sbs", "quest", "bid", "win", "download",
}
# Hosting sites whose domain says nothing about the employer's own domain.
JOB_BOARD_DOMAINS = {
    "linkedin.com", "indeed.com", "naukri.com", "glassdoor.com", "monster.com", "shine.com",
    "foundit.in", "timesjobs.com", "internshala.com", "ziprecruiter.com", "remotive.com",
    "arbeitnow.com", "adzuna.com", "adzuna.in", "wellfound.com", "lever.co", "greenhouse.io",
    "workday.com", "myworkdayjobs.com", "smartrecruiters.com", "ashbyhq.com",
    "keka.com", "darwinbox.in", "zohorecruit.com", "zohorecruit.in", "jobvite.com", "icims.com", "taleo.net", "bamboohr.com", "workable.com", "breezy.hr", "recruitee.com", "teamtailor.com", "successfactors.com",
    "unstop.com", "apna.co", "workindia.in", "cutshort.io", "instahyre.com", "hirist.tech", "freshersworld.com",
}
# A company whose only "website" is one of these has no site of its own.
SOCIAL_MEDIA_DOMAINS = {"facebook.com", "instagram.com", "twitter.com", "x.com", "t.me", "telegram.org", "whatsapp.com", "wa.me", "youtube.com", "blogspot.com", "wixsite.com", "sites.google.com", "google.com"}
# Free form builders. Anyone can make a form on these, so their domain says nothing about the employer.
FORM_HOST_DOMAINS = {"forms.gle", "google.com", "office.com", "microsoft.com", "typeform.com", "jotform.com", "tally.so", "zohopublic.in", "zohopublic.com"}
# Short links run by the same company as the site they open, so following them is not a warning.
SAME_OWNER_REDIRECTS = {"forms.gle": "google.com", "g.co": "google.com", "lnkd.in": "linkedin.com"}
# Fewer followers than this on a company page is a weak warning sign.
MIN_EMPLOYER_FOLLOWERS = 50

# ----- Domain heuristic: a domain younger than this many days is a warning -----
NEW_DOMAIN_DAYS = 180

# ----- Salary heuristics (documented in docs/MODULES.md). These are rough judgement
# calls chosen by the project team, not market statistics. -----
SALARY_LIMITS = {
    "INR": {"hour": 1_000, "day": 5_000, "week": 30_000, "month_no_experience": 100_000, "month_part_time": 40_000},
    "USD": {"hour": 100, "day": 500, "week": 2_500, "month_no_experience": 8_000, "month_part_time": 3_000},
}

# ----- Risk engine: score = ML points + rule points, out of 100 -----
RISK_ML_MAX_POINTS = 60
RISK_RULE_POINTS = {"high": 30, "medium": 12, "low": 4}
RISK_RULE_CAP = 40
RISK_MEDIUM_FROM = 30  # A score below this is Low.
RISK_HIGH_FROM = 60  # A score at or above this is High.
# A calibrated probability this high means about 9 in 10 such ads are fake, so it is High by itself.
RISK_HIGH_PROBABILITY = 0.90

DISCLAIMER = "Passing these checks does not guarantee the job is genuine."

# ----- Recommendations -----
RECOMMENDER_MAX_RESULTS = 12
RECOMMENDER_FETCH_LIMIT = 100
RECOMMENDER_CACHE_HOURS = 6


def secret_key() -> str:
    """Return the key that signs login cookies.

    Uses SECRET_KEY from .env if set. Otherwise one is generated on first start and
    saved next to this file, so users stay logged in when the server restarts.
    """
    configured = os.environ.get("SECRET_KEY", "").strip()
    if configured:
        return configured
    if not SECRET_KEY_FILE.exists():
        SECRET_KEY_FILE.write_text(secrets.token_hex(32), encoding="utf-8")
        SECRET_KEY_FILE.chmod(0o600)  # Readable only by the account running the server.
    return SECRET_KEY_FILE.read_text(encoding="utf-8").strip()
