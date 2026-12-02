"""Convert the guide's class-based HTML to inline styles Qt rich text understands."""
from __future__ import annotations

import re

COLORS = {
    "npc": "#7fc8ff",
    "boss": "#ff7a6b",
    "loc": "#f2d27a",
    "item": "#c79bff",
    "skip": "#8a8f98",
    "wp": "#7fe0b0",
    "label": "#e8b45a",
    "cue-title": "#ffffff",
}
TAG_COLORS = {  # reward-tag variants -> (fg, bg)
    "perm": ("#0f2a14", "#6fd08a"),
    "optional": ("#202020", "#9aa3ad"),
    "choice": ("#2a1a00", "#f0b860"),
    "gem": ("#08222c", "#62c6e8"),
    "craft": ("#2a1402", "#e59b5c"),
    "asc": ("#24103a", "#c49af0"),
    "": ("#1a1a1a", "#b8bec6"),
}

_TAG_RE = re.compile(r'<(/?)(span|strong|em|b|i)(?: class="([^"]*)")?>')


def _style_for(tag: str, classes: list[str]) -> str:
    styles: list[str] = []
    if "reward-tag" in classes:
        variant = next((c for c in classes if c in TAG_COLORS and c), "")
        fg, bg = TAG_COLORS[variant]
        return f"color:{fg}; background-color:{bg}; font-size:small; font-weight:600;"
    for c in classes:
        if c in COLORS:
            styles.append(f"color:{COLORS[c]};")
    if tag in ("strong", "b") or "label" in classes or "cue-title" in classes:
        styles.append("font-weight:600;")
    if tag in ("em", "i") or "skip" in classes:
        styles.append("font-style:italic;")
    return " ".join(styles)


def to_qt_html(html: str) -> str:
    stack: list[str] = []  # text to emit when each open element closes

    def repl(m: re.Match) -> str:
        closing, tag, cls = m.group(1), m.group(2), (m.group(3) or "").split()
        if closing:
            return stack.pop() if stack else "</span>"
        style = _style_for(tag, cls)
        if "reward-tag" in cls:  # pill: pad inside the coloured background
            stack.append("&nbsp;</span>")
            return f'<span style="{style}">&nbsp;'
        stack.append("</span>: " if "label" in cls else "</span>")
        return f'<span style="{style}">'

    return _TAG_RE.sub(repl, html)
