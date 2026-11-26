"""Explain in plain words why a posting was classified Fake or Not fake.

Every point comes from a check that actually raised a concern; nothing is added that
the checks did not find. Each point says:

  area      which part of the posting it is about (description, link, company, ...)
  concept   the kind of fraud this signal points to
  why       why that matters, in general terms
  found     what was actually found in this posting
  decisive  whether this point on its own made the answer Fake
"""

from __future__ import annotations

import config
from services.result import FAILED, WARNING, severity_of

DESCRIPTION, LINK, COMPANY, FORM, EMAIL = "Job description", "Link (URL)", "Company", "Application form", "Recruiter email"

# check name: (area, concept, why it matters)
CONCEPTS = {
    "ml_prediction": (DESCRIPTION, "Written like known fake job ads",
                      "The machine learning model learned, from thousands of real job ads labelled genuine or fake, which words and phrasing fake ads tend to use. This ad's wording matches that pattern."),
    "payment_request": (DESCRIPTION, "Upfront fee scam",
                        "Genuine employers pay you. They do not ask applicants to pay for registration, training, equipment, a kit or 'processing'. Asking for money first is the most common job scam."),
    "personal_data_request": (DESCRIPTION, "Identity or bank theft",
                              "Asking for Aadhaar, PAN, bank details or OTPs before any interview lets a scammer open accounts, take loans or empty a bank account in your name."),
    "off_platform_contact": (DESCRIPTION, "Moving you to a private chat",
                             "Scammers move applicants to WhatsApp or Telegram, where there is no record, no company email and no job site to report them to."),
    "suspicious_keywords": (DESCRIPTION, "Pressure and too-good-to-be-true wording",
                            "Phrases promising easy money, no interview or instant joining, or rushing you with limited seats, are typical of scam ads written to stop people thinking."),
    "unrealistic_salary": (DESCRIPTION, "Pay too high for the work",
                           "Very high pay for little work, part-time hours or no experience is the bait used by task, data-entry and 'work from mobile' scams."),
    "application_form": (FORM, "Form collecting secrets or payment",
                         "A first application form only needs your name, contact and education. A form asking for OTPs, passwords, payment proof or ID numbers is collecting what a scammer needs."),
    "form_owner": (FORM, "Form not traceable to the employer",
                   "Anyone can make a free online form in any company's name. A form that cannot be traced to the employer, or that names no employer at all, may not come from a real company."),
    "url_shortener": (LINK, "Hidden destination", "A shortened link hides the real website until you click it, a common way to disguise a fake site."),
    "url_ip_address": (LINK, "Link to a bare number address", "Real companies use a domain name. A link to a raw IP address avoids having a traceable, registered name."),
    "url_tld": (LINK, "Domain ending often used for abuse", "Some cheap domain endings appear far more often in abuse reports. It is a weak sign on its own."),
    "url_https": (LINK, "No encryption", "The page is not served over HTTPS, so anything you type into it can be read in transit. Real careers sites use HTTPS."),
    "url_dns": (LINK, "Website does not exist", "The domain in the link does not exist on the internet. A made-up address is a strong sign the link itself is fake."),
    "url_reachable": (LINK, "Page missing", "The page did not load. The job may have been removed, or the link may be made up."),
    "url_redirects": (LINK, "Link sends you to a different site", "The link opens a different website from the one it shows, a trick used to make a fake site look trusted."),
    "url_ssl": (LINK, "Invalid security certificate", "The site's security certificate is invalid or expired, which established employers rarely allow."),
    "portal_listing": (LINK, "Job not on the job site", "The job site has no job at this link. The posting may have been removed for breaking the site's rules, or the link may be made up."),
    "employer_profile": (COMPANY, "Thin company page", "The company page has very few followers or is missing basic details, which is common for companies created only to post fake jobs."),
    "employer_website": (COMPANY, "Company website problem", "The company's own website could not be confirmed as working, so there is no real business behind the name to check."),
    "employer_registry": (COMPANY, "Company not found in public records", "The company could not be matched in public company records."),
    "employer_name_match": (COMPANY, "Pretending to be a known company", "The website does not match the official website of the company it names. Fake recruiters copy a well-known company's name onto a lookalike site."),
    "domain_age": (COMPANY, "Very new website", "The website's domain was registered recently. Fake companies usually set up new sites shortly before a scam."),
    "domain_mx": (COMPANY, "Domain cannot receive email", "A real employer's domain has mail servers. One that cannot receive email is unlikely to be an operating business."),
    "safe_browsing": (COMPANY, "Reported as dangerous", "Google Safe Browsing lists this site as phishing or malware."),
    "virustotal": (COMPANY, "Reported as dangerous", "Security vendors on VirusTotal flag this site as malicious."),
    "email_free_provider": (EMAIL, "Recruiter uses a free email address", "Companies recruit from their own domain. A Gmail or Yahoo address can be created by anyone in a company's name."),
    "email_disposable": (EMAIL, "Throwaway email address", "Disposable email addresses expire quickly and are used to avoid being traced."),
    "email_domain_match": (EMAIL, "Email does not match the company", "The recruiter's email domain is different from the company's website, which suggests someone is posing as the company."),
    "email_mx": (EMAIL, "Email domain cannot receive mail", "The recruiter's email domain has no mail servers, so replies would never reach a real company."),
    "email_syntax": (EMAIL, "Malformed email address", "The email address is not valid."),
}
GENERIC = ("Other", "Warning sign", "This check raised a concern.")
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def _percent(probability: float) -> str:
    return f"{round(probability * 100, 1)}%"


def _found(check: dict) -> str:
    """What was found in this posting: the exact phrases where the rules give them."""
    found = [match.get("phrase", "").strip() for match in check["evidence"].get("matches", [])]
    # Longest first, and a phrase already inside a longer one is not repeated.
    phrases = []
    for phrase in sorted(filter(None, found), key=len, reverse=True):
        if not any(phrase.lower() in kept.lower() for kept in phrases):
            phrases.append(phrase)
    phrases.sort(key=lambda p: next(i for i, f in enumerate(found) if f.strip() == p))  # Back in the ad's order.
    if phrases:
        return "Found in the ad: " + "; ".join(f"\"{p}\"" for p in phrases[:4]) + ("; and more" if len(phrases) > 4 else "") + "."
    return check["details"]


def _model_point(prediction: dict) -> dict:
    area, concept, why = CONCEPTS["ml_prediction"]
    words = [w["word"] for w in prediction.get("top_words", {}).get("toward_fake", [])[:6]]
    cut_off = f", above its {_percent(prediction['threshold'])} cut-off" if prediction.get("threshold") is not None else ""
    found = f"The model put the chance this ad is fake at {_percent(prediction['probability_fake'])}{cut_off}."
    if words:
        found += " Words that pushed it toward fake: " + ", ".join(words) + "."
    return {"check": "ml_prediction", "area": area, "concept": concept, "why": why, "found": found, "severity": "high", "decisive": True}


def explain(prediction: dict, checks: list[dict], risk: dict) -> dict:
    """Return {heading, decided_by, points, note} for the risk report."""
    classification, level, score = risk["classification"], risk["level"], risk["score"]
    ml_ran = prediction.get("available", False)
    model_says_fake = ml_ran and prediction.get("label") == "Fake"

    points = [_model_point(prediction)] if model_says_fake else []
    for check in checks:
        severity = severity_of(check)
        if check["status"] not in (WARNING, FAILED) or not severity:
            continue
        area, concept, why = CONCEPTS.get(check["check"], GENERIC)
        points.append({"check": check["check"], "area": area, "concept": concept, "why": why, "found": _found(check), "severity": severity, "decisive": severity == "high"})
    points.sort(key=lambda p: (not p["decisive"], SEVERITY_ORDER[p["severity"]]))

    decided_by = []
    if model_says_fake:
        decided_by.append(f"The ML model classified the job description as fake ({_percent(prediction['probability_fake'])} chance).")
    high = [p["concept"].lower() for p in points if p["decisive"] and p["check"] != "ml_prediction"]
    if high:
        decided_by.append("A high-severity warning sign was found, which on its own makes the risk High: " + "; ".join(dict.fromkeys(high)) + ".")
    if level == "High" and not high and not model_says_fake:
        decided_by.append(f"Several smaller warning signs added up to a score of {score}, which is in the High band ({config.RISK_HIGH_FROM} or more).")

    if classification == "Fake":
        heading = "Why this was marked Fake"
        note = "Each point below is something found in this posting. The ones marked 'Deciding factor' are enough on their own to call it fake."
    elif classification == "Not fake":
        heading = "Why this was marked Not fake"
        chance = f" ({_percent(prediction['probability_fake'])} chance of fake)" if ml_ran else ""
        decided_by.append(f"The ML model rated the job description genuine{chance}, and no high-severity warning sign was found.")
        note = ("Not fake means no evidence of fraud was found, not that the job is proven genuine. "
                + ("The smaller warning signs below were not enough to change the answer, but are worth checking yourself." if points else "No check raised a concern."))
    else:
        heading = "Why this could not be assessed"
        decided_by.append(f"The job description could not be read, so the ML model could not run: {prediction.get('reason', 'no text was available')}")
        note = "Paste the job description into the text box to get a full assessment."
    return {"heading": heading, "decided_by": decided_by, "points": points, "note": note}
