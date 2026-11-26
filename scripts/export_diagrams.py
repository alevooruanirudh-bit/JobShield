"""Render every Mermaid block in docs/ARCHITECTURE.md to a PNG in docs/diagrams/.

Run from the project root:  python scripts/export_diagrams.py
Needs internet access once, to load the Mermaid library.
"""

import re
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "ARCHITECTURE.md"
OUTPUT = ROOT / "docs" / "diagrams"
MERMAID_JS = "https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.min.js"
# Each Mermaid block must follow a heading; the heading names the image.
BLOCK_RE = re.compile(r"^## (?P<title>.+?)\n(?:.*?\n)*?```mermaid\n(?P<body>[\s\S]*?)```", re.M)


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    blocks = list(BLOCK_RE.finditer(SOURCE.read_text(encoding="utf-8")))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1600, "height": 1200}, device_scale_factor=2)
        page.set_content("<html><body style='background:#fff;margin:24px'><div id='out' style='display:inline-block'></div></body></html>")
        page.add_script_tag(url=MERMAID_JS)
        page.evaluate("mermaid.initialize({startOnLoad:false, theme:'neutral'})")
        for number, block in enumerate(blocks, start=1):
            page.evaluate(
                "async ([id, text]) => { const r = await mermaid.render(id, text); document.getElementById('out').innerHTML = r.svg; }",
                [f"d{number}", block["body"]],
            )
            name = f"{number:02d}_{slug(block['title'])}.png"
            page.locator("#out").screenshot(path=str(OUTPUT / name))
            print(f"Saved docs/diagrams/{name}")
        browser.close()


if __name__ == "__main__":
    main()
