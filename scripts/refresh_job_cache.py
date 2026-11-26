"""Save a real response from the job APIs for offline demos.

Run from the project root:  python scripts/refresh_job_cache.py
The app labels anything loaded from this file "cached sample".
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from services import recommender  # noqa: E402


def main() -> int:
    listings, status = recommender.fetch_live_listings()
    print(f"Source status: {status}; listings: {len(listings)}")
    if not listings:
        print("No listings were fetched, so the existing sample was left unchanged.", file=sys.stderr)
        return 1
    payload = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "sources": status, "listings": listings}
    recommender.CACHED_SAMPLE_PATH.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {recommender.CACHED_SAMPLE_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
