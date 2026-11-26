"""URL, domain, email and scraper checks, with all network calls replaced."""

from datetime import datetime, timedelta, timezone

import pytest
import requests

import config
from services import domain_checker, email_checker, net, scraper, url_checker
from services.net import FetchResult
from services.result import FAILED, NOT_CHECKED, VERIFIED, WARNING, severity_of

# ----- URL format and static checks -----


@pytest.mark.parametrize("url", ["https://careers.example.com/jobs/1", "http://example.org", "https://example.com:8443/x"])
def test_valid_format_says_only_format(url):
    result = url_checker.check_format(url)
    assert result["status"] == VERIFIED
    assert "Format valid" in result["details"]


@pytest.mark.parametrize("url", ["ftp://example.com", "example.com", "https://", "https://exa mple.com", "https://example.com:notaport"])
def test_invalid_format(url):
    assert url_checker.check_format(url)["status"] == FAILED


def test_invalid_format_skips_other_checks():
    results, fetched = url_checker.check_url("not a url")
    assert fetched is None
    assert results[0]["status"] == FAILED
    assert all(r["status"] == NOT_CHECKED for r in results[1:])


def test_shortener():
    assert url_checker.check_shortener("bit.ly")["status"] == WARNING
    assert url_checker.check_shortener("example.com")["status"] == VERIFIED


@pytest.mark.parametrize("host", ["203.0.113.5", "2130706433", "0x7f000001"])
def test_ip_hosts_flagged(host):
    assert url_checker.check_ip_host(host)["status"] == WARNING


def test_domain_name_not_flagged_as_ip():
    assert url_checker.check_ip_host("example.com")["status"] == VERIFIED


def test_tld():
    assert url_checker.check_tld("jobs-now.xyz")["status"] == WARNING
    assert url_checker.check_tld("example.com")["status"] == VERIFIED


def test_https():
    assert url_checker.check_https("https://a.com")["status"] == VERIFIED
    assert url_checker.check_https("http://a.com")["status"] == WARNING


# ----- DNS, reachability and redirects -----


def test_dns_outcomes(monkeypatch):
    monkeypatch.setattr(net, "resolve_host", lambda host: ["93.184.216.34"])
    assert url_checker.check_dns("a.com")["status"] == VERIFIED

    def not_found(host):
        raise net.HostNotFound(host)

    monkeypatch.setattr(net, "resolve_host", not_found)
    assert url_checker.check_dns("a.com")["status"] == FAILED

    def unavailable(host):
        raise net.LookupUnavailable("Timeout")

    monkeypatch.setattr(net, "resolve_host", unavailable)
    assert url_checker.check_dns("a.com")["status"] == NOT_CHECKED


def fetched(status=200, hops=None, final="https://a.com/", content_type="text/html", text=""):
    return FetchResult(final, status, content_type, text, hops or [{"url": final, "status": status}])


def test_reachable_ok(monkeypatch):
    monkeypatch.setattr(net, "safe_fetch", lambda url: fetched())
    reachable, redirects, _ = url_checker.check_reachable_and_redirects("https://a.com/")
    assert reachable["status"] == VERIFIED
    assert redirects["status"] == VERIFIED


def test_cross_domain_redirect_is_shown_and_warned(monkeypatch):
    hops = [{"url": "https://a.com/", "status": 302}, {"url": "https://evil.net/", "status": 200}]
    monkeypatch.setattr(net, "safe_fetch", lambda url: fetched(hops=hops, final="https://evil.net/"))
    _, redirects, _ = url_checker.check_reachable_and_redirects("https://a.com/")
    assert redirects["status"] == WARNING
    assert redirects["evidence"]["chain"] == hops


def test_same_domain_redirect_is_fine(monkeypatch):
    hops = [{"url": "http://a.com/", "status": 301}, {"url": "https://www.a.com/", "status": 200}]
    monkeypatch.setattr(net, "safe_fetch", lambda url: fetched(hops=hops, final="https://www.a.com/"))
    assert url_checker.check_reachable_and_redirects("http://a.com/")[1]["status"] == VERIFIED


def test_timeout_is_not_checked(monkeypatch):
    def timeout(url):
        raise requests.Timeout()

    monkeypatch.setattr(net, "safe_fetch", timeout)
    assert url_checker.check_reachable_and_redirects("https://a.com/")[0]["status"] == NOT_CHECKED


def test_http_404_failed_and_403_not_checked(monkeypatch):
    monkeypatch.setattr(net, "safe_fetch", lambda url: fetched(status=404))
    assert url_checker.check_reachable_and_redirects("https://a.com/")[0]["status"] == FAILED
    monkeypatch.setattr(net, "safe_fetch", lambda url: fetched(status=403))
    assert url_checker.check_reachable_and_redirects("https://a.com/")[0]["status"] == NOT_CHECKED


# ----- SSRF protection -----


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "::1"])
def test_private_addresses_are_not_public(address):
    assert not net.is_public_address(address)


def test_safe_fetch_refuses_private_host(monkeypatch):
    monkeypatch.setattr(net, "resolve_host", lambda host: ["127.0.0.1"])
    with pytest.raises(net.BlockedAddress):
        net.safe_fetch("http://localhost-alias.example/")


def test_safe_fetch_validates_each_redirect(monkeypatch):
    """A public page must not be able to redirect the server to an internal address."""

    class Redirect:
        status_code = 302
        is_redirect = True
        headers = {"location": "http://internal.example/secret"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(net, "resolve_host", lambda host: ["10.0.0.9"] if host == "internal.example" else ["93.184.216.34"])
    monkeypatch.setattr(net.requests, "get", lambda *a, **k: Redirect())
    with pytest.raises(net.BlockedAddress):
        net.safe_fetch("https://public.example/")


def test_blocked_address_reports_not_checked(monkeypatch):
    def blocked(url):
        raise net.BlockedAddress(url)

    monkeypatch.setattr(net, "safe_fetch", blocked)
    assert url_checker.check_reachable_and_redirects("http://10.0.0.1/")[0]["status"] == NOT_CHECKED


# ----- Domain -----


def whois_record(days_old):
    return {"creation_date": datetime.now(timezone.utc) - timedelta(days=days_old)}


def test_new_domain_warns(monkeypatch):
    monkeypatch.setattr(domain_checker, "_lookup_whois", lambda d: whois_record(10))
    assert domain_checker.check_domain_age("a.com")["status"] == WARNING


def test_old_domain_verified(monkeypatch):
    monkeypatch.setattr(domain_checker, "_lookup_whois", lambda d: whois_record(4000))
    assert domain_checker.check_domain_age("a.com")["status"] == VERIFIED


def test_whois_list_uses_earliest_date(monkeypatch):
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(domain_checker, "_lookup_whois", lambda d: {"creation_date": [now - timedelta(days=5), now - timedelta(days=4000)]})
    assert domain_checker.check_domain_age("a.com")["status"] == VERIFIED


def test_whois_error_not_checked(monkeypatch):
    def fail(domain):
        raise OSError("refused")

    monkeypatch.setattr(domain_checker, "_lookup_whois", fail)
    assert domain_checker.check_domain_age("a.com")["status"] == NOT_CHECKED


def test_domain_mx(monkeypatch):
    monkeypatch.setattr(net, "mx_records", lambda d: ["mx1.a.com"])
    assert domain_checker.check_mx("a.com")["status"] == VERIFIED
    monkeypatch.setattr(net, "mx_records", lambda d: [])
    assert domain_checker.check_mx("a.com")["status"] == WARNING


def test_reputation_without_keys_is_not_checked():
    assert domain_checker.check_safe_browsing("https://a.com")["status"] == NOT_CHECKED
    assert domain_checker.check_virustotal("a.com")["status"] == NOT_CHECKED


def test_safe_browsing_failure_does_not_expose_key(monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_SAFE_BROWSING_API_KEY", "SECRET-KEY")

    def fail(*a, **k):
        raise requests.ConnectionError("https://x?key=SECRET-KEY")

    monkeypatch.setattr(domain_checker.requests, "post", fail)
    result = domain_checker.check_safe_browsing("https://a.com")
    assert result["status"] == NOT_CHECKED
    assert "SECRET-KEY" not in str(result)


def test_safe_browsing_listing_is_high_severity(monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_SAFE_BROWSING_API_KEY", "k")

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"matches": [{"threatType": "SOCIAL_ENGINEERING"}]}

    monkeypatch.setattr(domain_checker.requests, "post", lambda *a, **k: Response())
    result = domain_checker.check_safe_browsing("https://a.com")
    assert result["status"] == WARNING and severity_of(result) == "high"


# ----- Email -----


def test_extract_emails_deduplicates_and_ignores_upi():
    assert email_checker.extract_emails("a@x.com, A@X.com; pay me@okaxis") == ["a@x.com"]


def test_no_email_is_not_checked():
    assert all(r["status"] == NOT_CHECKED for r in email_checker.check_emails("no addresses here", None))


def test_syntax():
    assert email_checker.check_syntax(["good@example.com"])["status"] == VERIFIED
    assert email_checker.check_syntax(["bad..dots@example.com"])["status"] == FAILED


def test_free_provider():
    assert email_checker.check_free_provider(["hr@gmail.com"])["status"] == WARNING
    assert email_checker.check_free_provider(["hr@acme.com"])["status"] == VERIFIED


def test_disposable_is_high_severity():
    result = email_checker.check_disposable(["x@mailinator.com"])
    assert result["status"] == WARNING and severity_of(result) == "high"
    assert email_checker.check_disposable(["x@acme.com"])["status"] == VERIFIED


def test_domain_match_uses_registered_domain():
    assert email_checker.check_domain_match(["hr@mail.acme.co.uk"], "https://careers.acme.co.uk/j")["status"] == VERIFIED


def test_domain_mismatch():
    assert email_checker.check_domain_match(["hr@other.com"], "https://acme.com")["status"] == WARNING


def test_domain_match_without_url_or_on_job_board():
    assert email_checker.check_domain_match(["hr@acme.com"], None)["status"] == NOT_CHECKED
    assert email_checker.check_domain_match(["hr@acme.com"], "https://www.linkedin.com/jobs/1")["status"] == NOT_CHECKED


def test_email_mx(monkeypatch):
    monkeypatch.setattr(net, "mx_records", lambda d: ["mx.a.com"])
    assert email_checker.check_mx(["x@a.com"])["status"] == VERIFIED

    def not_found(domain):
        raise net.HostNotFound(domain)

    monkeypatch.setattr(net, "mx_records", not_found)
    assert email_checker.check_mx(["x@a.com"])["status"] == FAILED


# ----- Scraper -----

LONG_PAGE = "<html><body><script>skip()</script><p>" + ("We are hiring engineers for this role. Experience with skills required. " * 30) + "</p></body></html>"


def test_scrape_success_removes_scripts():
    text, result = scraper.extract_job_text(fetched(text=LONG_PAGE))
    assert result["status"] == VERIFIED
    assert "We are hiring" in text and "skip()" not in text


@pytest.mark.parametrize("status", [403, 429, 999])
def test_scrape_block_status_asks_for_paste(status):
    text, result = scraper.extract_job_text(fetched(status=status))
    assert text == "" and result["status"] == NOT_CHECKED
    assert "paste" in result["details"]


def test_scrape_login_wall_detected():
    page = "<html><body>" + ("Sign in to continue to view this job. " * 8) + "</body></html>"
    assert scraper.extract_job_text(fetched(text=page))[1]["status"] == NOT_CHECKED


def test_long_ad_mentioning_captcha_is_not_a_block():
    page = "<p>" + ("Maintain our captcha service for customers. This position requires experience and strong skills. " * 60) + "</p>"
    assert scraper.extract_job_text(fetched(text=page))[1]["status"] == VERIFIED


def test_scrape_short_or_missing_page():
    assert scraper.extract_job_text(fetched(text="<p>tiny</p>"))[1]["status"] == NOT_CHECKED
    assert scraper.extract_job_text(None)[1]["status"] == NOT_CHECKED
