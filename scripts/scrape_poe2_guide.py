"""Regenerate multitool/data/poe2_campaign.json from the live guide site.

Usage:  python scripts/scrape_poe2_guide.py [--from-fixtures]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from multitool.tools.campaign.scraper import BASE_URL, build_guide, fetch  # noqa: E402


def main() -> int:
    get = None
    if "--from-fixtures" in sys.argv:
        fixtures = ROOT / "tests" / "fixtures"
        get = lambda url: (fixtures / url.rsplit("/", 1)[1]).read_text(encoding="utf-8")  # noqa: E731
    guide = build_guide(get or fetch)
    out = ROOT / "multitool" / "data" / "poe2_campaign.json"
    tmp = out.with_suffix(".tmp")        # a failed write never leaves a half-written guide
    tmp.write_text(json.dumps(guide, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(out)
    steps = sum(1 for s in guide["sections"] for i in s["items"] if i["kind"] == "step")
    print(f"Wrote {out} ({len(guide['sections'])} zones, {steps} steps) from {BASE_URL}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
