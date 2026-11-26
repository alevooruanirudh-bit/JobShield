"""Positive and negative cases for every text rule."""

import pytest

from services import text_rules as rules
from services.result import NOT_CHECKED, VERIFIED, WARNING, severity_of


@pytest.mark.parametrize("text", ["No Experience Needed for this role", "Urgent  hiring now", "contact: WhatsApp only"])
def test_keywords_found(text):
    result = rules.check_keywords(text)
    assert result["status"] == WARNING
    assert result["evidence"]["matches"]


def test_keyword_positions_point_at_the_phrase():
    text = "Hello. Earn from home today."
    match = rules.check_keywords(text)["evidence"]["matches"][0]
    assert text[match["start"]:match["end"]] == "Earn from home"


def test_keywords_absent():
    assert rules.check_keywords("Senior accountant with five years of audit work.")["status"] == VERIFIED


def test_keyword_needs_whole_words():
    assert rules.check_keywords("Our easy moneylender product team")["status"] == VERIFIED


def test_empty_text_is_not_checked():
    for check in (rules.check_keywords, rules.check_payment_requests, rules.check_salary):
        assert check("  ")["status"] == NOT_CHECKED


@pytest.mark.parametrize(
    "text",
    [
        "A registration fee of Rs 500 is required",
        "Pay a refundable security deposit first",
        "Training fees must be cleared before joining",
        "You will pay Rs 500 to register",
        "Send payment to rahul.k@okaxis",
        "Purchase Google Play cards and share the codes",
        "Send 0.01 bitcoin to confirm your place",
        "Please transfer the amount today",
        "Make a bank transfer to activate your account",
        "No experience needed, registration fee of Rs 500 applies",
    ],
)
def test_payment_requests_are_high_severity(text):
    result = rules.check_payment_requests(text)
    assert result["status"] == WARNING
    assert severity_of(result) == "high"


@pytest.mark.parametrize(
    "text",
    [
        "We do not charge any registration fee",
        "There is no application fee.",
        "We never ask for a processing fee",
        "We pay Rs 30,000 per month",
        "We will pay $20 an hour",
        "Your salary is paid by bank transfer every month",
        "We build bitcoin wallets for banks",
        "Knowledge of gift cards and loyalty products",
        "Starting pay $9.00, no experience necessary",
        "Base Pay $30,000.00 - $40,000.00 /Year",
        "A dental plan for which you pay $0 in premiums",
        "We are helping people transfer money abroad at low cost",
        "The company will cover application fee of $75",
        "Duties include collecting security deposit from tenants",
        "There are no entrance or registration fees",
        "Excellent pay and benefits. Take charge of your destiny",
        "These furnishing brands pay monthly listing fees to showcase products",
        "Your salary will be paid to you by transfer via UPI every month",
        "You must purchase safety boots of your choice before your start date",
    ],
)
def test_ordinary_text_is_not_a_payment_request(text):
    assert rules.check_payment_requests(text)["status"] == VERIFIED


@pytest.mark.parametrize(
    "text, currency, amount, period",
    [
        ("Rs 25,000 per month", "INR", 25000, "month"),
        ("₹2 lakh per year", "INR", 200000, "year"),
        ("12 LPA", "INR", 1200000, "year"),
        ("$50k a year", "USD", 50000, "year"),
        ("$20-$30 per hour", "USD", 30, "hour"),
        ("INR 500 daily", "INR", 500, "day"),
    ],
)
def test_salary_parsing(text, currency, amount, period):
    parsed = rules.parse_salaries(text)[0]
    assert (parsed["currency"], parsed["amount"], parsed["period"]) == (currency, amount, period)


@pytest.mark.parametrize(
    "text",
    [
        "Earn Rs 8000 per day",
        "$3000 per week guaranteed",
        "No experience needed. Rs 2,00,000 per month.",
        "Freshers welcome, 24 LPA",
    ],
)
def test_unrealistic_salary_flagged(text):
    assert rules.check_salary(text)["status"] == WARNING


@pytest.mark.parametrize("text", ["Salary Rs 30,000 per month", "Five years required. 24 LPA", "$40 per hour"])
def test_realistic_salary_not_flagged(text):
    assert rules.check_salary(text)["status"] == VERIFIED


def test_salary_without_period_is_not_checked():
    assert rules.check_salary("We raised $5,000,000 last year in funding.")["status"] in (NOT_CHECKED, VERIFIED)


@pytest.mark.parametrize(
    "text",
    [
        "You must transfer the initial setup fee of Rs 8,500 to the vendor",
        "Please pay a small activation fee to begin",
        "Send 500 rupees to the agent immediately via UPI to confirm your seat",
        "You must purchase an authorized router from our verified tech vendor before your start date",
        "A corporate check will be sent to you via courier to reimburse this cost",
        "An equipment deposit is needed before joining",
    ],
)
def test_upfront_cost_scams_are_payment_requests(text):
    assert rules.check_payment_requests(text)["status"] == "WARNING"


def test_high_pay_for_part_time_work_is_flagged():
    assert rules.check_salary("Part-time agent. Salary: Rs 60,000 per month")["status"] == "WARNING"


def test_full_time_pay_is_not_judged_by_the_part_time_limit():
    assert rules.check_salary("Full-time analyst. Salary: Rs 60,000 per month")["status"] == "VERIFIED"
