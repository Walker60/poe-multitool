"""Refresh the bundled waystone/tablet/relic modifier lists from data.poe.re."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from multitool.tools.regex import moddata  # noqa: E402

if __name__ == "__main__":
    data = moddata.download()
    moddata.save(data, moddata.BUNDLED_DIR)
    print(f"patch {data['patch']}: " + ", ".join(f"{len(data[k])} {k}" for k in moddata.KINDS))
