"""Job application forms made with Google Forms."""

import json

import pytest

import config
from services import analyzer, scraper
from services.net import FetchResult
from services.result import NOT_CHECKED, VERIFIED, WARNING

FORM_URL = "https://docs.google.com/forms/d/e/abc/viewform"
DESCRIPTION = "We're hiring a Business Development Associate. Experience: 0-1 year. Salary: 3.5 LPA. Responsibilities: call leads. Apply now. " * 3


def form_page(questions=("NAME", "PERSONAL E-MAIL"), owner="Techvedhu", data=True):
    items = [[index, question, None, 0, [[index, None, 1]]] for index, question in enumerate(questions)]
    block = f"<script>var FB_PUBLIC_LOAD_DATA_ = {json.dumps([None, [DESCRIPTION, items, None, None, None, None, None, None, 'Sales Associate']])};</script>" if data else ""
    footer = f"<div>This form was created inside of {owner}. Report</div>" if owner else "<div>Report</div>"
    meta = f'<meta property="og:title" content="Sales Associate"><meta property="og:description" content="{DESCRIPTION}">'
    return f"<html><head>{meta}</head><body>{footer}{block}</body></html>"


def fetched(html, url=FORM_URL):
    return FetchResult(final_url=url, status_code=200, content_type="text/html", text=html, hops=[{"url": url, "status": 200}])


def test_form_title_description_questions_and_owner_are_read():
    posting = scraper.read_posting(FORM_URL, fetched(form_page()))
    assert posting["title"] == "Sales Associate" and posting["company"] == "Techvedhu"
    assert posting["questions"] == ["NAME", "PERSONAL E-MAIL"]
    assert "Business Development Associate" in posting["description"] and "Application form questions:\nNAME" in posting["description"]


def test_open_graph_tags_are_used_if_googles_data_block_changes():
    posting = scraper.read_posting(FORM_URL, fetched(form_page(data=False)))
    assert posting["title"] == "Sales Associate" and posting["questions"] == []
    assert scraper.check_application_form(posting)["status"] == NOT_CHECKED


def test_form_page_is_not_sent_to_the_browser_and_its_text_is_analysed():
    page = fetched(form_page())
    assert scraper.needs_rendering(page) is False
    text, result = scraper.extract_job_text(page)
    assert "Google Forms" in result["details"] and "Business Development" in text


@pytest.mark.parametrize("question,severity", [
    ("Enter the OTP you received", "high"),
    ("UPI transaction ID of the registration fee", "high"),
    ("AADHAAR NUMBER", "medium"),
    ("Bank account number and IFSC", "medium"),
])
def test_sensitive_form_questions_are_flagged(question, severity):
    result = scraper.check_application_form(scraper.parse_google_form(form_page(("NAME", question))))
    assert result["status"] == WARNING and result["evidence"]["severity"] == severity and question in result["details"]


def test_ordinary_form_questions_pass_and_name_the_owner_without_vouching_for_it():
    result = scraper.check_application_form(scraper.parse_google_form(form_page(("NAME", "COLLEGE", "PASSED OUT YEAR"))))
    assert result["status"] == VERIFIED and "does not prove" in result["details"]


def test_a_form_without_an_organisation_says_so():
    result = scraper.check_application_form(scraper.parse_google_form(form_page(owner="")))
    assert "personal account" in result["details"]


def test_pages_that_are_not_forms_skip_the_form_check():
    assert scraper.check_application_form(None)["status"] == NOT_CHECKED
    assert scraper.check_application_form({"title": "x", "description": "y"})["status"] == NOT_CHECKED


@pytest.mark.parametrize("url", ["https://forms.gle/abc", FORM_URL, "https://forms.office.com/r/abc"])
def test_form_builder_domains_are_never_treated_as_the_employer(url):
    assert analyzer._company_domain(url, "") == ""


def test_googles_own_short_link_redirect_is_not_a_warning():
    assert config.SAME_OWNER_REDIRECTS["forms.gle"] == "google.com"
