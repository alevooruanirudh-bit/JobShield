"""Reading LinkedIn job pages. The page below is a small imitation using LinkedIn's CSS classes."""

import pytest

from services import analyzer, scraper
from services.net import FetchResult
from services.result import FAILED, NOT_CHECKED, VERIFIED

JOB_URL = "https://www.linkedin.com/jobs/view/1111111111/"
PAGE = """
<html><body>
<nav>Join now Sign in</nav>
<h1 class="top-card-layout__title">Data Analyst</h1>
<a class="topcard__org-name-link">Example Corp</a>
<span class="topcard__flavor--bullet">Pune, India</span>
<span class="posted-time-ago__text">2 days ago</span>
<figcaption class="num-applicants__caption">40 applicants</figcaption>
<div class="show-more-less-html__markup">Analyse sales data using SQL and build reports for the finance team.</div>
<section>Similar jobs: Music Librarian jobs</section>
</body></html>
"""


def page(status=200, text=PAGE, url=JOB_URL):
    return FetchResult(final_url=url, status_code=status, content_type="text/html", text=text, hops=[{"url": url, "status": status}])


def test_unstop_link_is_a_portal_that_asks_for_pasted_text():
    url = "https://unstop.com/jobs/data-analyst-example-1"
    result = scraper.check_portal_listing(url, page(url=url, text="<html><body><app-root></app-root></body></html>"))
    assert result["status"] == NOT_CHECKED and "paste" in result["details"]


def test_only_the_job_details_are_kept():
    text, result = scraper.extract_job_text(page())
    assert result["status"] == VERIFIED
    assert "Data Analyst" in text and "Example Corp" in text and "SQL" in text
    assert "Join now" not in text and "Similar jobs" not in text


def test_listed_job_is_verified_without_claiming_it_is_genuine():
    result = scraper.check_portal_listing(JOB_URL, page())
    assert result["status"] == VERIFIED
    assert "Data Analyst at Example Corp" in result["details"]
    assert "not that it is genuine" in result["details"]
    assert result["evidence"]["applicants"] == "40 applicants"


@pytest.mark.parametrize("status", [404, 410])
def test_missing_job_fails_without_adding_extra_risk_points(status):
    result = scraper.check_portal_listing(JOB_URL, page(status=status))
    assert result["status"] == FAILED
    assert "severity" not in result["evidence"]


@pytest.mark.parametrize("status", [403, 429, 999])
def test_blocked_request_is_not_checked(status):
    assert scraper.check_portal_listing(JOB_URL, page(status=status))["status"] == NOT_CHECKED


def test_login_wall_is_not_checked():
    wall = page(text="<html><body><p>Sign in to continue</p></body></html>")
    assert scraper.check_portal_listing(JOB_URL, wall)["status"] == NOT_CHECKED


def test_failed_fetch_is_not_checked():
    assert scraper.check_portal_listing(JOB_URL, None)["status"] == NOT_CHECKED


@pytest.mark.parametrize("url", ["https://www.example.com/jobs/view/1", "https://www.linkedin.com/company/example"])
def test_other_links_are_not_checked(url):
    assert scraper.check_portal_listing(url, page(url=url))["status"] == NOT_CHECKED


def test_changed_page_layout_falls_back_to_visible_text():
    long_page = "<html><body><p>" + "Plain job text about the role and the skills required. " * 20 + "</p></body></html>"
    text, result = scraper.extract_job_text(page(text=long_page))
    assert result["status"] == VERIFIED and "Plain job text" in text


def test_job_site_domain_is_not_treated_as_the_employer():
    assert analyzer._company_domain(JOB_URL, "No contact details here.") == ""
    assert analyzer._company_domain(JOB_URL, "Write to hr@examplecorp.com") == "examplecorp.com"
    assert analyzer._company_domain("https://careers.examplecorp.com/1", "") == "examplecorp.com"
