"""Tying a job application form to a real company."""

import pytest

from services import form_checker, net
from services.net import FetchResult
from services.result import NOT_CHECKED, VERIFIED, WARNING

FORM_URLS = ["https://forms.gle/AbCdEf123", "https://docs.google.com/forms/d/e/1FAIpQLSc_LongFormIdentifier_123/viewform"]


def form(description="We're hiring sales associates. Apply now.", owner="Techvedhu"):
    return {"source": "google_form", "description": description, "form_owner": owner, "questions": ["NAME"]}


def site(title, body=""):
    return lambda url: FetchResult(final_url=url, status_code=200, content_type="text/html", text=f"<title>{title}</title>{body}", hops=[])


def test_a_guessed_site_is_used_only_if_it_calls_itself_by_the_owners_name(monkeypatch):
    monkeypatch.setattr(form_checker, "_fetch", site("TechVedhu — Courses"))
    assert form_checker.find_owner_site(form(), FORM_URLS)["website"] == "https://techvedhu.com/"
    monkeypatch.setattr(form_checker, "_fetch", site("Domain for sale"))
    assert form_checker.find_owner_site(form(), FORM_URLS) is None


def test_a_site_named_in_the_ad_is_tried_first(monkeypatch):
    monkeypatch.setattr(form_checker, "_fetch", site("Acme"))
    found = form_checker.find_owner_site(form("Visit www.acme-hiring.com to learn more. Apply now."), FORM_URLS)
    assert found["domain"] == "acme-hiring.com" and found["how"] == "named in the ad"


def test_free_email_and_form_host_domains_are_never_the_company():
    candidates = form_checker._candidate_domains(form("Mail jobs@gmail.com or see https://forms.gle/x", owner=""))
    assert candidates == []


def test_a_link_to_this_exact_form_on_the_company_site_is_found(monkeypatch):
    monkeypatch.setattr(form_checker, "_fetch", site("TechVedhu", '<a href="https://forms.gle/AbCdEf123">Apply</a>'))
    found = form_checker.find_owner_site(form(), FORM_URLS)
    assert found["links_to_form"]
    assert form_checker.check_form_owner(form(), found)["status"] == VERIFIED


def test_owner_named_in_ad_with_matching_site_is_consistent():
    found = {"domain": "techvedhu.com", "how": "guessed", "site_name": "TechVedhu", "links_to_form": "", "website": "https://techvedhu.com/"}
    result = form_checker.check_form_owner(form("Join Techvedhu as a sales associate."), found)
    assert result["status"] == VERIFIED and "not proven" in result["details"]


def test_an_ad_that_never_names_the_owner_gets_a_low_warning():
    result = form_checker.check_form_owner(form(), None)
    assert result["status"] == WARNING and result["evidence"]["severity"] == "low"


def test_a_form_with_no_organisation_owner_is_a_low_warning():
    result = form_checker.check_form_owner(form(owner=""), None)
    assert result["status"] == WARNING and "personal account" in result["details"]


def test_a_company_name_that_differs_from_the_form_owner_is_a_high_warning():
    result = form_checker.check_form_owner(form(), None, company_name="Infosys")
    assert result["status"] == WARNING and result["evidence"]["severity"] == "high"


def test_the_same_name_typed_differently_is_not_a_mismatch():
    assert form_checker.check_form_owner(form("Join Tech Vedhu."), None, company_name="Tech Vedhu")["evidence"].get("severity") != "high"


def test_pages_that_are_not_forms_skip_the_check():
    assert form_checker.check_form_owner(None, None)["status"] == NOT_CHECKED
    assert form_checker.find_owner_site({"source": "json_ld"}, FORM_URLS) is None


@pytest.mark.parametrize("header,body,expected", [
    ("text/html", "<meta charset='utf-8'><title>A — B</title>".encode(), "A — B"),
    ("text/html", "<title>A — B</title>".encode(), "A — B"),
    ("text/html; charset=windows-1252", "<title>A \x97 B</title>".encode("latin-1"), "A — B"),
])
def test_pages_without_a_charset_header_are_not_garbled(monkeypatch, header, body, expected):
    class Response:
        status_code, is_redirect, headers = 200, False, {"content-type": header}
        encoding = "windows-1252" if "charset" in header else "ISO-8859-1"
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def iter_content(self, chunk_size): yield body
    monkeypatch.setattr(net, "assert_public_host", lambda host: ["93.184.216.34"])
    monkeypatch.setattr(net.requests, "get", lambda *a, **k: Response())
    assert expected in net.safe_fetch("https://example.com/").text
