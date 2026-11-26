"""Download fake_job_postings.csv from Kaggle's public URL and verify it.

No Kaggle account or API token is used. If the download fails, the script
prints exactly where to place a manually downloaded copy. It never creates
substitute data.

Run from the project root:  python scripts/download_dataset.py
"""

from __future__ import annotations

import argparse
import hashlib
import io
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

DOWNLOAD_URL = (
    "https://www.kaggle.com/api/v1/datasets/download/"
    "shivamb/real-or-fake-fake-jobposting-prediction"
)
PAGE_URL = "https://www.kaggle.com/datasets/shivamb/real-or-fake-fake-jobposting-prediction"
CSV_NAME = "fake_job_postings.csv"
# SHA-256 of the copy used for this project (downloaded 2026-11-08).
EXPECTED_SHA256 = "59253295129d8b6a27607f9904f7d4ddf4dbb0ee35e079c7eb51b58b5e62bf60"
DEFAULT_DEST = Path(__file__).resolve().parents[1] / "ml" / "data" / "raw" / CSV_NAME


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manual_steps(dest: Path) -> str:
    return (
        f"Download the dataset manually from {PAGE_URL}\n"
        f"then unzip it and place {CSV_NAME} at: {dest}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST, help="where to save the CSV")
    dest = parser.parse_args().dest

    if dest.exists() and sha256_of(dest.read_bytes()) == EXPECTED_SHA256:
        print(f"Already present and verified: {dest}")
        return 0

    print(f"Downloading {DOWNLOAD_URL}")
    try:
        request = urllib.request.Request(DOWNLOAD_URL, headers={"User-Agent": "jobshield-ai-setup"})
        with urllib.request.urlopen(request, timeout=120) as response:
            archive = response.read()
        # Read only the one expected member, so nothing else in the zip is written to disk.
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            csv_bytes = zipped.read(CSV_NAME)
    except (urllib.error.URLError, TimeoutError, zipfile.BadZipFile, KeyError) as error:
        print(f"Download failed: {error}\n{manual_steps(dest)}", file=sys.stderr)
        return 1

    actual = sha256_of(csv_bytes)
    if actual != EXPECTED_SHA256:
        print(
            f"Checksum mismatch: expected {EXPECTED_SHA256}, got {actual}. File not saved.\n"
            "The published dataset may have changed; ask the team before using it.",
            file=sys.stderr,
        )
        return 1

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(csv_bytes)
    print(f"Saved and verified: {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
