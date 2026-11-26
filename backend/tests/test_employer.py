"""The employer layer, the added scam rules, and the four-layer verdict. No real network."""

import json

import pytest
import requests

from services import employer_checker as ec
from services import net, risk_engine, text_rules
from services.net import FetchResult
from services.result import FAILED, NOT_CHECKED, VERIFIED, WARNING


def company_page(followers="12,000", website="https%3A%2F%2Fwww.examplecorp.com", logo="company-logo_200", about="We build things."):
    website_row = f'<div data-test-id="about-us__website"><dd><a href="https://www.linkedin.com/redir/redirect?url={website}&amp;urlhash=x">site</a></dd></div>' if website else ""
    about_row = f'<p data-test-id="about-us__description">{about}</p>' if about else ""
    return f"""<html><body>
    <h1 class="top-card-layout__title">Example Corp</h1>
    <h3 class="top-card-layout__first-subline">Pune, India {followers} followers</h3>
    <img class="top-card-layout__entity-image" data-delayed-url="https://media.licdn.com/{logo}/x">
    {website_row}
    <div data-test-id="about-us__size"><dd>51-200 employees</dd></div>
    <div data-test-id="about-us__foundedOn"><dd>2011</dd></div>
    {about_row}
    </body></html>"""


def employer(**changes):
    profile = {"name": "Example Corp", "website": "https://www.examplecorp.com", "size": "51-200 employees", "founded": "2011", "industry": "IT", "followers": 12000, "has_logo": True, "has_about": True}
    base = {"name": "Example Corp", "website": "https://www.examplecorp.com", "domain": "examplecorp.com", "profile": profile, "profile_problem": "", "signals": {"has_logo": True, "has_profile": True}}
    return {**base, **changes}


def fetched(text="", status=200):
    return FetchResult(final_url="https://x.example/", status_code=status, content_type="text/html", text=text, hops=[])


# ----- Reading the company page -----


def test_company_page_is_parsed():
    profile = ec.parse_linkedin_company(company_page())
    assert profile["website"] == "https://www.examplecorp.com"
    assert profile["followers"] == 12000 and profile["founded"] == "2011"
    assert profile["has_logo"] is True and profile["has_about"] is True


def test_stock_picture_is_not_a_logo():
    assert ec.parse_linkedin_company(company_page(logo="aero-v1/ghost"))["has_logo"] is False


def test_login_wall_is_not_a_profile():
    assert ec.parse_linkedin_company("<html><body>Sign in</body></html>") is None


def test_typed_details_take_priority_and_give_the_model_no_signals():
    result = ec.identify_employer(None, "Typed Name", "typed.example.com")
    assert result["name"] == "Typed Name" and result["website"] == "https://typed.example.com"
    assert result["domain"] == "example.com" and result["signals"] is None


def test_only_linkedin_company_pages_are_fetched(monkeypatch):
    monkeypatch.setattr(net, "safe_fetch", lambda url: pytest.fail("should not fetch"))
    result = ec.identify_employer({"company": "X", "company_url": "https://evil.example/company/x"})
    assert result["profile"] is None and result["signals"] is None


# ----- Profile and website checks -----


def test_healthy_profile_is_verified_but_not_called_proof():
    result = ec.check_profile(employer())
    assert result["status"] == VERIFIED and "can be created by anyone" in result["details"]


def test_few_followers_is_a_low_warning():
    profile = {**employer()["profile"], "followers": 3}
    result = ec.check_profile(employer(profile=profile))
    assert result["status"] == WARNING and result["evidence"]["severity"] == "low"


def test_missing_logo_warns_without_points_because_the_model_counts_it():
    profile = {**employer()["profile"], "has_logo": False}
    result = ec.check_profile(employer(profile=profile))
    assert result["status"] == WARNING and "severity" not in result["evidence"]


def test_no_profile_is_not_checked_and_never_held_against_the_employer():
    result = ec.check_profile(employer(profile=None, profile_problem="LinkedIn refused."))
    assert result["status"] == NOT_CHECKED


def test_profile_without_website_warns():
    result = ec.check_website(employer(website="", domain=""))
    assert result["status"] == WARNING and result["evidence"]["severity"] == "medium"


def test_no_website_and_no_profile_is_not_checked():
    assert ec.check_website(employer(website="", domain="", profile=None))["status"] == NOT_CHECKED


@pytest.mark.parametrize("domain", ["facebook.com", "linkedin.com", "unstop.com"])
def test_social_or_portal_page_is_not_a_company_website(domain):
    result = ec.check_website(employer(website=f"https://{domain}/acme", domain=domain))
    assert result["status"] == WARNING


def test_website_online_is_verified(monkeypatch):
    monkeypatch.setattr(net, "safe_fetch", lambda url: fetched())
    assert ec.check_website(employer())["status"] == VERIFIED


def test_nonexistent_website_fails(monkeypatch):
    def missing(url):
        raise net.HostNotFound()

    monkeypatch.setattr(net, "safe_fetch", missing)
    result = ec.check_website(employer())
    assert result["status"] == FAILED and result["evidence"]["severity"] == "medium"


def test_website_blocking_automation_is_not_checked(monkeypatch):
    monkeypatch.setattr(net, "safe_fetch", lambda url: fetched(status=403))
    assert ec.check_website(employer())["status"] == NOT_CHECKED


# ----- Public records and impersonation -----


@pytest.mark.parametrize(
    "name, expected",
    [("Accenture in India", "accenture"), ("Acme Pvt. Ltd.", "acme"), ("ACME Private Limited", "acme"), ("Tata Consultancy Services", "tata consultancy services")],
)
def test_company_names_are_normalized(name, expected):
    assert ec.normalize_company_name(name) == expected


def registry_fetch(search=None, claims=None, gleif=None):
    def fake(url):
        if "wbsearchentities" in url:
            body = {"search": search or []}
        elif "wbgetclaims" in url:
            body = {"claims": {"P856": [{"mainsnak": {"datavalue": {"value": v}}} for v in claims or []]}}
        else:
            body = {"data": gleif or []}
        return fetched(json.dumps(body))

    return fake


def test_wikidata_company_is_verified_with_its_website(monkeypatch):
    monkeypatch.setattr(net, "safe_fetch", registry_fetch([{"id": "Q1", "label": "Example Corp", "description": "software company"}], ["https://www.examplecorp.com"]))
    result, record = ec.check_registry(employer())
    assert result["status"] == VERIFIED and record["websites"] == ["https://www.examplecorp.com"]


def test_alternate_name_on_wikidata_is_accepted(monkeypatch):
    found = [{"id": "Q1", "label": "Example Corp Technology Solutions", "description": "IT company", "match": {"type": "alias", "text": "Example Corp"}}]
    monkeypatch.setattr(net, "safe_fetch", registry_fetch(found, ["https://www.examplecorp.com"]))
    assert ec.check_registry(employer())[0]["status"] == VERIFIED


def test_same_named_person_is_not_a_company(monkeypatch):
    monkeypatch.setattr(net, "safe_fetch", registry_fetch([{"id": "Q1", "label": "Example Corp", "description": "British footballer"}]))
    assert ec.check_registry(employer())[1] is None


def test_gleif_is_the_fallback(monkeypatch):
    monkeypatch.setattr(net, "safe_fetch", registry_fetch(gleif=[{"attributes": {"value": "EXAMPLE CORP PRIVATE LIMITED"}}]))
    result, record = ec.check_registry(employer())
    assert result["status"] == VERIFIED and record["source"] == "GLEIF"


def test_unlisted_company_does_not_count_against_it(monkeypatch):
    monkeypatch.setattr(net, "safe_fetch", registry_fetch())
    result, _ = ec.check_registry(employer())
    assert result["status"] == NOT_CHECKED and "severity" not in result["evidence"]


def test_registry_failure_is_not_checked(monkeypatch):
    def down(url):
        raise requests.ConnectionError()

    monkeypatch.setattr(net, "safe_fetch", down)
    assert ec.check_registry(employer())[0]["status"] == NOT_CHECKED


RECORD = {"source": "Wikidata", "name": "Example Corp", "description": "software company", "websites": ["https://www.examplecorp.com"]}


def test_matching_official_website_is_verified():
    assert ec.check_name_match(employer(), RECORD)["status"] == VERIFIED


def test_regional_site_of_the_same_company_is_accepted():
    assert ec.check_name_match(employer(domain="examplecorp.in"), RECORD)["status"] == VERIFIED


def test_known_name_on_another_website_is_flagged_as_impersonation():
    result = ec.check_name_match(employer(domain="examplecorp-careers.xyz"), RECORD)
    assert result["status"] == WARNING and result["evidence"]["severity"] == "high"
    assert "impersonation" in result["details"]


def test_name_match_needs_a_record_and_a_website():
    assert ec.check_name_match(employer(), None)["status"] == NOT_CHECKED
    assert ec.check_name_match(employer(domain=""), RECORD)["status"] == NOT_CHECKED


# ----- Scam behaviour rules -----


@pytest.mark.parametrize(
    "text",
    [
        "Contact us on WhatsApp 98765 43210 to apply.",
        "Send your CV to +91 9876543210 on WhatsApp.",
        "Join here: https://t.me/earnfast",
        "Message wa.me/919876543210 now.",
        "Telegram: @hiringmanager1",
    ],
)
def test_private_chat_routes_are_flagged(text):
    assert text_rules.check_off_platform_contact(text)["status"] == WARNING


@pytest.mark.parametrize("text", ["Experience with Telegram bots is a plus.", "We built our own WhatsApp integration for customers. Call 020 1234 5678."])
def test_mentioning_a_messenger_is_not_enough(text):
    assert text_rules.check_off_platform_contact(text)["status"] == VERIFIED


@pytest.mark.parametrize(
    "text, severity",
    [
        ("Share the OTP you receive to confirm.", "high"),
        ("Please provide your ATM PIN for salary setup.", "high"),
        ("Send your Aadhaar and PAN card to apply.", "medium"),
        ("Submit your bank details to register.", "medium"),
    ],
)
def test_requests_for_sensitive_details_are_flagged(text, severity):
    result = text_rules.check_personal_data_request(text)
    assert result["status"] == WARNING and result["evidence"]["severity"] == severity


@pytest.mark.parametrize("text", ["We will never ask you to share your OTP.", "Build a secure OTP login service in Python.", "Experience with bank statements is useful."])
def test_innocent_mentions_are_not_flagged(text):
    assert text_rules.check_personal_data_request(text)["status"] == VERIFIED


# ----- One verdict from four layers -----

GENUINE = {"available": True, "label": "Genuine", "probability_fake": 0.02, "model_name": "Test model"}


def check(name, status=VERIFIED, severity=None):
    evidence = {"severity": severity} if severity else {}
    return {"check": name, "status": status, "details": f"{name} detail", "evidence": evidence}


def layer(risk, key):
    return next(item for item in risk["layers"] if item["key"] == key)


def test_all_four_layers_are_reported():
    risk = risk_engine.assess(GENUINE, [check("employer_profile")])
    assert [item["key"] for item in risk["layers"]] == ["text", "employer", "consistency", "behaviour"]


def test_good_wording_from_an_impersonator_is_still_high_risk():
    risk = risk_engine.assess(GENUINE, [check("employer_name_match", WARNING, "high")])
    assert risk["level"] == "High" and risk["verdict"] == "Likely fake"
    assert layer(risk, "text")["state"] == "clear" and layer(risk, "consistency")["state"] == "concern"


def test_clean_result_never_says_safe_or_genuine():
    risk = risk_engine.assess(GENUINE, [check("employer_profile"), check("payment_request")])
    assert risk["verdict"] == "No strong signs of fraud"
    assert "safe" not in risk["verdict"].lower() and "genuine" not in risk["verdict"].lower()


def test_very_confident_fake_prediction_is_high_even_without_rule_flags():
    fake = {"available": True, "label": "Fake", "probability_fake": 0.95, "model_name": "Test model"}
    risk = risk_engine.assess(fake, [check("payment_request")])
    assert risk["level"] == "High" and risk["verdict"] == "Likely fake"


def test_moderately_confident_fake_prediction_stays_medium():
    fake = {"available": True, "label": "Fake", "probability_fake": 0.6, "model_name": "Test model"}
    assert risk_engine.assess(fake, [check("payment_request")])["level"] == "Medium"


def test_unchecked_employer_is_called_out():
    assert risk_engine.assess(GENUINE, [check("employer_profile", NOT_CHECKED)])["employer_unverified"] is True
    assert risk_engine.assess(GENUINE, [check("employer_profile")])["employer_unverified"] is False


# ----- Fetching responses with missing or invalid encodings -----


class FakeResponse:
    status_code = 200
    is_redirect = False
    headers = {"content-type": "application/json"}

    def __init__(self, encoding):
        self.encoding = encoding

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_content(self, chunk_size):
        yield '{"name": "café"}'.encode("utf-8")


@pytest.mark.parametrize("encoding", [None, "not-a-real-encoding"])
def test_fetch_survives_a_missing_or_invalid_encoding(monkeypatch, encoding):
    monkeypatch.setattr(net, "assert_public_host", lambda host: ["93.184.216.34"])
    monkeypatch.setattr(net.requests, "get", lambda *args, **kwargs: FakeResponse(encoding))
    assert json.loads(net.safe_fetch("https://x.example/").text) == {"name": "café"}
