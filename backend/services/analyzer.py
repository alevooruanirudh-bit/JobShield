"""Run the full analysis of one job posting, across four layers.

  1. Job ad wording:      the machine learning model
  2. Employer:            is the company itself real, whichever portal it posted on?
  3. Consistency:         do its name, website, email and listing agree?
  4. Scam behaviour:      fees, private chats, requests for documents

Slow network groups run at the same time, so a request takes about as long as
its slowest group instead of the sum of all of them.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import config
from services import domain_checker, email_checker, employer_checker, form_checker, ml_predictor, net, risk_engine, scraper, text_rules, url_checker
from services.result import NOT_CHECKED, make_result

URL_CHECK_NAMES = ("url_format", *url_checker.STATIC_CHECKS, *url_checker.NETWORK_CHECKS)
NO_URL = "No URL was provided."


def _company_domain(url: str | None, text: str) -> str:
    """Prefer the URL's domain; otherwise use a non-free recruiter email domain.

    A job site's or form builder's domain says nothing about the employer, so it is never used.
    """
    if url and net.registered_domain(url) not in config.JOB_BOARD_DOMAINS | config.FORM_HOST_DOMAINS:
        return net.registered_domain(url)
    for email in email_checker.extract_emails(text):
        domain = email_checker.domain_of(email)
        if domain not in email_checker.free_providers() and domain not in email_checker.disposable_domains():
            return net.registered_domain(domain)
    return ""


def analyze(description: str | None, url: str | None, company_name: str = "", company_website: str = "") -> dict:
    description = (description or "").strip()
    page_text, posting, fetched = "", None, None

    if url:
        url_results, fetched = url_checker.check_url(url)
        fetched = scraper.render_if_needed(fetched)
        page_text, scrape_result = scraper.extract_job_text(fetched)
        listing_result = scraper.check_portal_listing(url, fetched)
        posting = scraper.read_posting(url, fetched)
    else:
        url_results = [make_result(name, NOT_CHECKED, NO_URL, {}) for name in URL_CHECK_NAMES]
        scrape_result = make_result("page_scrape", NOT_CHECKED, NO_URL, {})
        listing_result = make_result("portal_listing", NOT_CHECKED, NO_URL, {})

    # Text the user pasted takes priority; a scraped page is the fallback.
    text = description or page_text
    text_source = "description" if description else ("scraped_page" if page_text else "none")

    # A page that loaded but held no job, such as a 404, tells us nothing about the employer.
    # A form names no website, so the owner's own site is looked for and used as the employer's.
    owner_site = form_checker.find_owner_site(posting, [url or "", fetched.final_url if fetched else ""]) if not company_website else None
    if owner_site:
        posting = {**posting, "company_website": owner_site["website"]}
    form_owner_result = form_checker.check_form_owner(posting, owner_site, company_name)

    page_url = (fetched.final_url if fetched else (url or "")) if (page_text or fetched is None) else ""
    employer = employer_checker.identify_employer(posting, company_name, company_website, page_url, scraper.read_site_name(fetched))
    employer_url = employer["website"] or url
    domain_to_check = employer["domain"] if employer_checker._is_own_website(employer["domain"]) else _company_domain(url, text)

    with ThreadPoolExecutor(max_workers=4) as pool:
        domain_future = pool.submit(domain_checker.check_domain, domain_to_check, employer_url)
        email_future = pool.submit(email_checker.check_emails, text, employer_url)
        website_future = pool.submit(employer_checker.check_website, employer)
        registry_future = pool.submit(employer_checker.check_registry, employer)
        domain_results, email_results = domain_future.result(), email_future.result()
        website_result = website_future.result()
        registry_result, registry_record = registry_future.result()

    employer_results = [employer_checker.check_profile(employer), website_result, registry_result, employer_checker.check_name_match(employer, registry_record)]
    rule_results = [*text_rules.run_text_rules(text), scraper.check_application_form(posting)]
    prediction = ml_predictor.predict(text, employer["signals"]) if text else {"available": False, "reason": "No job text was available."}

    checks = [*url_results, scrape_result, listing_result, form_owner_result, *employer_results, *domain_results, *email_results, *rule_results]
    if not prediction["available"]:
        checks.append(make_result("ml_prediction", NOT_CHECKED, prediction["reason"], {}))

    return {
        "url": url or None,
        "text_source": text_source,
        "analyzed_text": text,
        "prediction": prediction,
        "checks": checks,
        "risk": risk_engine.assess(prediction, checks),
    }
