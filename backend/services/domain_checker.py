"""Domain signals: WHOIS age, MX records, and optional reputation lookups.

This is NOT a full reputation service. It reports only the few signals listed
here, and a clean result does not mean the domain is trustworthy.
"""

from __future__ import annotations

from datetime import datetime, timezone

import requests
import whois

import config
from services import net
from services.result import FAILED, NOT_CHECKED, VERIFIED, WARNING, make_result


def _earliest_date(value):
    """WHOIS may return one date, a list of dates, or text. Return the earliest date."""
    dates = value if isinstance(value, list) else [value]
    parsed = [d for d in dates if isinstance(d, datetime)]
    if not parsed:
        return None
    return min(d if d.tzinfo else d.replace(tzinfo=timezone.utc) for d in parsed)


def _lookup_whois(domain):
    return whois.whois(domain, quiet=True)


def check_domain_age(domain: str):
    try:
        record = net.run_with_timeout(_lookup_whois, domain)
    except Exception as error:  # WHOIS libraries raise many unrelated types; each means "no answer".
        return make_result("domain_age", NOT_CHECKED, "WHOIS information could not be retrieved.", {"domain": domain, "reason": type(error).__name__})

    created = _earliest_date(record.get("creation_date"))
    if created is None:
        return make_result("domain_age", NOT_CHECKED, "WHOIS did not provide a registration date.", {"domain": domain})

    age_days = (datetime.now(timezone.utc) - created).days
    evidence = {"domain": domain, "created": created.date().isoformat(), "age_days": age_days}
    if age_days < config.NEW_DOMAIN_DAYS:
        return make_result("domain_age", WARNING, f"The domain was registered only {age_days} days ago.", evidence, "medium")
    return make_result("domain_age", VERIFIED, f"The domain has been registered for {age_days} days. Age alone does not show legitimacy.", evidence)


def check_mx(domain: str):
    try:
        records = net.mx_records(domain)
    except net.HostNotFound:
        return make_result("domain_mx", FAILED, f"{domain} does not exist in DNS.", {"domain": domain}, "medium")
    except net.LookupUnavailable as error:
        return make_result("domain_mx", NOT_CHECKED, "The MX lookup could not be completed.", {"reason": str(error)})
    if records:
        return make_result("domain_mx", VERIFIED, f"{domain} has mail servers configured.", {"domain": domain, "mx": records[:5]})
    return make_result("domain_mx", WARNING, f"{domain} has no mail servers, which is unusual for an employer.", {"domain": domain}, "low")


def check_safe_browsing(url: str):
    """Query Google Safe Browsing if a key is configured."""
    if not config.GOOGLE_SAFE_BROWSING_API_KEY:
        return make_result("safe_browsing", NOT_CHECKED, "No Google Safe Browsing key is configured.", {})
    body = {
        "client": {"clientId": "jobshield-ai", "clientVersion": "1.0"},
        "threatInfo": {
            "threatTypes": ["MALWARE", "SOCIAL_ENGINEERING", "UNWANTED_SOFTWARE"],
            "platformTypes": ["ANY_PLATFORM"],
            "threatEntryTypes": ["URL"],
            "threatEntries": [{"url": url}],
        },
    }
    try:
        response = requests.post(
            "https://safebrowsing.googleapis.com/v4/threatMatches:find",
            params={"key": config.GOOGLE_SAFE_BROWSING_API_KEY}, json=body, timeout=config.NETWORK_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        matches = response.json().get("matches", [])
    except (requests.RequestException, ValueError) as error:
        # Only the error type is reported: the full message would contain the API key.
        return make_result("safe_browsing", NOT_CHECKED, "The Safe Browsing lookup failed.", {"reason": type(error).__name__})
    if matches:
        threats = sorted({match["threatType"] for match in matches})
        return make_result("safe_browsing", WARNING, f"Google Safe Browsing lists this URL: {', '.join(threats)}.", {"threats": threats}, "high")
    return make_result("safe_browsing", VERIFIED, "Google Safe Browsing has no listing for this URL.", {})


def check_virustotal(domain: str):
    """Query VirusTotal if a key is configured."""
    if not config.VIRUSTOTAL_API_KEY:
        return make_result("virustotal", NOT_CHECKED, "No VirusTotal key is configured.", {})
    try:
        response = requests.get(
            f"https://www.virustotal.com/api/v3/domains/{domain}",
            headers={"x-apikey": config.VIRUSTOTAL_API_KEY}, timeout=config.NETWORK_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        stats = response.json()["data"]["attributes"]["last_analysis_stats"]
    except (requests.RequestException, ValueError, KeyError) as error:
        return make_result("virustotal", NOT_CHECKED, "The VirusTotal lookup failed.", {"reason": type(error).__name__})
    if stats.get("malicious", 0) or stats.get("suspicious", 0):
        return make_result("virustotal", WARNING, "One or more VirusTotal engines flag this domain.", {"stats": stats}, "high")
    return make_result("virustotal", VERIFIED, "No VirusTotal engine flags this domain.", {"stats": stats})


def check_domain(domain: str, url: str | None):
    """Run all domain checks. url is optional because Safe Browsing needs a full URL."""
    if not domain:
        return [make_result(name, NOT_CHECKED, "No employer domain was available to check. A job site's own domain says nothing about the employer.", {}) for name in ("domain_age", "domain_mx", "safe_browsing", "virustotal")]
    safe_browsing = check_safe_browsing(url) if url else make_result("safe_browsing", NOT_CHECKED, "No URL was provided.", {})
    return [check_domain_age(domain), check_mx(domain), safe_browsing, check_virustotal(domain)]
