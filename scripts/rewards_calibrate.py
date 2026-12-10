"""Developer tool: check Reward Prices against a screenshot (for example after a game patch).

    python scripts/rewards_calibrate.py tests/fixtures/rewards/ritual_1.png
    python scripts/rewards_calibrate.py tests/fixtures/rewards/remnant_1.png

Prints the OCR lines with their positions in u (the units of multitool/data/rewards/layout.json),
what was detected, and writes <picture>.check.png with the anchor, grid / panel and every reward
outlined. Edit layout.json until the outlines fit. End users never run this: the layout ships
with the app.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("picture")
    args = ap.parse_args()

    from PySide6.QtGui import QColor, QPainter, QPen
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])   # noqa: F841 (Qt scales the images)
    from multitool.core import capture, ocr
    from multitool.tools.rewards import detect

    frame = capture.load(args.picture)
    h, w = frame.shape[:2]
    layout = detect.load_layout()
    lines = ocr.recognize(frame, max(1.0, 1440 / h))
    anchor = detect.find_anchor(lines, layout, h)
    print(f"frame {w}x{h}")
    if anchor is None:
        print("No reward window found. OCR lines:")
        for ln in lines:
            print(f"  {ln.text!r:50} at {ln.rect} height {ln.height:.1f}")
        return 1
    u, t = anchor.u, anchor.title.rect
    print(f"{anchor.kind}: anchor {anchor.title.text!r} at {t}, u = {u:.3f} px")
    print("lines in u from the anchor (dx from its centre, dy from its top):")
    cx = t.x + t.w / 2
    for ln in lines:
        r = ln.rect
        print(f"  {ln.text!r:50} dx {(r.x + r.w / 2 - cx) / u:7.1f}  dy {(r.y - t.y) / u:7.1f}  "
              f"w {r.w / u:6.1f}  h {r.h / u:5.1f}")

    outlines = [(t, "#ffd060")]
    if anchor.kind == detect.RITUAL:
        spec = layout.windows[detect.RITUAL]
        rough = detect.ritual_grid(anchor, layout)
        grid = detect.refine_grid(frame, rough)
        print(f"grid from the anchor at ({rough.x:.1f}, {rough.y:.1f}) cell {rough.cell:.2f}; "
              f"locked onto its lines at ({grid.x:.1f}, {grid.y:.1f}) cell {grid.cell:.2f}")
        items = detect.ritual_items(frame, grid, detect.load_corners(layout), float(spec["corner"]),
                                    grid.cell / spec["cell"])
        print(f"{len(items)} items:")
        for it in items:
            r = it.rect
            print(f"  col {round((r.x - grid.x) / grid.cell)} row {round((r.y - grid.y) / grid.cell)}"
                  f"  {round(r.w / grid.cell)}x{round(r.h / grid.cell)}"
                  f"  {'unique' if it.ornamented else 'stackable'}")
        outlines.append((grid.cell_rect(0, 0, grid.cols, grid.rows), "#60a0ff"))
        outlines += [(it.rect, "#70e080") for it in items]
    else:
        panel = anchor.panel(layout, w, h)
        outlines.append((panel, "#60a0ff"))
        crop = frame[panel.y:panel.bottom, panel.x:panel.right]
        for ln in ocr.recognize(crop, min(3.0, max(1.0, 2.0 / u))):
            kind = ("skipped (generic)" if detect.is_generic(ln.text) else
                    f"skill gem {detect.skill_reward(ln.text)}" if detect.skill_reward(ln.text) else
                    repr(detect.split_count(ln.text)))
            print(f"  panel text {ln.text!r:45} -> {kind}")
            outlines.append((detect.Rect(ln.rect.x + panel.x, ln.rect.y + panel.y, ln.rect.w, ln.rect.h),
                             "#70e080"))

    img = capture.to_qimage(frame)
    p = QPainter(img)
    for rect, colour in outlines:
        p.setPen(QPen(QColor(colour), max(2, round(1.5 * u))))
        p.drawRect(rect.x, rect.y, rect.w, rect.h)
    p.end()
    out = Path(args.picture).with_suffix(".check.png")
    img.save(str(out))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
