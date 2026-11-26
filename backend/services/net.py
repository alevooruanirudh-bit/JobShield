"""Network helpers shared by the checkers.

Users can submit any URL, so the server must never be tricked into fetching
its own internal addresses (an attack known as SSRF). safe_fetch() validates
the host before the first request and again before every redirect.
"""

from __future__ import annotations

import codecs
import re
import ipaddress
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

import dns.exception
import dns.resolver
import requests
import tldextract

import config

# Use the suffix list bundled with tldextract, so parsing never needs the network.
_extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)


class HostNotFound(Exception):
    """DNS answered that the name does not exist."""


class LookupUnavailable(Exception):
    """DNS could not answer: timeout, no network, or broken name server."""


class BlockedAddress(Exception):
    """The host points at a private or otherwise non-public address."""


@dataclass
class FetchResult:
    final_url: str
    status_code: int
    content_type: str
    text: str
    hops: list = field(default_factory=list)
    rendered: bool = False  # True when a headless browser ran the page's JavaScript first.


def registered_domain(host_or_url: str) -> str:
    """Return e.g. 'example.co.uk' for 'jobs.example.co.uk'; '' if there is none."""
    return _extract(host_or_url).top_domain_under_public_suffix or ""


def urlsplit_host(url: str) -> str:
    return urlsplit(url).hostname or ""


def _resolver() -> dns.resolver.Resolver:
    resolver = dns.resolver.Resolver()
    resolver.lifetime = config.NETWORK_TIMEOUT_SECONDS
    return resolver


def resolve_host(host: str) -> list[str]:
    """Return the IP addresses of a host using A and AAAA records."""
    try:
        return [str(ipaddress.ip_address(host))]
    except ValueError:
        pass

    resolver = _resolver()
    addresses, name_exists = [], False
    for record_type in ("A", "AAAA"):
        try:
            addresses += [answer.to_text() for answer in resolver.resolve(host, record_type)]
            name_exists = True
        except dns.resolver.NXDOMAIN as error:
            raise HostNotFound(host) from error
        except dns.resolver.NoAnswer:
            name_exists = True
        except (dns.exception.Timeout, dns.resolver.NoNameservers, OSError) as error:
            if not addresses:
                raise LookupUnavailable(str(type(error).__name__)) from error
    if not addresses and name_exists:
        raise HostNotFound(host)
    return addresses


def mx_records(domain: str) -> list[str]:
    """Return the mail servers of a domain, raising the lookup errors above."""
    try:
        answers = _resolver().resolve(domain, "MX")
        return sorted(answer.exchange.to_text().rstrip(".") for answer in answers)
    except dns.resolver.NoAnswer:
        return []
    except dns.resolver.NXDOMAIN as error:
        raise HostNotFound(domain) from error
    except (dns.exception.Timeout, dns.resolver.NoNameservers, OSError) as error:
        raise LookupUnavailable(str(type(error).__name__)) from error


def is_public_address(address: str) -> bool:
    return ipaddress.ip_address(address).is_global


def assert_public_host(host: str) -> list[str]:
    """Raise BlockedAddress unless every address of the host is public."""
    addresses = resolve_host(host)
    if not all(is_public_address(address) for address in addresses):
        raise BlockedAddress(host)
    return addresses


def safe_fetch(url: str) -> FetchResult:
    """GET a URL, following redirects by hand so each hop can be validated.

    Known limit: DNS could change between our check and the request itself.
    That is acceptable for a demo; a production system would pin the address.
    """
    deadline = time.monotonic() + 3 * config.NETWORK_TIMEOUT_SECONDS
    hops, current = [], url
    headers = {"User-Agent": config.USER_AGENT, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}

    for _ in range(config.MAX_REDIRECTS + 1):
        parts = urlsplit(current)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise BlockedAddress(current)
        assert_public_host(parts.hostname)

        with requests.get(current, headers=headers, timeout=config.NETWORK_TIMEOUT_SECONDS, allow_redirects=False, stream=True) as response:
            hops.append({"url": current, "status": response.status_code})
            if response.is_redirect:
                current = urljoin(current, response.headers["location"])
                continue

            body = bytearray()
            for chunk in response.iter_content(chunk_size=65_536):
                body += chunk
                if len(body) >= config.MAX_PAGE_BYTES or time.monotonic() > deadline:
                    break
            # The body has been streamed, so requests cannot guess its encoding afterwards.
            # Without a charset in the header, requests assumes Latin-1, which garbles
            # modern pages ("â€”" for "—"). The page's own <meta charset>, then UTF-8, is used instead.
            content_type = response.headers.get("content-type", "")
            declared = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", bytes(body[:4096]), re.I)
            encoding = response.encoding if "charset=" in content_type.lower() else (declared.group(1).decode() if declared else "utf-8")
            try:
                codecs.lookup(encoding or "utf-8")
                encoding = encoding or "utf-8"
            except LookupError:  # The server named an encoding that does not exist.
                encoding = "utf-8"
            return FetchResult(
                final_url=current,
                status_code=response.status_code,
                content_type=response.headers.get("content-type", ""),
                text=bytes(body).decode(encoding, errors="replace"),
                hops=hops,
            )
    raise requests.TooManyRedirects(f"More than {config.MAX_REDIRECTS} redirects")


def run_with_timeout(function, *args, timeout=config.NETWORK_TIMEOUT_SECONDS):
    """Run a blocking call that has no timeout option of its own (such as WHOIS)."""
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(function, *args)
    try:
        return future.result(timeout=timeout)
    except FutureTimeout as error:
        raise TimeoutError(f"No answer within {timeout} seconds") from error
    finally:
        executor.shutdown(wait=False)
