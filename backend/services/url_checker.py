"""URL checks: format, shorteners, IP hosts, TLDs, DNS, reachability, HTTPS, SSL."""

from __future__ import annotations

import ipaddress
import re
import socket
import ssl
from datetime import datetime, timezone
from urllib.parse import urlsplit

import requests

import config
from services import net
from services.result import FAILED, NOT_CHECKED, VERIFIED, WARNING, make_result

HOST_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$", re.IGNORECASE)
NUMERIC_HOST_RE = re.compile(r"^(0x[0-9a-f]+|\d+)$", re.IGNORECASE)

NETWORK_CHECKS = ("url_dns", "url_reachable", "url_redirects", "url_https", "url_ssl")
STATIC_CHECKS = ("url_shortener", "url_ip_address", "url_tld")


def is_ip_host(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return bool(NUMERIC_HOST_RE.match(host))


def check_format(url: str):
    """Check the shape of the URL only. This says nothing about the site."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        _ = parts.port  # Reading .port raises ValueError for an invalid port.
    except ValueError:
        return make_result("url_format", FAILED, "The URL is malformed.", {"url": url}, "medium")
    if parts.scheme not in ("http", "https"):
        return make_result("url_format", FAILED, "The URL must start with http:// or https://.", {"url": url}, "medium")
    if not (is_ip_host(host) or HOST_RE.match(host)):
        return make_result("url_format", FAILED, "The URL does not contain a well-formed host name.", {"url": url}, "medium")
    return make_result("url_format", VERIFIED, "Format valid. This confirms only the format of the URL.", {"host": host})


def check_shortener(host: str):
    if net.registered_domain(host) in config.URL_SHORTENERS or host.lower() in config.URL_SHORTENERS:
        return make_result("url_shortener", WARNING, f"{host} is a URL shortener, which hides the real destination.", {"host": host}, "medium")
    return make_result("url_shortener", VERIFIED, "The host is not on the URL shortener list.", {"host": host})


def check_ip_host(host: str):
    if is_ip_host(host):
        return make_result("url_ip_address", WARNING, "The URL uses a bare IP address instead of a domain name.", {"host": host}, "medium")
    return make_result("url_ip_address", VERIFIED, "The URL uses a domain name, not an IP address.", {"host": host})


def check_tld(host: str):
    tld = host.rsplit(".", 1)[-1].lower()
    if is_ip_host(host):
        return make_result("url_tld", NOT_CHECKED, "An IP address has no top-level domain.", {"host": host})
    if tld in config.SUSPICIOUS_TLDS:
        return make_result("url_tld", WARNING, f"The .{tld} ending is frequently associated with abuse. This is a weak signal.", {"tld": tld}, "low")
    return make_result("url_tld", VERIFIED, f"The .{tld} ending is not on the suspicious list.", {"tld": tld})


def check_dns(host: str):
    try:
        addresses = net.resolve_host(host)
    except net.HostNotFound:
        # High severity: a link to a site that does not exist cannot lead to a real job.
        return make_result("url_dns", FAILED, f"{host} does not exist: the domain does not resolve in DNS.", {"host": host}, "high")
    except net.LookupUnavailable as error:
        return make_result("url_dns", NOT_CHECKED, "DNS lookup could not be completed.", {"reason": str(error)})
    return make_result("url_dns", VERIFIED, f"{host} resolves in DNS.", {"addresses": addresses[:5]})


def check_https(url: str):
    if urlsplit(url).scheme == "https":
        return make_result("url_https", VERIFIED, "The URL uses HTTPS.", {})
    return make_result("url_https", WARNING, "The URL uses unencrypted HTTP.", {}, "low")


def check_ssl(host: str, port: int = 443):
    """Open a TLS connection with full certificate and hostname verification."""
    try:
        net.assert_public_host(host)
        context = ssl.create_default_context()
        with socket.create_connection((host, port), timeout=config.NETWORK_TIMEOUT_SECONDS) as raw:
            with context.wrap_socket(raw, server_hostname=host) as tls:
                certificate = tls.getpeercert()
    except ssl.SSLCertVerificationError as error:
        return make_result("url_ssl", FAILED, "The SSL certificate is not valid for this site.", {"reason": error.verify_message}, "medium")
    except net.HostNotFound:
        return make_result("url_ssl", NOT_CHECKED, "The host does not resolve, so SSL could not be tested.", {})
    except (net.LookupUnavailable, net.BlockedAddress, OSError, ssl.SSLError) as error:
        return make_result("url_ssl", NOT_CHECKED, "The SSL check could not be completed.", {"reason": type(error).__name__})

    expires = datetime.fromtimestamp(ssl.cert_time_to_seconds(certificate["notAfter"]), tz=timezone.utc)
    issuer = dict(item[0] for item in certificate.get("issuer", ()))
    return make_result(
        "url_ssl", VERIFIED, "The SSL certificate is valid. A valid certificate does not show who runs the site.",
        {"issuer": issuer.get("organizationName", "unknown"), "expires": expires.date().isoformat()},
    )


def check_reachable_and_redirects(url: str):
    """Fetch the page. Returns (reachable result, redirects result, FetchResult or None)."""
    def both_not_checked(message, reason):
        return (
            make_result("url_reachable", NOT_CHECKED, message, {"reason": reason}),
            make_result("url_redirects", NOT_CHECKED, message, {"reason": reason}),
            None,
        )

    try:
        fetched = net.safe_fetch(url)
    except net.BlockedAddress:
        return both_not_checked("This address is private or non-public, so it was not contacted.", "blocked_for_safety")
    except net.HostNotFound:
        return both_not_checked("The host does not resolve, so it could not be contacted.", "host_not_found")
    except requests.exceptions.SSLError:
        return both_not_checked("The site could not be reached securely because of an SSL error.", "ssl_error")
    except requests.TooManyRedirects:
        result = make_result("url_redirects", WARNING, "The URL redirected too many times.", {}, "medium")
        return make_result("url_reachable", NOT_CHECKED, "Stopped after too many redirects.", {}), result, None
    except (requests.RequestException, net.LookupUnavailable, OSError) as error:
        return both_not_checked("The site could not be contacted in time.", type(error).__name__)

    code = fetched.status_code
    if code < 400:
        reachable = make_result("url_reachable", VERIFIED, f"The site responded with HTTP {code}.", {"status": code})
    elif code in (401, 403, 429, 503, 999):
        reachable = make_result("url_reachable", NOT_CHECKED, f"The site refused automated access (HTTP {code}).", {"status": code})
    else:
        reachable = make_result("url_reachable", FAILED, f"The site responded with HTTP {code}.", {"status": code}, "low")

    evidence = {"chain": fetched.hops, "final_url": fetched.final_url}
    start, end = net.registered_domain(url), net.registered_domain(fetched.final_url)
    if len(fetched.hops) == 1:
        redirects = make_result("url_redirects", VERIFIED, "No redirects were followed.", evidence)
    elif config.SAME_OWNER_REDIRECTS.get(start) == end:
        redirects = make_result("url_redirects", VERIFIED, f"The short link opens {end}, which is run by the same company.", evidence)
    elif start != end:
        redirects = make_result("url_redirects", WARNING, f"The URL redirects to a different domain: {end}.", evidence, "medium")
    else:
        redirects = make_result("url_redirects", VERIFIED, "Redirects stay on the same domain.", evidence)
    return reachable, redirects, fetched


def check_url(url: str):
    """Run every URL check. Returns (list of results, FetchResult or None)."""
    format_result = check_format(url)
    if format_result["status"] == FAILED:
        skipped = [
            make_result(name, NOT_CHECKED, "Skipped because the URL format is invalid.", {})
            for name in (*STATIC_CHECKS, *NETWORK_CHECKS)
        ]
        return [format_result, *skipped], None

    host = urlsplit(url).hostname
    results = [format_result, check_shortener(host), check_ip_host(host), check_tld(host), check_https(url)]

    dns_result = check_dns(host)
    results.append(dns_result)
    if dns_result["status"] == FAILED:
        reason = "Skipped because the host does not resolve."
        results += [make_result(name, NOT_CHECKED, reason, {}) for name in ("url_reachable", "url_redirects", "url_ssl")]
        return results, None

    reachable, redirects, fetched = check_reachable_and_redirects(url)
    results += [reachable, redirects]
    if urlsplit(url).scheme == "https":
        results.append(check_ssl(host, urlsplit(url).port or 443))
    else:
        results.append(make_result("url_ssl", NOT_CHECKED, "The URL does not use HTTPS, so there is no certificate to test.", {}))
    return results, fetched
