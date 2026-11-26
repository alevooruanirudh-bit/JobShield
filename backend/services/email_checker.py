"""Recruiter email checks: extraction, syntax, MX, free/disposable, domain match."""

from __future__ import annotations

import re
from functools import lru_cache

from email_validator import EmailNotValidError, validate_email

import config
from services import net
from services.result import FAILED, NOT_CHECKED, VERIFIED, WARNING, make_result

# Requiring a dot and a letters-only ending stops UPI IDs (name@okaxis) from matching.
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
CHECK_NAMES = ("email_syntax", "email_mx", "email_free_provider", "email_disposable", "email_domain_match")


@lru_cache(maxsize=None)
def _load_list(filename: str) -> frozenset:
    """Read a one-domain-per-line data file, ignoring comments."""
    lines = (config.DATA_DIR / filename).read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip().lower() for line in lines if line.strip() and not line.startswith("#"))


def free_providers() -> frozenset:
    return _load_list("free_email_providers.txt")


def disposable_domains() -> frozenset:
    return _load_list("disposable_domains.txt")


def extract_emails(text: str) -> list[str]:
    """Return the unique email addresses in order of first appearance."""
    return list(dict.fromkeys(match.lower() for match in EMAIL_RE.findall(text or "")))


def domain_of(email: str) -> str:
    return email.rsplit("@", 1)[-1].lower()


def check_syntax(emails: list[str]):
    invalid = []
    for email in emails:
        try:
            validate_email(email, check_deliverability=False)
        except EmailNotValidError:
            invalid.append(email)
    if invalid:
        return make_result("email_syntax", FAILED, f"Invalid email address: {', '.join(invalid)}.", {"invalid": invalid, "emails": emails}, "low")
    return make_result("email_syntax", VERIFIED, "Email syntax is valid.", {"emails": emails})


def check_mx(emails: list[str]):
    missing, unknown, confirmed = [], [], []
    for domain in dict.fromkeys(domain_of(email) for email in emails):
        try:
            (confirmed if net.mx_records(domain) else missing).append(domain)
        except net.HostNotFound:
            missing.append(domain)
        except net.LookupUnavailable:
            unknown.append(domain)
    evidence = {"confirmed": confirmed, "missing": missing, "unknown": unknown}
    if missing:
        return make_result("email_mx", FAILED, f"No mail server exists for: {', '.join(missing)}.", evidence, "medium")
    if unknown:
        return make_result("email_mx", NOT_CHECKED, "The mail server lookup could not be completed.", evidence)
    return make_result("email_mx", VERIFIED, "The email domain has mail servers.", evidence)


def check_free_provider(emails: list[str]):
    found = sorted({domain_of(e) for e in emails} & free_providers())
    if found:
        return make_result("email_free_provider", WARNING, f"The recruiter uses a free email service: {', '.join(found)}.", {"providers": found}, "medium")
    return make_result("email_free_provider", VERIFIED, "No free email provider was found.", {})


def check_disposable(emails: list[str]):
    found = sorted({domain_of(e) for e in emails} & disposable_domains())
    if found:
        return make_result("email_disposable", WARNING, f"The email uses a throwaway address service: {', '.join(found)}.", {"domains": found}, "high")
    return make_result("email_disposable", VERIFIED, "The email domain is not on the disposable list.", {})


def check_domain_match(emails: list[str], company_url: str | None):
    """Compare the registered domain of each email with the company's URL."""
    company = net.registered_domain(company_url) if company_url else ""
    if not company:
        return make_result("email_domain_match", NOT_CHECKED, "No company URL was provided to compare with.", {})
    if company in config.JOB_BOARD_DOMAINS | config.FORM_HOST_DOMAINS:
        return make_result("email_domain_match", NOT_CHECKED, f"{company} is a job board or form builder, not the employer's own domain.", {"company_domain": company})

    email_domains = sorted({net.registered_domain(domain_of(e)) for e in emails})
    evidence = {"company_domain": company, "email_domains": email_domains}
    others = [d for d in email_domains if d != company]
    if others:
        return make_result("email_domain_match", WARNING, f"The email domain ({', '.join(others)}) differs from the company domain ({company}).", evidence, "medium")
    return make_result("email_domain_match", VERIFIED, "The email domain matches the company domain.", evidence)


def check_emails(text: str, company_url: str | None):
    """Run all email checks on the job text."""
    emails = extract_emails(text)
    if not emails:
        return [make_result(name, NOT_CHECKED, "No email address was found in the text.", {}) for name in CHECK_NAMES]
    return [check_syntax(emails), check_mx(emails), check_free_provider(emails), check_disposable(emails), check_domain_match(emails, company_url)]
