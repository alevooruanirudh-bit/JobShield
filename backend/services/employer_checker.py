"""Checks on the employer behind a posting, rather than on the link to it.

A scammer can register a fake company on a real job portal, so a genuine portal
link proves nothing. These checks ask whether the employer itself looks real:

  - employer_profile:    what the portal's company page shows
  - employer_website:    whether the company has a working site of its own
  - employer_registry:   whether public records list a company of this name
  - employer_name_match: whether its site is the one those records give

The signals are heuristics. A real small company can look thin, and a careful
scammer can build a convincing profile, so none of this is proof either way.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, quote, urlsplit

import requests
from bs4 import BeautifulSoup

import config
from services import net
from services.result import FAILED, NOT_CHECKED, VERIFIED, WARNING, make_result

WIKIDATA_SEARCH = "https://www.wikidata.org/w/api.php?action=wbsearchentities&format=json&language=en&type=item&limit=5&search={}"
WIKIDATA_WEBSITES = "https://www.wikidata.org/w/api.php?action=wbgetclaims&format=json&property=P856&entity={}"
GLEIF_SEARCH = "https://api.gleif.org/api/v1/fuzzycompletions?field=entity.legalName&q={}"

# Words in a Wikidata description showing that the entry is a business, not a person or place.
COMPANY_WORDS = re.compile(r"\b(?:company|corporation|business|enterprise|firm|conglomerate|multinational|consultancy|manufacturer|bank|retailer|provider|organi[sz]ation|startup|group|subsidiary)\b", re.I)
LOCAL_BRANCH_SUFFIX = re.compile(r"\s+in\s+[a-z ]+$")
LEGAL_SUFFIX = re.compile(r"\b(?:private|pvt|limited|ltd|llp|llc|inc|incorporated|corp|corporation|co|company|plc|gmbh)\b")
# Words scammers attach to a borrowed company name when naming a fake recruitment site.
RECRUITING_WORDS = {"career", "careers", "job", "jobs", "hiring", "hire", "recruit", "recruiting", "recruitment", "vacancy", "vacancies", "hr"}
FILLER_WORDS = {"india", "global", "online", "official", "portal", "team", "apply", "www"}
NETWORK_ERRORS = (requests.RequestException, net.BlockedAddress, net.HostNotFound, net.LookupUnavailable, OSError, ValueError, KeyError)


def normalize_company_name(name: str) -> str:
    """Reduce 'Accenture in India' and 'Accenture Pvt. Ltd.' to 'accenture' for comparing."""
    lowered = LOCAL_BRANCH_SUFFIX.sub("", name.lower().strip())
    without_legal_words = LEGAL_SUFFIX.sub(" ", re.sub(r"[^\w\s]", " ", lowered))
    return " ".join(without_legal_words.split())


def _as_url(website: str) -> str:
    return website if re.match(r"https?://", website, re.I) else f"https://{website}"


def _is_own_website(domain: str) -> bool:
    return bool(domain) and domain not in config.JOB_BOARD_DOMAINS | config.SOCIAL_MEDIA_DOMAINS | config.FORM_HOST_DOMAINS


def _about_field(soup: BeautifulSoup, field: str) -> str:
    element = soup.select_one(f"[data-test-id=about-us__{field}] dd")
    return element.get_text(" ", strip=True) if element else ""


def parse_linkedin_company(page_html: str) -> dict | None:
    """Read LinkedIn's public company page, or return None if its details are absent."""
    soup = BeautifulSoup(page_html, "html.parser")
    title = soup.select_one(".top-card-layout__title")
    if title is None:
        return None

    # LinkedIn wraps the company's site in its own redirect link, with the real address in "url".
    link = soup.select_one("[data-test-id=about-us__website] a")
    href = link.get("href", "") if link else ""
    website = parse_qs(urlsplit(href).query).get("url", [""])[0] or href

    followers_text = soup.select_one(".top-card-layout__first-subline")
    followers = re.search(r"([\d,]+)\s+followers", followers_text.get_text(" ", strip=True)) if followers_text else None
    logo = soup.select_one(".top-card-layout__entity-image")
    about = soup.select_one("[data-test-id=about-us__description]")
    return {
        "name": title.get_text(" ", strip=True),
        "website": website,
        "size": _about_field(soup, "size"),
        "founded": _about_field(soup, "foundedOn"),
        "industry": _about_field(soup, "industry"),
        "followers": int(followers.group(1).replace(",", "")) if followers else None,
        # LinkedIn shows a stock picture for companies with no logo; only real logos have this path.
        "has_logo": bool(logo) and "company-logo" in (logo.get("data-delayed-url") or logo.get("src") or ""),
        "has_about": bool(about and about.get_text(strip=True)),
    }


def _read_linkedin_company(company_url: str) -> tuple[dict | None, str]:
    """Return (profile or None, reason it could not be read)."""
    if net.registered_domain(company_url) != "linkedin.com" or "/company/" not in urlsplit(company_url).path:
        return None, "The posting did not link to a LinkedIn company page."
    try:
        fetched = net.safe_fetch(company_url)
    except NETWORK_ERRORS:
        return None, "LinkedIn's company page could not be contacted."
    if fetched.status_code >= 400:
        return None, f"LinkedIn refused automated access to the company page (HTTP {fetched.status_code})."
    profile = parse_linkedin_company(fetched.text)
    return profile, "" if profile else "LinkedIn did not show the company details to an automated visitor."


def name_inside_domain(url: str) -> str:
    """Return 'accenture' from accenture-careers.xyz: a name borrowed for a recruitment site."""
    words = net.registered_domain(url).split(".")[0].split("-")
    brand = [word for word in words if word not in RECRUITING_WORDS and word not in FILLER_WORDS]
    return " ".join(brand) if brand and any(word in RECRUITING_WORDS for word in words) else ""


def _page_is_employers_site(page_url: str, name: str) -> bool:
    """A careers page is the employer's own site; an unknown job portal showing its ad is not."""
    domain = net.registered_domain(page_url) if page_url else ""
    if not _is_own_website(domain):
        return False
    words = normalize_company_name(name).split()
    return not words or words[0] in re.sub(r"[^a-z0-9]", "", domain.split(".")[0])


def identify_employer(posting: dict | None, company_name: str = "", company_website: str = "", page_url: str = "", site_name: str = "") -> dict:
    """Work out who the employer is, from the best source available.

    Details the user typed come first, then the job's own data. A site's own name
    counts only when the site is not a job portal, whose name is not the employer's.
    """
    on_employer_site = _is_own_website(net.registered_domain(page_url)) if page_url else False
    name = (
        company_name.strip() or (posting or {}).get("company", "")
        or (site_name if on_employer_site else "") or (name_inside_domain(page_url) if on_employer_site else "")
    )
    profile, problem = None, ""
    if posting and posting.get("company_url"):
        profile, problem = _read_linkedin_company(posting["company_url"])

    posted_website = (posting or {}).get("company_website", "")
    if not _is_own_website(net.registered_domain(posted_website) if posted_website else ""):
        posted_website = ""
    website = company_website.strip() or (profile or {}).get("website", "") or posted_website
    if not website and _page_is_employers_site(page_url, name):
        website = f"{urlsplit(page_url).scheme}://{urlsplit(page_url).netloc}/"
    website = _as_url(website) if website else ""
    return {
        "name": name,
        "website": website,
        "domain": net.registered_domain(website) if website else "",
        "profile": profile,
        "profile_problem": problem,
        # Only what a portal page showed can feed the model: a typed name says nothing about a logo.
        "signals": {"has_logo": profile["has_logo"], "has_profile": profile["has_about"]} if profile else None,
    }


def check_profile(employer: dict):
    profile = employer["profile"]
    if profile is None:
        return make_result("employer_profile", NOT_CHECKED, employer["profile_problem"] or "No job portal company page was available.", {"company": employer["name"]})

    facts = ", ".join(item for item in (profile["size"], f"founded {profile['founded']}" if profile["founded"] else "", profile["industry"]) if item)
    followers = profile["followers"]
    following = f"{followers:,} followers" if followers is not None else "follower count not shown"
    summary = f"{profile['name']} has a LinkedIn company page ({following}" + (f"; {facts}" if facts else "") + ")."

    missing = [label for label, present in (("a logo", profile["has_logo"]), ("an About section", profile["has_about"])) if not present]
    if followers is not None and followers < config.MIN_EMPLOYER_FOLLOWERS:
        return make_result("employer_profile", WARNING, f"{summary} Very few people follow this company, which is unusual for an established employer.", profile, "low")
    if missing:
        # No severity: the model already weighs a missing logo or About section, so no extra points.
        return make_result("employer_profile", WARNING, f"{summary} The page has no {' or '.join(item.split(' ', 1)[1] for item in missing)}.", profile)
    return make_result("employer_profile", VERIFIED, f"{summary} A company page can be created by anyone.", profile)


def check_website(employer: dict):
    if not employer["website"]:
        if employer["profile"] is not None:
            return make_result("employer_website", WARNING, "The company page lists no website, which is unusual for an established employer.", {}, "medium")
        return make_result("employer_website", NOT_CHECKED, "No company website was available to check.", {})

    website, domain = employer["website"], employer["domain"]
    evidence = {"website": website, "domain": domain}
    if not _is_own_website(domain):
        return make_result("employer_website", WARNING, f"The company's listed website is on {domain or 'an invalid address'}, not a site of its own.", evidence, "medium")
    try:
        status = net.safe_fetch(website).status_code
    except net.HostNotFound:
        return make_result("employer_website", FAILED, f"The company's website ({domain}) does not exist.", evidence, "medium")
    except NETWORK_ERRORS:
        return make_result("employer_website", NOT_CHECKED, f"The company's website ({domain}) could not be reached in time.", evidence)
    evidence["status"] = status
    if status < 400:
        return make_result("employer_website", VERIFIED, f"The company's website ({domain}) is online. This does not show who runs it.", evidence)
    if status in (401, 403, 429, 503, 999):
        return make_result("employer_website", NOT_CHECKED, f"The company's website ({domain}) refused automated access (HTTP {status}).", evidence)
    return make_result("employer_website", FAILED, f"The company's website ({domain}) responded with an error (HTTP {status}).", evidence, "low")


def _fetch_json(url: str) -> dict:
    return requests.compat.json.loads(net.safe_fetch(url).text)


def _wikidata_record(name: str) -> dict | None:
    """Find a company with exactly this name on Wikidata, with its official websites."""
    wanted = normalize_company_name(name)
    for item in _fetch_json(WIKIDATA_SEARCH.format(quote(wanted))).get("search", []):
        # "match" holds the alternate name that was found, such as Cognizant for Cognizant Technology Solutions.
        names = (item.get("label", ""), item.get("match", {}).get("text", ""))
        if wanted in map(normalize_company_name, names) and COMPANY_WORDS.search(item.get("description", "")):
            claims = _fetch_json(WIKIDATA_WEBSITES.format(item["id"])).get("claims", {}).get("P856", [])
            websites = [claim["mainsnak"]["datavalue"]["value"] for claim in claims if "datavalue" in claim["mainsnak"]]
            return {"source": "Wikidata", "name": item["label"], "description": item.get("description", ""), "websites": websites}
    return None


def _gleif_record(name: str) -> dict | None:
    """Find a legal entity with this name in the public GLEIF register."""
    wanted = normalize_company_name(name)
    for item in _fetch_json(GLEIF_SEARCH.format(quote(wanted))).get("data", []):
        legal_name = item["attributes"]["value"]
        if normalize_company_name(legal_name) == wanted:
            return {"source": "GLEIF", "name": legal_name, "description": "registered legal entity", "websites": []}
    return None


def check_registry(employer: dict) -> tuple[dict, dict | None]:
    """Return (result, public record or None). Absence never counts against the employer."""
    name = employer["name"]
    if not normalize_company_name(name):
        return make_result("employer_registry", NOT_CHECKED, "No company name was available to look up.", {}), None
    try:
        record = _wikidata_record(name) or _gleif_record(name)
    except NETWORK_ERRORS:
        return make_result("employer_registry", NOT_CHECKED, "The public company records could not be reached.", {"company": name}), None
    if record is None:
        return make_result("employer_registry", NOT_CHECKED, f"\"{name}\" was not found under that exact name in Wikidata or GLEIF. Many real companies are not listed, or use a longer legal name, so this does not count against it.", {"company": name}), None
    return make_result("employer_registry", VERIFIED, f"{record['source']} lists {record['name']} ({record['description']}). A scammer can still borrow a real company's name.", record), record


def check_name_match(employer: dict, record: dict | None):
    """Catch a posting that uses a known company's name with a different company's website."""
    if record is None or not record["websites"]:
        return make_result("employer_name_match", NOT_CHECKED, "No official website was available in public records to compare with.", {})
    if not _is_own_website(employer["domain"]):
        return make_result("employer_name_match", NOT_CHECKED, "The posting gave no company website to compare with.", {})

    official = sorted({net.registered_domain(website) for website in record["websites"]} - {""})
    evidence = {"listed_website": employer["domain"], "official_websites": official}
    # Comparing the part before the ending accepts regional sites such as accenture.in.
    if employer["domain"].split(".")[0] in {domain.split(".")[0] for domain in official}:
        return make_result("employer_name_match", VERIFIED, f"The company's website matches the official site in {record['source']}.", evidence)
    return make_result(
        "employer_name_match", WARNING,
        f"This posting uses the name {record['name']}, whose official website is {', '.join(official)}, but it points to {employer['domain']}. This can indicate impersonation.",
        evidence, "high",
    )
