"""Reading a job from any website, and the final Fake / Not fake answer."""

import json

import pytest

from services import browser, employer_checker, risk_engine, scraper
from services.net import FetchResult
from services.result import FAILED, NOT_CHECKED, VERIFIED

DESCRIPTION = "Analyse sales data using SQL and build reports for the finance team. " * 8
JOB_TEXT = "We are hiring for this position. Responsibilities include reporting. Requirements: SQL experience and strong skills. Apply now. " * 6


def structured_page(**changes):
    data = {
        "@context": "https://schema.org", "@type": "JobPosting", "title": "Data Analyst", "description": f"<p>{DESCRIPTION}</p>",
        "datePosted": "2026-11-01", "hiringOrganization": {"@type": "Organization", "name": "Example Corp", "sameAs": "https://examplecorp.com"},
        "jobLocation": {"address": {"addressLocality": "Pune", "addressCountry": "IN"}},
    }
    data.update(changes)
    return f'<html><head><script type="application/ld+json">{json.dumps(data)}</script></head><body><nav>Menu</nav></body></html>'


def page(text, url="https://jobs.example.org/1", status=200, content_type="text/html", rendered=False):
    return FetchResult(final_url=url, status_code=status, content_type=content_type, text=text, hops=[{"url": url, "status": status}], rendered=rendered)


def test_structured_job_data_is_read_from_any_site():
    posting = scraper.parse_structured_posting(structured_page())
    assert posting["title"] == "Data Analyst" and posting["company"] == "Example Corp"
    assert posting["company_website"] == "https://examplecorp.com" and posting["location"] == "Pune, IN"
    assert "<p>" not in posting["description"]


def test_doubly_escaped_titles_are_shown_correctly():
    assert scraper.parse_structured_posting(structured_page(title="FP&amp;A Manager"))["title"] == "FP&A Manager"


@pytest.mark.parametrize("wrap", [lambda node: [node], lambda node: {"@graph": [{"@type": "WebSite"}, node]}])
def test_structured_data_may_be_nested(wrap):
    node = {"@type": ["JobPosting"], "title": "Analyst", "description": DESCRIPTION, "hiringOrganization": "Example Corp"}
    html = f'<script type="application/ld+json">{json.dumps(wrap(node))}</script>'
    assert scraper.parse_structured_posting(html)["company"] == "Example Corp"


@pytest.mark.parametrize("html", ['<script type="application/ld+json">{broken</script>', '<script type="application/ld+json">{"@type": "Article"}</script>', "<p>no data</p>"])
def test_pages_without_valid_job_data_give_none(html):
    assert scraper.parse_structured_posting(html) is None


MICRODATA_PAGE = f"""<main itemscope itemtype="http://schema.org/JobPosting">
  <h1 itemprop="title">Campus Associate</h1>
  <li itemprop="jobLocation" itemscope itemtype="http://schema.org/Place"><span itemprop="address" itemscope itemtype="http://schema.org/PostalAddress">
    <meta itemprop="addressLocality" content="Chennai"><meta itemprop="addressCountry" content="India"></span></li>
  <div itemprop="hiringOrganization" itemscope itemtype="http://schema.org/Organization"><meta itemprop="name" content="Example Corp"></div>
  <meta itemprop="datePosted" content="2026-07-14">
  <div itemprop="description"><p>About the company.</p></div>
  <div itemprop="responsibilities"><p>{DESCRIPTION}</p></div>
  <div itemprop="qualifications"><p>Any graduate can apply.</p></div>
</main>"""


def test_microdata_job_postings_are_read_with_all_their_sections():
    posting = scraper.parse_structured_posting(MICRODATA_PAGE)
    assert posting["title"] == "Campus Associate" and posting["company"] == "Example Corp"
    assert posting["location"] == "Chennai, India" and posting["posted"] == "2026-07-14"
    for part in ("About the company.", "Analyse sales data", "Any graduate can apply."):
        assert part in posting["description"]


def test_a_one_line_summary_in_the_job_data_gives_way_to_the_ad_on_the_page():
    html = structured_page(description="Data Analyst job. Apply online.").replace("<nav>Menu</nav>", f"<article>{JOB_TEXT}</article>")
    text, result = scraper.extract_job_text(page(html))
    assert "Requirements: SQL experience" in text and text.startswith("Data Analyst\nExample Corp")


def test_a_main_box_holding_only_part_of_the_ad_falls_back_to_the_whole_page():
    duties = "Resolve customer queries by email and chat and meet monthly goals. " * 5
    html = f"<div class='job-description'>{duties}</div><div>{JOB_TEXT}</div>"
    text, result = scraper.extract_job_text(page(html))
    assert result["status"] == VERIFIED and duties.strip()[:40] in text and "Requirements" in text


def test_listing_on_an_unknown_site_is_reported_without_claiming_it_is_genuine():
    result = scraper.check_portal_listing("https://jobs.example.org/1", page(structured_page()))
    assert result["status"] == VERIFIED and "Data Analyst at Example Corp" in result["details"] and "not that it is genuine" in result["details"]


def test_missing_job_on_any_listed_portal_fails():
    url = "https://www.naukri.com/job-listings-1"
    assert scraper.check_portal_listing(url, page("", url=url, status=404))["status"] == FAILED


def test_main_content_is_preferred_over_the_rest_of_the_page():
    html = f"<body><aside>Similar jobs nearby</aside><div class='Job-Description-Box'>{JOB_TEXT}</div></body>"
    assert "Similar jobs" not in scraper.extract_main_text(html)


def test_a_page_that_is_not_a_job_ad_gets_no_prediction():
    text, result = scraper.extract_job_text(page("<p>" + "The river flows past the old town and its bridges. " * 20 + "</p>"))
    assert text == "" and result["status"] == NOT_CHECKED and "job advertisement" in result["details"]


def test_a_job_page_in_plain_html_is_read():
    text, result = scraper.extract_job_text(page(f"<p>{JOB_TEXT}</p>"))
    assert text and result["status"] == VERIFIED


@pytest.mark.parametrize("fetched", [
    None,
    page("", status=403),
    page("", status=429),
    page("", content_type="application/pdf"),
    page("<p>Just a moment... Checking your browser. Enable JavaScript and cookies to continue.</p>"),
    page("<p>Please solve this captcha</p>"),
    page("<p></p>", url="https://www.linkedin.com/jobs/view/1/"),
    page(structured_page()),
    page(f"<p>{JOB_TEXT}</p>"),
])
def test_browser_is_never_used_on_refusals_or_readable_pages(fetched):
    assert scraper.needs_rendering(fetched) is False


@pytest.mark.parametrize("html", ["<div id='root'></div>", "<p>You need to enable JavaScript to run this app.</p>"])
def test_browser_is_used_for_empty_pages(html):
    assert scraper.needs_rendering(page(html)) is True


def test_rendered_page_replaces_an_empty_one(monkeypatch):
    monkeypatch.setattr(browser, "render_page", lambda url: page(f"<p>{JOB_TEXT}</p>", url=url, rendered=True))
    result = scraper.render_if_needed(page("<div id='root'></div>"))
    assert result.rendered and result.hops
    assert "headless browser" in scraper.extract_job_text(result)[1]["details"]


@pytest.mark.parametrize("rendered", [None, page("", status=403, rendered=True)])
def test_failed_render_keeps_the_original_page(monkeypatch, rendered):
    original = page("<div id='root'></div>")
    monkeypatch.setattr(browser, "render_page", lambda url: rendered)
    assert scraper.render_if_needed(original) is original


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://169.254.169.254/latest", "file:///etc/passwd", "http://10.0.0.5/"])
def test_browser_never_requests_private_addresses(url):
    assert browser._is_allowed(url, {}) is False


@pytest.mark.parametrize("url,expected", [
    ("https://accenture-careers.xyz/1", "accenture"),
    ("https://infosys-hiring-india.com/a", "infosys"),
    ("https://accenture.com/careers", ""),
    ("https://careers-jobs.com/", ""),
])
def test_company_name_borrowed_in_a_domain(url, expected):
    assert employer_checker.name_inside_domain(url) == expected


def test_employer_comes_from_the_job_data():
    posting = scraper.parse_structured_posting(structured_page())
    employer = employer_checker.identify_employer(posting, page_url="https://jobs.other-board.com/1")
    assert employer["name"] == "Example Corp" and employer["domain"] == "examplecorp.com"


def test_unknown_job_board_is_not_mistaken_for_the_employer_site():
    posting = {"company": "Accenture", "company_url": ""}
    assert employer_checker.identify_employer(posting, page_url="https://bestjobsnow.com/1")["website"] == ""


def test_lookalike_site_is_compared_with_the_borrowed_name():
    employer = employer_checker.identify_employer(None, page_url="https://accenture-careers.xyz/1")
    assert employer["name"] == "accenture" and employer["domain"] == "accenture-careers.xyz"


def test_job_portal_name_is_never_used_as_the_employer():
    assert employer_checker.identify_employer(None, page_url="https://www.indeed.com/viewjob?jk=1", site_name="Indeed")["name"] == ""


@pytest.mark.parametrize("level,label,expected", [
    ("High", "Genuine", "Fake"),
    ("Medium", "Fake", "Fake"),
    ("Medium", "Genuine", "Not fake"),
    ("Low", "Genuine", "Not fake"),
    ("High", None, "Fake"),
    ("Not assessed", None, "Could not be assessed"),
])
def test_final_classification(level, label, expected):
    assert risk_engine.classify(level, label) == expected
