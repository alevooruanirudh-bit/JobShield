"""Tie an online job application form to a real company, where the evidence allows.

Anyone can make a Google Form, so a form proves nothing by itself. This module looks
for three things, from strongest to weakest:

  1. The company's own website links to this exact form.
  2. A website exists under the form owner's name and calls itself by that name.
  3. Google names an organisation account as the form's owner.

The website found here is passed to the usual employer checks (site live, domain age,
mail servers, public records), so a form gets the same employer checks as any job page.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

import config
from services import email_checker, net
from services.net import FetchResult
from services.result import NOT_CHECKED, VERIFIED, WARNING, make_result

# Endings tried when the ad gives no website, most common for Indian employers first.
GUESSED_ENDINGS = (".com", ".in", ".co.in", ".org", ".net")
# Pages of the company site searched for a link to the form.
PAGES_TO_SEARCH = ("/", "/careers", "/jobs")
URL_RE = re.compile(r"\b(?:https?://|www\.)[^\s<>\"')]+", re.I)


def _squash(text: str) -> str:
    """Lower-case letters and digits only, so 'Tech Vedhu' and 'TechVedhu' compare equal."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _not_employer_domain(domain: str) -> bool:
    return not domain or domain in config.JOB_BOARD_DOMAINS | config.SOCIAL_MEDIA_DOMAINS | config.FORM_HOST_DOMAINS


def _candidate_domains(posting: dict) -> list[tuple[str, str]]:
    """(domain, how it was found). Sites the ad names come before guesses from the owner's name."""
    found = []
    for url in URL_RE.findall(posting["description"]):
        found.append((net.registered_domain(url if "://" in url else f"https://{url}"), "named in the ad"))
    for email in email_checker.extract_emails(posting["description"]):
        domain = email_checker.domain_of(email)
        if domain not in email_checker.free_providers():
            found.append((net.registered_domain(domain), "from the email address in the ad"))
    owner = _squash(posting.get("form_owner", ""))
    if owner:
        found.extend((owner + ending, "guessed from the form owner's name") for ending in GUESSED_ENDINGS)
    unique, seen = [], set()
    for domain, how in found:
        if not _not_employer_domain(domain) and domain not in seen:
            seen.add(domain)
            unique.append((domain, how))
    return unique


def _site_name(fetched: FetchResult) -> str:
    """The page title, or the site's declared name if it has no title."""
    soup = BeautifulSoup(fetched.text, "html.parser")
    tag = soup.select_one('meta[property="og:site_name"]')
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    return title or ((tag.get("content") or "").strip() if tag else "")


def _fetch(url: str) -> FetchResult | None:
    try:
        fetched = net.run_with_timeout(net.safe_fetch, url)
    except Exception:  # Unreachable, blocked or slow: the site is simply not used.
        return None
    return fetched if fetched.status_code < 400 and "html" in fetched.content_type.lower() else None


def _form_codes(form_urls: list[str]) -> list[str]:
    """The parts of the form's addresses that a link to it would contain."""
    codes = []
    for url in form_urls:
        parts = urlsplit(url)
        if parts.hostname == "forms.gle":
            codes.append(parts.path.strip("/"))
        found = re.search(r"/forms/d/(?:e/)?([\w-]{20,})", parts.path)
        if found:
            codes.append(found.group(1))
    return [code for code in codes if code]


def find_owner_site(posting: dict | None, form_urls: list[str]) -> dict | None:
    """Find the website of the company behind a form, or None if none can be confirmed."""
    if not posting or posting.get("source") != "google_form":
        return None
    owner = _squash(posting.get("form_owner", ""))
    codes = _form_codes(form_urls)
    for domain, how in _candidate_domains(posting):
        home = _fetch(f"https://{domain}/")
        if home is None:
            continue
        name = _site_name(home)
        # A guessed address counts only if the site calls itself by the owner's name.
        if how.startswith("guessed") and owner not in _squash(name):
            continue
        origin = f"https://{urlsplit(home.final_url).hostname}"
        linking_page = ""
        for path in PAGES_TO_SEARCH:
            page = home if path == "/" else _fetch(origin + path)
            if page is not None and any(code in page.text for code in codes):
                linking_page = page.final_url
                break
        return {"website": origin + "/", "domain": net.registered_domain(origin), "site_name": name, "how": how, "links_to_form": linking_page}
    return None


def check_form_owner(posting: dict | None, site: dict | None, company_name: str = ""):
    """Report how far the form can be tied to a real company."""
    if not posting or posting.get("source") != "google_form":
        return make_result("form_owner", NOT_CHECKED, "The link is not an online application form.", {})
    owner = posting.get("form_owner", "")
    evidence = {"form_owner": owner, "site": site}
    ad_names_owner = bool(owner) and _squash(owner) in _squash(posting["description"])

    if not owner:
        return make_result("form_owner", WARNING, "Google does not name any organisation as the owner of this form, so it was likely made with a personal account and cannot be tied to a company.", evidence, "low")
    typed = _squash(company_name)
    if typed and typed not in _squash(owner) and _squash(owner) not in typed:
        return make_result("form_owner", WARNING, f"You entered the company \"{company_name}\", but Google says this form belongs to \"{owner}\". A form run by a different organisation from the one hiring is a common sign of impersonation.", evidence, "high")

    if site and site["links_to_form"]:
        return make_result("form_owner", VERIFIED, f"The website {site['domain']} links to this exact form ({site['links_to_form']}), and Google names \"{owner}\" as the form's owner. This ties the form to that company's site, but does not show the job itself is genuine.", evidence)
    parts = [f"Google names \"{owner}\" as the form's owner."]
    if site:
        parts.append(f"A website, {site['domain']} ({site['how']}), calls itself \"{site['site_name'][:80]}\", and the employer checks were run on it. That site's home and careers pages do not link to this form, so the form is not proven to come from it.")
    else:
        parts.append("No website could be found for that organisation, so the employer checks could not run.")
    if not ad_names_owner:
        parts.append(f"The ad itself never names \"{owner}\" as the employer, which genuine employers usually do.")
        return make_result("form_owner", WARNING, " ".join(parts), evidence, "low")
    return make_result("form_owner", NOT_CHECKED if not site else VERIFIED, " ".join(parts), evidence)
