"""Turn any fetched page into job details, and detect when a site blocks automation.

No site gets a special path to being read. In order, the reader tries:
  1. the schema.org JobPosting data that job sites publish for search engines;
  2. the page's main content area;
  3. all of the page's visible text.

LinkedIn is the one exception, because its public pages have their own known layout.
A page that does not read like a job ad is never handed to the model.
"""

from __future__ import annotations

import html
import json
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

import config
from services import browser, net
from services.net import FetchResult
from services.result import FAILED, NOT_CHECKED, VERIFIED, WARNING, make_result

BLOCK_STATUS_CODES = {401, 403, 429, 451, 503, 999}
# Bot checks and login walls. A site showing one has refused access, so it is left alone.
ACCESS_WALL_PHRASES = re.compile(
    r"captcha|are you a robot|verify you are human|unusual traffic|access denied|"
    r"just a moment|sign in to continue|log in to continue|authwall|checking your browser",
    re.I,
)
BLOCK_PHRASES = re.compile(f"{ACCESS_WALL_PHRASES.pattern}|enable javascript", re.I)
JOB_AD_TERMS = re.compile(
    r"\b(job|jobs|role|position|vacancy|vacancies|hiring|candidates?|applicants?|apply|responsibilities|requirements|"
    r"qualifications?|experience|skills|salary|stipend|ctc|full[- ]time|part[- ]time|internship|work from home|employer)\b",
    re.I,
)
# Where sites usually put the ad itself, most specific first.
MAIN_CONTENT_SELECTORS = (
    '[class*="job-description" i]', '[id*="job-description" i]', '[class*="jobdescription" i]', '[id*="jobdescription" i]',
    '[class*="job-details" i]', '[id*="job-details" i]', "article", "main", '[role="main"]',
)
PASTE_INSTEAD = "Please paste the job description into the text box instead."


def _not_checked(reason: str, evidence: dict | None = None):
    return make_result("page_scrape", NOT_CHECKED, f"{reason} {PASTE_INSTEAD}", evidence or {})


def _page_soup(page_html: str) -> BeautifulSoup:
    soup = BeautifulSoup(page_html, "html.parser")
    for element in soup(["script", "style", "noscript", "nav", "header", "footer", "form", "svg"]):
        element.decompose()
    return soup


def _clean_spaces(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def extract_visible_text(page_html: str) -> str:
    return _clean_spaces(_page_soup(page_html).get_text(" "))


def extract_main_text(page_html: str) -> str:
    """Prefer the page's main content, so menus and 'similar jobs' lists do not sway the model."""
    soup = _page_soup(page_html)
    for selector in MAIN_CONTENT_SELECTORS:
        for element in soup.select(selector):
            text = _clean_spaces(element.get_text(" "))
            # A box holding only one part of the ad (say, the duties) is skipped for the whole page.
            if len(text) >= config.MIN_SCRAPED_CHARS and looks_like_job_ad(text):
                return text
    return _clean_spaces(soup.get_text(" "))


def looks_like_job_ad(text: str) -> bool:
    """A home page or news article has few of these terms; an advertisement has many."""
    return len({match.lower() for match in JOB_AD_TERMS.findall(text)}) >= config.MIN_JOB_AD_TERMS


def _is_linkedin_job_url(url: str) -> bool:
    return net.registered_domain(url) == "linkedin.com" and "/jobs/view/" in urlsplit(url).path


def _selected_text(soup: BeautifulSoup, selector: str) -> str:
    element = soup.select_one(selector)
    return element.get_text(" ", strip=True) if element else ""


def _company_link(soup: BeautifulSoup) -> str:
    link = soup.select_one(".topcard__org-name-link")
    return link.get("href", "").split("?")[0] if link else ""


def parse_linkedin_posting(page_html: str) -> dict | None:
    """Read the job details from LinkedIn's public job page, or None if they are absent.

    These CSS classes are LinkedIn's own and can change without notice. If they do,
    this returns None and the app falls back to reading all the visible page text.
    """
    soup = BeautifulSoup(page_html, "html.parser")
    posting = {
        "title": _selected_text(soup, ".top-card-layout__title"),
        "company": _selected_text(soup, ".topcard__org-name-link"),
        "location": _selected_text(soup, ".topcard__flavor--bullet"),
        "posted": _selected_text(soup, ".posted-time-ago__text"),
        "applicants": _selected_text(soup, ".num-applicants__caption"),
        "description": _selected_text(soup, ".show-more-less-html__markup"),
        "company_url": _company_link(soup),
    }
    return posting if posting["title"] and posting["description"] else None


def _json_ld_nodes(value):
    """Walk a JSON-LD block, which may be one object, a list, or a nested @graph."""
    if isinstance(value, list):
        for item in value:
            yield from _json_ld_nodes(item)
    elif isinstance(value, dict):
        yield value
        yield from _json_ld_nodes(value.get("@graph"))


def _is_job_posting(node: dict) -> bool:
    kind = node.get("@type")
    return "JobPosting" in (kind if isinstance(kind, list) else [kind])


def _first(value):
    return value[0] if isinstance(value, list) and value else value


def _job_location(node: dict) -> str:
    place = _first(node.get("jobLocation"))
    address = place.get("address") if isinstance(place, dict) else None
    if isinstance(address, dict):
        parts = (address.get("addressLocality"), address.get("addressRegion"), address.get("addressCountry"))
        return ", ".join(part for part in parts if isinstance(part, str))
    return "Remote" if node.get("jobLocationType") == "TELECOMMUTE" else ""


# schema.org JobPosting fields that hold parts of the ad's text. Sites split the ad
# across them, so all are read and joined in this order.
TEXT_FIELDS = (
    "description", "responsibilities", "qualifications", "skills", "experienceRequirements",
    "educationRequirements", "incentives", "incentiveCompensation", "jobBenefits",
)


def _html_to_text(value) -> str:
    return _clean_spaces(BeautifulSoup(str(value or ""), "html.parser").get_text(" "))


def _posting_from_node(node: dict) -> dict | None:
    """Turn one JobPosting record (from JSON-LD or microdata) into the app's posting format."""
    parts = [_html_to_text(node.get(field)) for field in TEXT_FIELDS if isinstance(node.get(field), str)]
    description = "\n\n".join(part for part in parts if part)
    organization = _first(node.get("hiringOrganization"))
    company = organization if isinstance(organization, dict) else {"name": organization}
    website = _first(company.get("sameAs")) or company.get("url") or ""
    title, name = node.get("title"), company.get("name")
    if not (isinstance(title, str) and title.strip() and description):
        return None
    return {
        # Some sites escape these twice, which would show "R&amp;D" to the user.
        "title": html.unescape(title).strip(),
        "company": html.unescape(name).strip() if isinstance(name, str) else "",
        "location": _job_location(node),
        "posted": node["datePosted"] if isinstance(node.get("datePosted"), str) else "",
        "applicants": "",
        "description": description,
        "company_url": "",
        "company_website": website if isinstance(website, str) else "",
    }


def _microdata_value(element):
    """Read one microdata property: a nested item becomes a dict, anything else a string."""
    if element.has_attr("itemscope") or element.has_attr("itemtype"):
        return _microdata_item(element)
    for attribute in ("content", "datetime", "href", "src"):
        if element.has_attr(attribute):
            return element[attribute]
    return element.decode_contents()  # Kept as HTML, so paragraphs and lists stay separate.


def _microdata_item(scope) -> dict:
    """Collect the properties that belong to this item and not to an item nested inside it."""
    item = {}
    for element in scope.find_all(attrs={"itemprop": True}):
        owner = element.find_parent(lambda tag: tag.has_attr("itemscope") or tag.has_attr("itemtype"))
        if owner is scope:
            item.setdefault(element["itemprop"], _microdata_value(element))
    return item


def parse_structured_posting(page_source: str) -> dict | None:
    """Read schema.org JobPosting data, the standard format job sites publish for search engines.

    The standard has two spellings: a JSON-LD script block, or "microdata" attributes
    (itemprop="title" and so on) on the page's own tags. Both are read.
    """
    soup = BeautifulSoup(page_source, "html.parser")
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or "", strict=False)
        except ValueError:
            continue
        for node in _json_ld_nodes(data):
            if _is_job_posting(node) and (posting := _posting_from_node(node)):
                return posting
    for scope in soup.select('[itemtype*="schema.org/JobPosting" i]'):
        if posting := _posting_from_node(_microdata_item(scope)):
            return posting
    return None


def _is_google_form(url: str) -> bool:
    parts = urlsplit(url)
    return parts.hostname == "docs.google.com" and parts.path.startswith("/forms/")


def _google_form_data(page_html: str):
    """The form's title, description and questions, which Google puts in the page as a data block.

    The layout of this block is Google's own and is not documented, so every step is
    checked and None is returned if it ever changes. The Open Graph tags are then used.
    """
    found = re.search(r"FB_PUBLIC_LOAD_DATA_\s*=\s*(.*?);\s*</script>", page_html, re.S)
    try:
        form = json.loads(found.group(1))[1]
        description, items, title = form[0], form[1] or [], form[8]
        questions = [" - ".join(part for part in (item[1], item[2]) if isinstance(part, str) and part.strip()) for item in items if isinstance(item, list) and len(item) > 2]
    except (AttributeError, ValueError, TypeError, IndexError, KeyError):
        return None
    if not isinstance(title, str) or not isinstance(description, str):
        return None
    return title, description, [question for question in questions if question]


def parse_google_form(page_html: str) -> dict | None:
    """Read a Google Forms job application form. Anyone can make one, so it proves nothing by itself."""
    soup = BeautifulSoup(page_html, "html.parser")
    data = _google_form_data(page_html)
    if data is None:
        title_tag, description_tag = soup.select_one('meta[property="og:title"]'), soup.select_one('meta[property="og:description"]')
        data = ((title_tag.get("content") if title_tag else "") or "", (description_tag.get("content") if description_tag else "") or "", [])
    title, description, questions = data
    if not title.strip() or not description.strip():
        return None
    # Google shows this line on forms made inside an organisation's Google Workspace account.
    owner = re.search(r"This form was created inside (?:of )?(.+?)\.", soup.get_text(" "))
    text = description.strip()
    if questions:
        text += "\n\nApplication form questions:\n" + "\n".join(questions)
    return {
        "title": _clean_spaces(title), "company": _clean_spaces(owner.group(1)) if owner else "",
        "location": "", "posted": "", "applicants": "", "description": text,
        "company_url": "", "company_website": "", "source": "google_form", "questions": questions,
        "form_owner": _clean_spaces(owner.group(1)) if owner else "",
    }


# Form questions that no genuine application needs: secret codes and proof of payment.
FORM_SECRET_QUESTIONS = re.compile(r"\b(otp|one[\s-]time\s+password|password|cvv|atm\s+pin|upi\s+pin|card\s+number)\b", re.I)
FORM_PAYMENT_QUESTIONS = re.compile(r"\b(transaction|utr|payment|paid|fees?|receipt|upi\s+id|amount)\b", re.I)
# Details an employer needs only after an offer, not on a first form.
FORM_DOCUMENT_QUESTIONS = re.compile(r"\b(aadhaa?r|pan(\s+card|\s+number)?|passport|bank|ifsc|account\s+number|voter\s+id)\b", re.I)


def check_application_form(posting: dict | None):
    """Look at the questions an online application form asks the applicant."""
    if not posting or posting.get("source") != "google_form":
        return make_result("application_form", NOT_CHECKED, "The link is not an online application form.", {})
    owner = posting["form_owner"]
    made_by = (f"Google says the form belongs to the organisation account \"{owner}\". This does not prove that organisation is the employer."
               if owner else "Google does not name an organisation for this form, so it may have been made with a personal account.")
    flagged = []
    for question in posting["questions"]:
        for severity, pattern, kind in (("high", FORM_SECRET_QUESTIONS, "a password or secret code"), ("high", FORM_PAYMENT_QUESTIONS, "a payment"),
                                         ("medium", FORM_DOCUMENT_QUESTIONS, "identity or bank details")):
            if pattern.search(question):
                flagged.append({"question": question, "asks_for": kind, "severity": severity})
                break
    evidence = {"questions": posting["questions"], "form_owner": owner, "flagged": flagged}
    if not posting["questions"]:
        return make_result("application_form", NOT_CHECKED, f"The form's questions could not be read. {made_by}", evidence)
    if not flagged:
        return make_result("application_form", VERIFIED, f"The form's {len(posting['questions'])} questions ask only for ordinary application details. {made_by}", evidence)
    asked = "; ".join(f"\"{item['question']}\" ({item['asks_for']})" for item in flagged)
    severity = "high" if any(item["severity"] == "high" for item in flagged) else "medium"
    return make_result("application_form", WARNING, f"The application form asks for {asked}. A genuine employer does not need this on a first form. {made_by}", evidence, severity)


def read_site_name(fetched: FetchResult | None) -> str:
    """Return the name a website gives itself, or "" if it gives none."""
    if fetched is None or fetched.status_code >= 400:
        return ""
    tag = BeautifulSoup(fetched.text, "html.parser").select_one('meta[property="og:site_name"]')
    return (tag.get("content") or "").strip() if tag else ""


def read_posting(url: str, fetched: FetchResult | None) -> dict | None:
    """Return the job details if this page publishes them in a form that can be read exactly."""
    if fetched is None or fetched.status_code >= 400:
        return None
    if _is_linkedin_job_url(fetched.final_url):
        return parse_linkedin_posting(fetched.text)
    if _is_google_form(fetched.final_url):
        return parse_google_form(fetched.text)
    return parse_structured_posting(fetched.text)


def needs_rendering(fetched: FetchResult | None) -> bool:
    """True when a page loaded normally but has no readable job yet. Refusals never qualify."""
    if fetched is None or fetched.status_code >= 400 or "html" not in fetched.content_type.lower():
        return False
    if net.registered_domain(fetched.final_url) in config.NO_RENDER_DOMAINS or read_posting(fetched.final_url, fetched):
        return False
    text = extract_visible_text(fetched.text)
    if len(text) < 1_500 and ACCESS_WALL_PHRASES.search(text):
        return False
    return len(text) < config.MIN_READABLE_CHARS or not looks_like_job_ad(text)


def render_if_needed(fetched: FetchResult | None) -> FetchResult | None:
    """Use a headless browser for an empty page, keeping the original if that adds nothing."""
    if not needs_rendering(fetched):
        return fetched
    rendered = browser.render_page(fetched.final_url)
    if rendered is None or rendered.status_code >= 400:
        return fetched
    rendered.hops = fetched.hops
    return rendered if len(extract_visible_text(rendered.text)) > len(extract_visible_text(fetched.text)) else fetched


def _site_label(url: str) -> str:
    if _is_google_form(url):
        return "Google Forms"
    return "LinkedIn" if net.registered_domain(url) == "linkedin.com" else net.registered_domain(url)


def check_portal_listing(url: str, fetched: FetchResult | None):
    """Report whether the page shows this job. Being listed does not make it genuine."""
    def not_checked(reason: str, evidence: dict | None = None):
        return make_result("portal_listing", NOT_CHECKED, reason, evidence or {})

    site = _site_label(url)
    on_portal = net.registered_domain(url) in config.JOB_BOARD_DOMAINS
    if fetched is None:
        return not_checked(f"{site} could not be contacted." if site else "The page could not be contacted.")

    evidence = {"status": fetched.status_code}
    if fetched.status_code in (404, 410) and on_portal:
        # No severity: the link check already adds risk points for a missing page.
        return make_result(
            "portal_listing", FAILED,
            f"{site} has no job at this link (HTTP {fetched.status_code}). The job may have been removed, or the link may be wrong or made up.",
            evidence,
        )
    if fetched.status_code >= 400:
        return not_checked(f"{site} refused automated access (HTTP {fetched.status_code}), so the job could not be looked up." if on_portal else f"The page returned HTTP {fetched.status_code}.", evidence)

    posting = read_posting(url, fetched)
    if posting is None:
        if looks_like_job_ad(extract_main_text(fetched.text)):
            return not_checked("The job page was read, but it does not name the company in a standard format. Adding the company name and website lets the employer checks run.", evidence)
        if on_portal:
            return not_checked(f"{site} did not show the job details to an automated visitor. {PASTE_INSTEAD} Adding the company name and website lets the employer checks run.", evidence)
        return not_checked("This page does not publish its job details in a standard format.", evidence)

    company = f" at {posting['company']}" if posting["company"] else ""
    extras = ", ".join(value for value in (posting["location"], posting["posted"], posting["applicants"]) if value)
    summary = f"{posting['title']}{company}" + (f" ({extras})" if extras else "")
    if posting.get("source") == "google_form":
        details = f"This Google Form advertises: {summary}. Anyone can create a Google Form, so this shows only what the form says."
    else:
        details = f"{site} lists this job: {summary}. This shows the posting exists on {site}, not that it is genuine."
    return make_result("portal_listing", VERIFIED, details, {**evidence, **{k: v for k, v in posting.items() if k != "description"}})


def extract_job_text(fetched: FetchResult | None):
    """Return (page text or "", result)."""
    if fetched is None:
        return "", _not_checked("The page could not be fetched.")

    evidence = {"final_url": fetched.final_url, "status": fetched.status_code, "opened_in_browser": fetched.rendered}
    how = " after running the page in a headless browser" if fetched.rendered else ""
    if fetched.status_code in BLOCK_STATUS_CODES:
        return "", _not_checked(f"The site blocked automated access (HTTP {fetched.status_code}).", evidence)
    if fetched.status_code >= 400:
        return "", _not_checked(f"The page returned HTTP {fetched.status_code}.", evidence)
    if "html" not in fetched.content_type.lower():
        return "", _not_checked("The link does not point to a web page.", evidence)

    # Exact job details leave out the menus and "similar jobs" links.
    posting = read_posting(fetched.final_url, fetched)
    if posting:
        description = posting["description"]
        # Some sites put only a one-line search-engine summary in the job data. Then the
        # ad on the page itself is the real description, and that is what gets checked.
        page_text = extract_main_text(fetched.text)
        if len(description) < config.MIN_READABLE_CHARS and len(page_text) > len(description) and looks_like_job_ad(page_text):
            description = page_text
        text = f"{posting['title']}\n{posting['company']}, {posting['location']}\n\n{description}"
        return text, make_result("page_scrape", VERIFIED, f"Job details read from {_site_label(fetched.final_url)}{how} ({len(text)} characters).", {**evidence, "characters": len(text)})

    text = extract_main_text(fetched.text)
    # Only short pages count as blocked: long job ads can mention these words.
    if len(text) < 1_500 and BLOCK_PHRASES.search(text):
        return "", _not_checked("The site showed a login or bot-check page.", evidence)
    if len(text) < config.MIN_SCRAPED_CHARS:
        return "", _not_checked("Too little text was found on the page.", evidence)
    if not looks_like_job_ad(text):
        return "", _not_checked("The page was read, but it does not look like a job advertisement.", evidence)
    return text, make_result("page_scrape", VERIFIED, f"Page text retrieved{how} ({len(text)} characters).", {**evidence, "characters": len(text)})
