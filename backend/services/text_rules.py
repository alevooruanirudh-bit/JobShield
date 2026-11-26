"""Rule-based text checks: suspicious phrases, payment requests, unrealistic salary.

All rules here are heuristics. They can miss scams and can flag honest posts.
Each match keeps its character position so the frontend can highlight it.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache

import config
from services.result import NOT_CHECKED, VERIFIED, WARNING, make_result

SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3}

# ----- Payment requests -----
FEE_WORDS = r"(?:registration|training|security|processing|joining|application|enrol?lment|verification|uniform|kit|onboarding|placement|refundable|setup|set-up|activation|installation|equipment|courier|clearance|dispatch)"
AMOUNT = r"(?:₹|rs\.?|inr|\$|usd)\s*\d[\d,]*"
PAY_VERBS = r"(?:pay|send|deposit|transfer|wire)"

PAYMENT_PATTERNS = [
    ("fee request", re.compile(rf"\b{FEE_WORDS}\s+(?:fees?|charges?|deposit|amount)\b", re.I)),
    ("payment amount", re.compile(rf"\bpay(?:ing|ment of)?\s+{AMOUNT}", re.I)),
    ("UPI ID", re.compile(r"\b[\w.-]{2,}@(?:upi|ybl|okaxis|oksbi|okhdfcbank|okicici|paytm|ibl|axl|apl)\b", re.I)),
    ("gift card", re.compile(rf"\b(?:{PAY_VERBS}|buy|purchase)\b(?:\W+\w+){{0,5}}?\W+(?:gift\s*cards?|itunes\s*cards?|google\s*play\s*cards?|amazon\s*vouchers?)\b", re.I)),
    ("cryptocurrency", re.compile(rf"\b{PAY_VERBS}\b(?:\W+\w+){{0,5}}?\W+(?:bitcoin|btc|usdt|ethereum|crypto(?:currency)?)\b", re.I)),
    ("bank transfer", re.compile(r"\b(?:(?:make|do)\s+an?\s+(?:bank|wire)\s+transfer|(?:transfer|deposit|wire|send)\s+(?:the\s+|your\s+|some\s+)?(?:money|amount|funds?|fees?)\b)", re.I)),
]
PAYMENT_PATTERNS += [
    # "Transfer the initial setup fee", with any few words between the demand and the fee.
    ("fee payment demand", re.compile(r"\b(?:pay|transfer|deposit|wire|send|remit)\s+(?:(?:the|a|an|your|this|our|any|required|initial|one-time|small|nominal|refundable)\s+(?:[\w-]+\s+){0,3}?)?fees?\b", re.I)),
    ("payment by UPI or wallet", re.compile(r"\b(?:pay|transfer|deposit|send|remit)\b[^.!?\n]{0,70}\b(?:via|through|using|by|on)\s+(?:upi|paytm|phonepe|gpay|google\s+pay)\b", re.I)),
    # The fake-cheque scam: buy equipment from "our vendor", and a cheque will supposedly cover it.
    ("equipment from the employer's vendor", re.compile(r"\b(?:must|required\s+to|need\s+to|have\s+to)\s+(?:first\s+)?(?:purchase|buy)\b[^.!?\n]{0,90}\b(?:vendor|supplier)\b", re.I)),
    ("cheque to reimburse a cost", re.compile(r"\b(?:check|cheque)\b[^.!?\n]{0,50}\b(?:sent|mailed|couriered|issued)\b[^.!?\n]{0,50}\breimburse", re.I)),
]
# "No registration fee" and similar statements are the opposite of a fee request.
# Only a short list of filler words may sit between the negation and the fee, so
# "no experience needed, registration fee" is NOT read as denying a fee.
NEGATION_RE = re.compile(
    r"\b(?:no|never|not|without|zero|free\s+of|don'?t|won'?t|doesn'?t)\s+"
    r"(?:(?:any|a|an|the|such|hidden|extra|additional|charge|charges|charging|ask|asks|asking|for|"
    r"require|requires|collect|collects|take|takes|pay|paying)\s+){0,3}$",
    re.I,
)
# "We pay Rs 30,000 per month" describes a salary, not a demand for money.
SALARY_CONTEXT_RE = re.compile(r"^[\s,.]*(?:/-)?\s*(?:per|a|/|every|each|monthly|weekly|daily|salary|stipend)\b|^/", re.I)
EMPLOYER_PAYS_RE = re.compile(r"\b(?:we|company|employer|they|starting|base|bonus|total|hourly|weekly|monthly|annual)\s+(?:will\s+)?$", re.I)
WAGES_RE = re.compile(r"\b(?:salar(?:y|ies)|stipends?|wages?|incentives?|commissions?)\b", re.I)
# "Helping people transfer money" describes a fintech company's product, not a demand.
CUSTOMERS_MOVE_MONEY_RE = re.compile(r"\b(?:people|users?|customers?|clients?|consumers)\b[^.]{0,25}$", re.I)
# Fees the employer covers, a duty such as "collecting security deposits", or "no entrance or registration fees".
NOT_APPLICANTS_FEE_RE = re.compile(r"\b(?:cover|covers|reimburses?|collect|collects|collecting)\b[^.,;]{0,25}$|\bno\s+\w+\s+(?:or|and|nor)\s+$", re.I)

# ----- Moving the conversation away from the job portal -----
MESSENGER = r"(?:whats\s?app|telegram)"
OFF_PLATFORM_PATTERNS = [
    ("messenger link", re.compile(r"\b(?:wa\.me|t\.me|chat\.whatsapp\.com)/\S+", re.I)),
    ("messenger number", re.compile(rf"\b{MESSENGER}\b[^\n.!?]{{0,40}}?(?:\+?\d[\d\s-]{{8,}}\d)|(?:\+?\d[\d\s-]{{8,}}\d)[^\n.!?]{{0,40}}?\b{MESSENGER}\b", re.I)),
    ("messenger username", re.compile(rf"\b{MESSENGER}\b[^\n]{{0,25}}?@\w{{4,}}", re.I)),
]

# ----- Asking for sensitive details in the ad itself -----
SHARE_VERBS = r"(?:send|share|provide|submit|upload|give|enter|whatsapp|mail|email)"
SENSITIVE_DOCUMENTS = r"(?:aadhaa?r|pan\s+card|passport|bank\s+(?:details|account(?:\s+(?:number|details))?|statement)|voter\s+id)"
SECRET_CODES = r"(?:otp|one[\s-]time\s+password|cvv|atm\s+pin|upi\s+pin|net\s*banking\s+password)"
PERSONAL_DATA_PATTERNS = [
    ("high", re.compile(rf"\b{SHARE_VERBS}\b(?:\W+\w+){{0,6}}?\W+{SECRET_CODES}\b", re.I)),
    ("medium", re.compile(rf"\b{SHARE_VERBS}\b(?:\W+\w+){{0,6}}?\W+{SENSITIVE_DOCUMENTS}\b", re.I)),
]

# Warnings to applicants, such as "we will never ask you to share your OTP", are the opposite of a request.
WARNS_AGAINST_RE = re.compile(r"\b(?:never|not|don'?t|won'?t|no\s+one|beware)\b[^.!?\n]{0,30}$", re.I)

# ----- Salary parsing -----
CURRENCY = {"₹": "INR", "rs": "INR", "rs.": "INR", "inr": "INR", "rupees": "INR", "$": "USD", "usd": "USD", "dollars": "USD"}
UNIT = r"k|lakhs?|lacs?|lpa|crores?"
PERIOD_RE = re.compile(r"^\s*(?:/-)?\s*(?:(?:per|a|an|/|every|each)\s*(hour|hr|day|week|month|year|annum)\b|(hourly|daily|weekly|monthly|yearly|annually)\b)", re.I)
SALARY_RE = re.compile(
    rf"(?P<cur>₹|\brs\.?|\binr\b|\$|\busd\b)\s*(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>{UNIT})?\b"
    rf"(?:\s*(?:-|–|to)\s*(?:₹|rs\.?|inr|\$|usd)?\s*(?P<num2>\d[\d,]*(?:\.\d+)?)\s*(?P<unit2>{UNIT})?\b)?",
    re.I,
)
# "5 LPA" and "10 lakh" imply rupees even with no currency symbol.
BARE_INDIAN_RE = re.compile(r"(?<![\d₹$.,])(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>lakhs?|lacs?|lpa|crores?)\b", re.I)
PART_TIME_RE = re.compile(r"\bpart[- ]?time\b", re.I)
NO_EXPERIENCE_RE = re.compile(r"\b(?:no\s+(?:prior\s+|previous\s+)?(?:experience|skills?|qualifications?)|without\s+(?:any\s+)?experience|freshers?\s+(?:welcome|can\s+apply))\b", re.I)
UNIT_MULTIPLIER = {"k": 1_000, "lakh": 100_000, "lac": 100_000, "lpa": 100_000, "crore": 10_000_000}
PERIOD_NAMES = {"hr": "hour", "annum": "year", "hourly": "hour", "daily": "day", "weekly": "week", "monthly": "month", "yearly": "year", "annually": "year"}


@lru_cache(maxsize=1)
def load_keywords() -> list[dict]:
    """Load the configurable phrase list and compile a pattern for each phrase."""
    data = json.loads((config.DATA_DIR / "suspicious_keywords.json").read_text(encoding="utf-8"))
    compiled = []
    for entry in data["phrases"]:
        words = r"\s+".join(re.escape(word) for word in entry["phrase"].split())
        compiled.append({**entry, "pattern": re.compile(rf"(?<!\w){words}(?!\w)", re.I)})
    return compiled


def _highest(matches: list[dict]) -> str:
    return max((m["severity"] for m in matches), key=SEVERITY_ORDER.get)


def check_keywords(text: str):
    if not text or not text.strip():
        return make_result("suspicious_keywords", NOT_CHECKED, "No text was available.", {"matches": []})
    matches = [
        {"phrase": text[found.start():found.end()], "start": found.start(), "end": found.end(), "severity": entry["severity"], "category": entry["category"]}
        for entry in load_keywords()
        for found in entry["pattern"].finditer(text)
    ]
    matches.sort(key=lambda m: m["start"])
    if not matches:
        return make_result("suspicious_keywords", VERIFIED, "None of the configured suspicious phrases were found.", {"matches": []})
    unique = sorted({m["phrase"].lower() for m in matches})
    return make_result("suspicious_keywords", WARNING, f"Suspicious phrases found: {', '.join(unique)}.", {"matches": matches}, _highest(matches))


def _is_payment_request(category: str, text: str, match: re.Match) -> bool:
    """Discard matches that deny a fee or that describe the employer paying a salary."""
    if category == "UPI ID":
        return True
    before = text[max(0, match.start() - 40):match.start()]
    if NEGATION_RE.search(before):
        return False
    if category == "payment amount":
        after = text[match.end():match.end() + 15]
        if SALARY_CONTEXT_RE.match(after) or EMPLOYER_PAYS_RE.search(before) or re.search(r"\D0$", match.group(0)):
            return False
    if category == "bank transfer" and CUSTOMERS_MOVE_MONEY_RE.search(before):
        return False
    if category == "fee request" and NOT_APPLICANTS_FEE_RE.search(before):
        return False
    if category in ("fee payment demand", "payment by UPI or wallet"):
        # Paying wages or a client's bills is part of many jobs, and is not a demand on the applicant.
        if EMPLOYER_PAYS_RE.search(before) or NOT_APPLICANTS_FEE_RE.search(before) or CUSTOMERS_MOVE_MONEY_RE.search(before) or WAGES_RE.search(before.rsplit(".", 1)[-1] + match.group(0)):
            return False
    return True


def check_payment_requests(text: str):
    if not text or not text.strip():
        return make_result("payment_request", NOT_CHECKED, "No text was available.", {"matches": []})
    matches = [
        {"phrase": found.group(0), "start": found.start(), "end": found.end(), "severity": "high", "category": category}
        for category, pattern in PAYMENT_PATTERNS
        for found in pattern.finditer(text)
        if _is_payment_request(category, text, found)
    ]
    matches.sort(key=lambda m: m["start"])
    if not matches:
        return make_result("payment_request", VERIFIED, "No request for money was found by the pattern rules.", {"matches": []})
    categories = sorted({m["category"] for m in matches})
    return make_result("payment_request", WARNING, f"The text appears to ask the applicant for money ({', '.join(categories)}). Genuine employers do not charge applicants.", {"matches": matches}, "high")


def check_off_platform_contact(text: str):
    """Scammers often move applicants to private chats, away from the portal's records."""
    if not text or not text.strip():
        return make_result("off_platform_contact", NOT_CHECKED, "No text was available.", {"matches": []})
    matches = [
        {"phrase": found.group(0), "start": found.start(), "end": found.end(), "severity": "medium", "category": category}
        for category, pattern in OFF_PLATFORM_PATTERNS
        for found in pattern.finditer(text)
    ]
    matches.sort(key=lambda m: m["start"])
    if not matches:
        return make_result("off_platform_contact", VERIFIED, "No WhatsApp or Telegram contact route was found.", {"matches": []})
    return make_result("off_platform_contact", WARNING, "The ad directs applicants to a private WhatsApp or Telegram contact.", {"matches": matches}, "medium")


def check_personal_data_request(text: str):
    """A job ad has no need for identity documents or bank codes before any interview."""
    if not text or not text.strip():
        return make_result("personal_data_request", NOT_CHECKED, "No text was available.", {"matches": []})
    matches = []
    for severity, pattern in PERSONAL_DATA_PATTERNS:
        for found in pattern.finditer(text):
            if not WARNS_AGAINST_RE.search(text[max(0, found.start() - 40):found.start()]):
                matches.append({"phrase": found.group(0), "start": found.start(), "end": found.end(), "severity": severity, "category": "sensitive details"})
    matches.sort(key=lambda m: m["start"])
    if not matches:
        return make_result("personal_data_request", VERIFIED, "The ad does not appear to ask for identity documents or bank details.", {"matches": []})
    return make_result("personal_data_request", WARNING, "The ad asks for sensitive personal or banking details before any hiring process.", {"matches": matches}, _highest(matches))


def _to_amount(number: str, unit: str | None) -> float:
    value = float(number.replace(",", ""))
    if unit:
        key = unit.lower().rstrip("s")
        value *= UNIT_MULTIPLIER[key]
    return value


def _period_after(text: str, position: int, unit: str | None) -> str | None:
    """Read the pay period right after an amount. "LPA" already means per year."""
    if unit and unit.lower() == "lpa":
        return "year"
    found = PERIOD_RE.match(text[position:position + 25])
    if not found:
        return None
    word = (found.group(1) or found.group(2)).lower()
    return PERIOD_NAMES.get(word, word)


def parse_salaries(text: str) -> list[dict]:
    """Find salary mentions. The top of any range is used, since that is the claim being made."""
    salaries = []
    taken = []
    for found in SALARY_RE.finditer(text):
        currency = CURRENCY[found.group("cur").lower()]
        unit = found.group("unit2") or found.group("unit")
        number = found.group("num2") or found.group("num")
        salaries.append(
            {
                "text": found.group(0), "start": found.start(), "end": found.end(),
                "currency": currency, "amount": _to_amount(number, unit), "period": _period_after(text, found.end(), unit),
            }
        )
        taken.append(found.span())
    for found in BARE_INDIAN_RE.finditer(text):
        if any(start <= found.start() < end for start, end in taken):
            continue
        unit = found.group("unit")
        salaries.append(
            {
                "text": found.group(0), "start": found.start(), "end": found.end(),
                "currency": "INR", "amount": _to_amount(found.group("num"), unit), "period": _period_after(text, found.end(), unit),
            }
        )
    salaries.sort(key=lambda s: s["start"])
    return salaries


def _salary_flag(salary: dict, no_experience: bool, part_time: bool = False) -> str | None:
    """Return a reason if this salary exceeds the documented heuristic limits."""
    limits = config.SALARY_LIMITS[salary["currency"]]
    period, amount, currency = salary["period"], salary["amount"], salary["currency"]
    if period in ("hour", "day", "week") and amount >= limits[period]:
        return f"{salary['text']} per {period} is far above typical pay ({currency} limit {limits[period]})."
    if period in ("month", "year") and part_time:
        monthly = amount / 12 if period == "year" else amount
        if monthly >= limits["month_part_time"]:
            return f"{salary['text']} per {period} is unusually high for part-time work."
    if period in ("month", "year") and no_experience:
        monthly = amount / 12 if period == "year" else amount
        if monthly >= limits["month_no_experience"]:
            return f"{salary['text']} per {period} is very high for a role requiring no experience."
    return None


def check_salary(text: str):
    if not text or not text.strip():
        return make_result("unrealistic_salary", NOT_CHECKED, "No text was available.", {"matches": []})
    salaries = [s for s in parse_salaries(text) if s["period"]]
    if not salaries:
        return make_result("unrealistic_salary", NOT_CHECKED, "No salary with a pay period was found.", {"matches": []})

    no_experience = bool(NO_EXPERIENCE_RE.search(text))
    part_time = bool(PART_TIME_RE.search(text))
    flagged = []
    for salary in salaries:
        reason = _salary_flag(salary, no_experience, part_time)
        if reason:
            flagged.append({"phrase": salary["text"], "start": salary["start"], "end": salary["end"], "severity": "medium", "category": "salary", "reason": reason})
    if flagged:
        return make_result("unrealistic_salary", WARNING, " ".join(f["reason"] for f in flagged), {"matches": flagged, "no_experience_phrase": no_experience, "salaries": salaries}, "medium")
    return make_result("unrealistic_salary", VERIFIED, "Stated pay is within the heuristic limits.", {"matches": [], "salaries": salaries})


def run_text_rules(text: str) -> list[dict]:
    return [check_keywords(text), check_payment_requests(text), check_salary(text), check_off_platform_contact(text), check_personal_data_request(text)]
