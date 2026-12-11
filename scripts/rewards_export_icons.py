"""Developer tool: ship the Ritual uniques your client has identified, so new installs know them.

    python scripts/rewards_export_icons.py            # add uniques the repo doesn't have yet
    python scripts/rewards_export_icons.py --dry-run  # only list them
    python scripts/rewards_export_icons.py --replace  # also overwrite pictures already shipped

Reward Prices learns a Ritual unique the first time it sees one (hover + copy) and keeps its
picture in %APPDATA%\\MultiTool\\rewards_icons\\. This copies those pictures into
multitool/data/rewards/icons/, which every client loads at start-up. Commit and push that folder
afterwards, for example:

    git add multitool/data/rewards/icons && git commit -m "Reward Prices: ship identified uniques"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", type=Path, help="learned pictures folder "
                    "(default: %%APPDATA%%\\MultiTool\\rewards_icons)")
    ap.add_argument("--replace", action="store_true", help="overwrite uniques already in the repo")
    ap.add_argument("--dry-run", action="store_true", help="list what would be added, change nothing")
    args = ap.parse_args()

    from multitool.core import paths
    from multitool.tools.rewards import icons
    src = args.source or paths.app_data_dir() / "rewards_icons"
    learned = {e["name"] for e in icons.read_index(src)
               if e.get("kind", "unique") == "unique" and (src / e["file"]).is_file()}
    if not learned:
        print(f"No learned uniques in {src}. Uniques are only learned while Reward Prices'"
              " \"Uniques in Ritual windows\" setting is not Ignore.")
        return 0
    if args.dry_run:
        new = icons.export_learned(src, icons.BUNDLED, replace=args.replace, dry_run=True)
        print(f"{len(new)} of {len(learned)} learned uniques would be added to {icons.BUNDLED}:")
        for name in new:
            print(f"  {name}")
        return 0
    added = icons.export_learned(src, icons.BUNDLED, replace=args.replace)
    print(f"Added {len(added)} unique(s) to {icons.BUNDLED} "
          f"({len(icons.read_index(icons.BUNDLED))} shipped in all).")
    for name in added:
        print(f"  {name}")
    if added:
        print("Commit and push multitool/data/rewards/icons to ship them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
