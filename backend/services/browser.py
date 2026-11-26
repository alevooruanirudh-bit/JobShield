"""Open a page in a headless browser, for sites that build their content with JavaScript.

Many modern job sites send an almost empty page and fill it in with JavaScript, so a
plain download finds no job text. Chromium runs that JavaScript, as anyone's browser does.

The browser announces itself with the project's own name and starts with no cookies or
logins. It is used only when a page loaded normally but came back empty. It is never
used to get past a site that refused access.

Users can submit any address, so every request the page makes is checked first, and
anything aimed at a private or internal address is cancelled (see net.py on SSRF).
"""

from __future__ import annotations

from urllib.parse import urlsplit

import config
from services import net
from services.net import FetchResult

# Pictures and fonts add nothing to the text and only slow the page down.
SKIPPED_RESOURCES = {"image", "media", "font"}
LOOKUP_ERRORS = (net.BlockedAddress, net.HostNotFound, net.LookupUnavailable, OSError, ValueError)


def _is_allowed(url: str, checked_hosts: dict[str, bool]) -> bool:
    """Allow only public web addresses, remembering each host so it is looked up once."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    host = parts.hostname
    if host not in checked_hosts:
        try:
            net.assert_public_host(host)
            checked_hosts[host] = True
        except LOOKUP_ERRORS:
            checked_hosts[host] = False
    return checked_hosts[host]


def render_page(url: str) -> FetchResult | None:
    """Return the page as it looks after JavaScript has run, or None if that failed."""
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import TimeoutError as PlaywrightTimeout
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None

    checked_hosts: dict[str, bool] = {}

    def guard(route) -> None:
        request = route.request
        if request.resource_type in SKIPPED_RESOURCES or not _is_allowed(request.url, checked_hosts):
            route.abort()
        else:
            route.continue_()

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                context = browser.new_context(user_agent=config.USER_AGENT, accept_downloads=False, service_workers="block")
                context.route("**/*", guard)
                page = context.new_page()
                response = page.goto(url, wait_until="domcontentloaded", timeout=config.RENDER_TIMEOUT_SECONDS * 1000)
                if response is None:
                    return None
                try:
                    # Give the page's scripts a moment to fetch the job. Busy pages never go quiet, which is fine.
                    page.wait_for_load_state("networkidle", timeout=config.RENDER_SETTLE_SECONDS * 1000)
                except PlaywrightTimeout:
                    pass
                return FetchResult(
                    final_url=page.url,
                    status_code=response.status,
                    content_type="text/html",
                    text=page.content()[: config.MAX_PAGE_BYTES],
                    rendered=True,
                )
            finally:
                browser.close()
    except PlaywrightError:  # Browser not installed, page crashed, navigation cancelled or timed out.
        return None
