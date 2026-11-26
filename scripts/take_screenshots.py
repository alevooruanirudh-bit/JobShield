"""Start the real app, walk through it in a browser, and capture every screen.

Run from the project root:  python scripts/take_screenshots.py
A temporary database is used so your own analysis history is not changed.
Requires: playwright install chromium, and npm install in frontend/.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "screenshots"
FRONTEND_URL = "http://127.0.0.1:5173"
BACKEND_URL = "http://127.0.0.1:5057/api/health"
# example.com is reserved for documentation, so it is a stable link to demonstrate.
DEMO_URL = "https://www.example.com/"
DEMO_PASSWORD = "demo-password-123"
PHONE_WIDTH = {"width": 390, "height": 800}


def wait_for(url: str, name: str, seconds: int = 90) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=2).close()
            return
        except (urllib.error.URLError, OSError):
            time.sleep(0.5)
    raise SystemExit(f"{name} did not start at {url}")


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    temp_dir = tempfile.mkdtemp(prefix="jobshield-screens-")
    backend_env = {**os.environ, "DATABASE_URL": f"sqlite:///{temp_dir}/demo.sqlite3"}
    npm = shutil.which("npm") or "npm"

    processes = [
        subprocess.Popen([sys.executable, "-m", "flask", "run", "--host", "127.0.0.1"], cwd=ROOT / "backend", env=backend_env),
        subprocess.Popen([npm, "run", "dev", "--", "--host", "127.0.0.1", "--strictPort"], cwd=ROOT / "frontend"),
    ]
    try:
        wait_for(BACKEND_URL, "Backend")
        wait_for(FRONTEND_URL, "Frontend")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            capture_all(page)
            check_accounts_are_private(browser)
            browser.close()
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            process.wait(timeout=15)
        shutil.rmtree(temp_dir, ignore_errors=True)


def shoot(page, name: str) -> None:
    page.wait_for_timeout(350)  # Let charts and fonts finish drawing.
    page.screenshot(path=str(OUTPUT / name), full_page=True)
    print(f"Saved docs/screenshots/{name}")


def analyze_sample(page, button: str, url: str = "") -> None:
    page.goto(f"{FRONTEND_URL}/analyze")
    page.get_by_role("button", name=button).click()
    if url:
        page.fill("#url", url)


def fill_registration(page, name: str, email: str) -> None:
    page.fill("#name", name)
    page.fill("#email", email)
    page.fill("#password", DEMO_PASSWORD)
    page.fill("#confirm", DEMO_PASSWORD)


def capture_all(page) -> None:
    page.goto(FRONTEND_URL)
    page.wait_for_selector(".tile-value")
    page.wait_for_selector(".recharts-bar-rectangle")
    shoot(page, "01_home.png")

    page.goto(f"{FRONTEND_URL}/models")
    page.wait_for_selector(".in-use-name")
    page.wait_for_selector(".recharts-bar-rectangle")
    shoot(page, "08_model_performance.png")

    page.goto(f"{FRONTEND_URL}/login")
    page.wait_for_selector("#password")
    shoot(page, "00b_login.png")
    check_phone_width(page, ("/login", "/register"))
    page.set_viewport_size({"width": 1280, "height": 800})

    page.goto(f"{FRONTEND_URL}/register")
    fill_registration(page, "Demo Student", "demo.student@example.com")
    shoot(page, "00a_register.png")
    page.get_by_role("button", name="Create account").click()
    page.wait_for_url("**/analyze")

    analyze_sample(page, "Genuine sample", DEMO_URL)
    shoot(page, "02_analyze.png")

    page.get_by_role("button", name="Run analysis").click()
    page.wait_for_selector(".verdict", timeout=90_000)
    shoot(page, "03_result_genuine.png")

    page.get_by_role("link", name="See the full risk report").click()
    page.wait_for_selector(".checks")
    shoot(page, "04_risk_report_genuine.png")

    page.goto(f"{FRONTEND_URL}/result/1")
    page.wait_for_selector(".layers")
    page.get_by_role("link", name="Find similar jobs").first.click()
    page.wait_for_selector("#skill-input")
    for skill in ("Python", "SQL", "AWS"):
        page.fill("#skill-input", skill)
        page.press("#skill-input", "Enter")
    shoot(page, "05_skills.png")

    page.get_by_role("button", name="Find matching jobs").click()
    page.wait_for_selector(".job, .banner", timeout=60_000)
    page.wait_for_selector(".job", timeout=60_000)
    shoot(page, "06_recommendations.png")

    analyze_sample(page, "Fake sample")
    page.get_by_role("button", name="Run analysis").click()
    page.wait_for_selector(".verdict", timeout=90_000)
    shoot(page, "03b_result_fake.png")
    page.get_by_role("link", name="See the full risk report").click()
    page.wait_for_selector(".checks")
    shoot(page, "04b_risk_report_fake.png")

    page.goto(f"{FRONTEND_URL}/history")
    page.wait_for_selector(".history")
    shoot(page, "07_history.png")

    check_phone_width(page, ("/", "/models", "/analyze", "/result/1", "/report/1", "/skills/1", "/recommendations/1?skills=Python|SQL", "/history"))


def check_accounts_are_private(browser) -> None:
    """Check in the real interface that a second user cannot see the first user's work."""
    context = browser.new_context()  # Separate cookies, like a different person's browser.
    page = context.new_page()

    page.goto(f"{FRONTEND_URL}/history")
    page.wait_for_url("**/login")
    print("Logged-out visitor sent to login: OK")

    # Following the link keeps the page the visitor originally asked for.
    page.get_by_role("link", name="Create an account").click()
    fill_registration(page, "Second Student", "second.student@example.com")
    page.get_by_role("button", name="Create account").click()
    page.wait_for_url("**/history")
    page.wait_for_load_state("networkidle")
    assert page.locator(".history tbody tr").count() == 0, "Second user can see another user's history"
    print("Second user's history is empty: OK")

    page.goto(f"{FRONTEND_URL}/report/1")
    page.wait_for_selector(".state-error")
    assert page.locator(".checks").count() == 0, "Second user can open another user's report"
    print("Second user cannot open the first user's report: OK")

    page.get_by_role("button", name="Log out").click()
    page.wait_for_function("location.pathname === '/'")
    page.goto(f"{FRONTEND_URL}/history")
    page.wait_for_url("**/login")
    print("Log out ends access: OK")
    context.close()


def check_phone_width(page, routes) -> None:
    """Report any screen that scrolls sideways at phone width."""
    page.set_viewport_size(PHONE_WIDTH)
    for route in routes:
        page.goto(f"{FRONTEND_URL}{route}")
        page.wait_for_load_state("networkidle")
        extra = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        print(f"Phone width {route}: {'OK' if extra <= 0 else f'overflows by {extra}px'}")


if __name__ == "__main__":
    main()
