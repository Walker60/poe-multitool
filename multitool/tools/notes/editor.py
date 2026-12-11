"""Rich-text note editor with bulleted, numbered and icon lists.

Bulleted and numbered lists are Qt's own (QTextList), so they renumber and nest by themselves.
Icon bullets (★, ➤, ☐ …) are plain text: the icon and an en space start the paragraph, which
has a hanging indent so wrapped lines line up with the text. That keeps them in the saved HTML
as they are, with no custom list type to restore. The paragraph's block indent is its nesting
level, for both kinds.

Keys: Enter continues a list (on an empty item it ends it), Backspace at the start of an item
removes its bullet, Tab / Shift+Tab nest an item deeper / shallower, and typing "- ", "* " or
"1. " at the start of a line starts a list. Ctrl+B / I / U format text. Clicking a ☐ ticks it.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QMimeData, Qt, QTimer, Signal
from PySide6.QtGui import (QFont, QFontMetricsF, QKeyEvent, QTextBlock, QTextBlockFormat, QTextCharFormat,
                           QTextCursor, QTextListFormat)
from PySide6.QtWidgets import QHBoxLayout, QMenu, QTextEdit, QToolButton, QVBoxLayout, QWidget

SEP = " "                          # en space between an icon and the text
UNCHECKED, CHECKED = "☐", "☑"
ICONS = ["★", "➤", "✔", "✘", "⚠", "◆", "♥", "→", "⚑", UNCHECKED]
ICON_NAMES = {"★": "Star", "➤": "Arrow", "✔": "Tick", "✘": "Cross", "⚠": "Warning", "◆": "Diamond",
              "♥": "Heart", "→": "Thin arrow", "⚑": "Flag", UNCHECKED: "Checkbox (click to tick)"}
ICON_CHARS = set(ICONS) | {CHECKED}

S = QTextListFormat.Style
BULLET_STYLES = [S.ListDisc, S.ListCircle, S.ListSquare]          # by nesting level
NUMBER_STYLES = [S.ListDecimal, S.ListLowerAlpha, S.ListLowerRoman]
NUMBER_CHOICES = [("1, 2, 3", S.ListDecimal), ("a, b, c", S.ListLowerAlpha), ("A, B, C", S.ListUpperAlpha),
                  ("i, ii, iii", S.ListLowerRoman), ("I, II, III", S.ListUpperRoman)]
NUMBERED = {s for _, s in NUMBER_CHOICES}
MAX_LEVEL = 8
EDIT_DEBOUNCE_MS = 400
_AUTO_NUMBER = re.compile(r"(\d{1,3})[.)]")
_QT_RICH = "application/vnd.oasis.opendocument.text"     # what a QTextEdit copy carries


def icon_of(block: QTextBlock) -> str:
    """The icon an icon-bullet paragraph starts with, or ""."""
    t = block.text()
    return t[0] if len(t) >= 2 and t[0] in ICON_CHARS and t[1] == SEP else ""


def _is_numbered(style) -> bool:
    return style in NUMBERED


def _level_style(numbered: bool, level: int, base=None):
    """The list style for a nesting level (1 = top): the chosen style at the top, then cycling."""
    styles = NUMBER_STYLES if numbered else BULLET_STYLES
    if level <= 1 and base is not None:
        return base
    return styles[(level - 1) % len(styles)]


class NotesEdit(QTextEdit):
    escape_pressed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAcceptRichText(True)
        self.setTabChangesFocus(False)
        self.document().setIndentWidth(20)
        self.document().setDocumentMargin(6)
        self.document().setDefaultStyleSheet("ul, ol { margin-top: 0px; margin-bottom: 0px; }")

    # ----- helpers -----
    def _blocks(self, cursor: QTextCursor | None = None) -> list[QTextBlock]:
        """The paragraphs the cursor or its selection touches."""
        c = cursor or self.textCursor()
        doc = self.document()
        first = doc.findBlock(c.selectionStart())
        last = doc.findBlock(c.selectionEnd())
        out, b = [], first
        while b.isValid():
            out.append(b)
            if b == last:
                break
            b = b.next()
        return out

    def _cursor_at(self, block: QTextBlock) -> QTextCursor:
        c = QTextCursor(block)
        c.setPosition(block.position())
        return c

    def _hang(self, icon: str) -> float:
        fm = QFontMetricsF(self.document().defaultFont())
        return fm.horizontalAdvance(icon + SEP)

    def _icon_format(self, block: QTextBlock, icon: str, level: int) -> QTextBlockFormat:
        fmt = QTextBlockFormat(block.blockFormat())
        fmt.setObjectIndex(-1)
        w = self._hang(icon)
        fmt.setIndent(level)
        fmt.setLeftMargin(w)
        fmt.setTextIndent(-w)
        return fmt

    @staticmethod
    def _plain_format(block: QTextBlock) -> QTextBlockFormat:
        fmt = QTextBlockFormat(block.blockFormat())
        fmt.setIndent(0)
        fmt.setLeftMargin(0)
        fmt.setTextIndent(0)
        return fmt

    def normalize(self) -> None:
        """Recompute every icon paragraph's hanging indent for the current font (after loading a
        note or changing the font size)."""
        c = QTextCursor(self.document())
        c.beginEditBlock()
        b = self.document().begin()
        while b.isValid():
            icon = icon_of(b)
            if icon:
                bc = self._cursor_at(b)
                bc.setBlockFormat(self._icon_format(b, icon, b.blockFormat().indent()))
            b = b.next()
        c.endEditBlock()

    # ----- removing bullets -----
    def _strip_icon(self, block: QTextBlock) -> None:
        if icon_of(block):
            c = self._cursor_at(block)
            c.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor, 2)
            c.removeSelectedText()
            self._cursor_at(block).setBlockFormat(self._plain_format(block))

    def _unlist(self, block: QTextBlock) -> None:
        lst = block.textList()
        if lst is not None:
            lst.remove(block)
            self._cursor_at(block).setBlockFormat(self._plain_format(block))

    def _detach(self, block: QTextBlock, lst) -> None:
        """Take a block out of `lst` to put it in another list. QTextList.remove() gives the block
        the list's indent, which would add to the new list's own."""
        lst.remove(block)
        fmt = QTextBlockFormat(block.blockFormat())
        fmt.setIndent(0)
        self._cursor_at(block).setBlockFormat(fmt)

    def clear_bullets(self, blocks: list[QTextBlock]) -> None:
        for b in blocks:
            self._unlist(b)
            self._strip_icon(b)

    # ----- list actions -----
    def toggle_list(self, style) -> None:
        """Make the selected paragraphs a bulleted / numbered list of `style`, or take them out of
        it when they already are one."""
        blocks = self._blocks()
        c = self.textCursor()
        c.beginEditBlock()
        try:
            if all(b.textList() is not None and b.textList().format().style() == style for b in blocks):
                for b in blocks:
                    self._unlist(b)
                return
            first = blocks[0].textList()
            if first is not None and _is_numbered(first.format().style()) == _is_numbered(style):
                # restyle the list they're in (bullets <-> another bullet, 1. <-> a.)
                fmt = first.format()
                fmt.setStyle(_level_style(_is_numbered(style), fmt.indent(), style))
                first.setFormat(fmt)
                for b in blocks[1:]:
                    if b.textList() is not first:
                        self._unlist(b)
                        self._strip_icon(b)
                        first.add(b)
                return
            for b in blocks:
                self._unlist(b)
                self._strip_icon(b)
            fmt = QTextListFormat()
            fmt.setStyle(style)
            fmt.setIndent(1)
            sel = QTextCursor(self.document())
            sel.setPosition(blocks[0].position())
            sel.setPosition(blocks[-1].position(), QTextCursor.KeepAnchor)
            prev = blocks[0].previous()
            plist = prev.textList() if prev.isValid() else None
            if plist is not None and plist.format().style() == style and plist.format().indent() == 1:
                for b in blocks:            # right after a list of the same kind: continue it
                    plist.add(b)
            else:
                sel.createList(fmt)
        finally:
            c.endEditBlock()

    def toggle_icon(self, icon: str) -> None:
        """Start the selected paragraphs with `icon`, or remove it when they all have it."""
        blocks = self._blocks()
        same = {icon, CHECKED} if icon == UNCHECKED else {icon}
        c = self.textCursor()
        c.beginEditBlock()
        if all(icon_of(b) in same for b in blocks):
            for b in blocks:
                self._strip_icon(b)
        else:
            for b in blocks:
                level = (b.textList().format().indent() - 1) if b.textList() is not None \
                    else b.blockFormat().indent()
                self._unlist(b)
                self._strip_icon(b)
                bc = self._cursor_at(b)
                bc.insertText(icon + SEP, self._icon_char_format(b))
                bc.setBlockFormat(self._icon_format(b, icon, max(0, level)))
        c.endEditBlock()

    @staticmethod
    def _icon_char_format(block: QTextBlock) -> QTextCharFormat:
        """Icons are never bold/underlined because the text after them is."""
        fmt = QTextCharFormat(block.charFormat())
        fmt.setFontWeight(QFont.Normal)
        fmt.setFontItalic(False)
        fmt.setFontUnderline(False)
        fmt.setFontStrikeOut(False)
        return fmt

    def indent(self, delta: int) -> None:
        """Nest the selected list items one level deeper (delta 1) or shallower (-1)."""
        c = self.textCursor()
        c.beginEditBlock()
        for b in self._blocks():
            lst = b.textList()
            if lst is not None:
                self._indent_list_item(b, lst, delta)
            elif icon_of(b):
                level = max(0, min(MAX_LEVEL, b.blockFormat().indent() + delta))
                self._cursor_at(b).setBlockFormat(self._icon_format(b, icon_of(b), level))
            else:
                fmt = QTextBlockFormat(b.blockFormat())
                fmt.setIndent(max(0, min(MAX_LEVEL, fmt.indent() + delta)))
                self._cursor_at(b).setBlockFormat(fmt)
        c.endEditBlock()

    def _indent_list_item(self, block: QTextBlock, lst, delta: int) -> None:
        fmt = lst.format()
        level = fmt.indent() + delta
        if level < 1:
            self._unlist(block)
            return
        level = min(MAX_LEVEL, level)
        if level == fmt.indent():
            return
        numbered = _is_numbered(fmt.style())
        # join the nearest list above at that level, unless a shallower item comes between
        b = block.previous()
        while b.isValid():
            bl = b.textList()
            if bl is None or bl.format().indent() < level:
                break
            if bl.format().indent() == level and bl is not lst:
                self._detach(block, lst)
                bl.add(block)
                return
            b = b.previous()
        new = QTextListFormat(fmt)
        new.setIndent(level)
        new.setStyle(_level_style(numbered, level, fmt.style() if level == 1 else None))
        self._detach(block, lst)
        self._cursor_at(block).createList(new)

    def toggle_char(self, prop: str) -> None:
        """Bold / italic / underline / strike-through the selection (or what is typed next)."""
        c = self.textCursor()
        cur = c.charFormat()
        fmt = QTextCharFormat()
        if prop == "bold":
            fmt.setFontWeight(QFont.Normal if cur.fontWeight() > QFont.Normal else QFont.Bold)
        elif prop == "italic":
            fmt.setFontItalic(not cur.fontItalic())
        elif prop == "underline":
            fmt.setFontUnderline(not cur.fontUnderline())
        elif prop == "strike":
            fmt.setFontStrikeOut(not cur.fontStrikeOut())
        c.mergeCharFormat(fmt)
        self.mergeCurrentCharFormat(fmt)

    # ----- keys -----
    def keyPressEvent(self, e: QKeyEvent):
        key, mods = e.key(), e.modifiers() & ~Qt.KeypadModifier
        ctrl = mods == Qt.ControlModifier
        if key == Qt.Key_Escape and not mods:
            self.escape_pressed.emit()
            return
        if ctrl and key in (Qt.Key_B, Qt.Key_I, Qt.Key_U):
            self.toggle_char({Qt.Key_B: "bold", Qt.Key_I: "italic", Qt.Key_U: "underline"}[key])
            return
        c = self.textCursor()
        block = c.block()
        in_list = block.textList() is not None or bool(icon_of(block))
        if key == Qt.Key_Tab and not mods and in_list:
            self.indent(1)
            return
        if key == Qt.Key_Backtab and in_list:
            self.indent(-1)
            return
        if key in (Qt.Key_Return, Qt.Key_Enter) and not mods and not c.hasSelection():
            if self._enter(c, block):
                return
        if key == Qt.Key_Backspace and not mods and not c.hasSelection():
            if self._backspace(c, block):
                return
        if key == Qt.Key_Space and not mods and not c.hasSelection():
            if self._auto_list(c, block):
                return
        super().keyPressEvent(e)

    def _enter(self, c: QTextCursor, block: QTextBlock) -> bool:
        """True if Enter was handled here (otherwise Qt's default runs)."""
        lst = block.textList()
        if lst is not None and not block.text():
            c.beginEditBlock()
            self._indent_list_item(block, lst, -1)     # empty item: up a level, or out of the list
            c.endEditBlock()
            return True
        icon = icon_of(block)
        if not icon:
            return False
        offset = c.position() - block.position()
        c.beginEditBlock()
        if block.length() - 1 == 2:                    # just the icon: shallower, or end the list
            level = block.blockFormat().indent()
            if level > 0:
                self._cursor_at(block).setBlockFormat(self._icon_format(block, icon, level - 1))
            else:
                self._strip_icon(block)
        elif offset == 0:                              # before the icon: a plain line above
            c.insertBlock()
            prev = c.block().previous()
            self._cursor_at(prev).setBlockFormat(self._plain_format(prev))
        else:
            if offset < 2:
                c.setPosition(block.position() + 2)
            c.insertBlock()
            new_icon = UNCHECKED if icon == CHECKED else icon
            c.insertText(new_icon + SEP, self._icon_char_format(c.block()))
            self.setTextCursor(c)
        c.endEditBlock()
        self.ensureCursorVisible()
        return True

    def _backspace(self, c: QTextCursor, block: QTextBlock) -> bool:
        offset = c.position() - block.position()
        if block.textList() is not None and offset == 0:
            c.beginEditBlock()
            self._unlist(block)
            c.endEditBlock()
            return True
        if icon_of(block) and offset in (1, 2):
            c.beginEditBlock()
            self._strip_icon(block)
            c.endEditBlock()
            return True
        return False

    def _auto_list(self, c: QTextCursor, block: QTextBlock) -> bool:
        """'- ' / '* ' starts a bulleted list, '1. ' / '1) ' a numbered one, '[] ' a checklist."""
        if block.textList() is not None or icon_of(block):
            return False
        before = block.text()[:c.position() - block.position()]
        m = _AUTO_NUMBER.fullmatch(before)
        if before not in ("-", "*", "[]") and not m:
            return False
        c.beginEditBlock()
        c.movePosition(QTextCursor.StartOfBlock, QTextCursor.KeepAnchor)
        c.removeSelectedText()
        self.setTextCursor(c)
        if before == "[]":
            self.toggle_icon(UNCHECKED)
        elif m:
            self.toggle_list(S.ListDecimal)
            start = int(m.group(1))
            lst = self.textCursor().block().textList()
            if start != 1 and lst is not None and hasattr(QTextListFormat, "setStart"):
                fmt = lst.format()
                fmt.setStart(start)
                lst.setFormat(fmt)
        else:
            self.toggle_list(S.ListDisc)
        c.endEditBlock()
        return True

    # ----- mouse: tick checkboxes -----
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._toggle_checkbox_at(e.position().toPoint()):
            return
        super().mousePressEvent(e)

    def _toggle_checkbox_at(self, pos) -> bool:
        c = self.cursorForPosition(pos)
        block = c.block()
        icon = icon_of(block)
        if icon not in (UNCHECKED, CHECKED) or c.position() - block.position() > 1:
            return False
        after = QTextCursor(block)
        after.setPosition(block.position() + 2)
        if pos.x() > self.cursorRect(after).x() or pos.y() > self.cursorRect(after).bottom():
            return False                                 # clicked a wrapped line, not the box
        t = QTextCursor(block)
        t.setPosition(block.position())
        t.setPosition(block.position() + 1, QTextCursor.KeepAnchor)
        t.insertText(CHECKED if icon == UNCHECKED else UNCHECKED, t.charFormat())
        return True

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        c = self.cursorForPosition(e.position().toPoint())
        over = icon_of(c.block()) in (UNCHECKED, CHECKED) and c.position() - c.block().position() <= 1
        self.viewport().setCursor(Qt.PointingHandCursor if over else Qt.IBeamCursor)

    # ----- paste -----
    def insertFromMimeData(self, source: QMimeData):
        """Text copied inside the notes keeps its formatting; from elsewhere (web pages, the
        game) it is pasted as plain text, so foreign fonts and colours don't come along."""
        if source.hasFormat(_QT_RICH) or not source.hasText():
            super().insertFromMimeData(source)
        else:
            self.textCursor().insertText(source.text())
            self.ensureCursorVisible()


class NoteEditor(QWidget):
    """A formatting toolbar over a NotesEdit, editing one note of a NotesStore."""

    def __init__(self, store, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        self.note_id = ""
        self._loading = False
        self._icon = ICONS[0]
        self._number_style = S.ListDecimal

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(1)
        self.edit = NotesEdit()

        def btn(text, tip, slot, checkable=False):
            b = QToolButton(objectName="Fmt")
            b.setText(text)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            b.setCheckable(checkable)
            b.clicked.connect(slot)
            bar.addWidget(b)
            return b

        self.bold_btn = btn("B", "Bold (Ctrl+B)", lambda: self.edit.toggle_char("bold"), True)
        self.italic_btn = btn("I", "Italic (Ctrl+I)", lambda: self.edit.toggle_char("italic"), True)
        self.under_btn = btn("U", "Underline (Ctrl+U)", lambda: self.edit.toggle_char("underline"), True)
        self.strike_btn = btn("S", "Strike through", lambda: self.edit.toggle_char("strike"), True)
        f = self.bold_btn.font()
        f.setBold(True)
        self.bold_btn.setFont(f)
        f = self.italic_btn.font()
        f.setItalic(True)
        self.italic_btn.setFont(f)
        f = self.under_btn.font()
        f.setUnderline(True)
        self.under_btn.setFont(f)
        f = self.strike_btn.font()
        f.setStrikeOut(True)
        self.strike_btn.setFont(f)
        bar.addSpacing(6)
        self.bullet_btn = btn("•", "Bulleted list (or type “- ” at the start of a line)",
                              lambda: self.edit.toggle_list(S.ListDisc), True)
        self.number_btn = btn("1.", "Numbered list (or type “1. ” at the start of a line)",
                              lambda: self.edit.toggle_list(self._number_style), True)
        self.number_btn.setPopupMode(QToolButton.MenuButtonPopup)
        nmenu = QMenu(self.number_btn)
        for label, style in NUMBER_CHOICES:
            nmenu.addAction(label, lambda s=style: self._pick_number(s))
        self.number_btn.setMenu(nmenu)
        self.icon_btn = btn(self._icon, "Icon bullets: click for the last one, the arrow to pick",
                            lambda: self.edit.toggle_icon(self._icon), True)
        self.icon_btn.setPopupMode(QToolButton.MenuButtonPopup)
        imenu = QMenu(self.icon_btn)
        for icon in ICONS:
            imenu.addAction(f"{icon}   {ICON_NAMES[icon]}", lambda i=icon: self._pick_icon(i))
        self.icon_btn.setMenu(imenu)
        bar.addSpacing(6)
        btn("⇤", "Less indent (Shift+Tab)", lambda: self.edit.indent(-1))
        btn("⇥", "More indent (Tab in a list)", lambda: self.edit.indent(1))
        bar.addStretch(1)
        lay.addLayout(bar)
        lay.addWidget(self.edit, 1)

        self._save_timer = QTimer(self, singleShot=True, interval=EDIT_DEBOUNCE_MS)
        self._save_timer.timeout.connect(self.save)
        self.edit.textChanged.connect(self._on_text_changed)
        self.edit.cursorPositionChanged.connect(self._update_buttons)
        self.edit.currentCharFormatChanged.connect(self._update_buttons)
        store.note_edited.connect(self._on_note_edited)

    def _pick_number(self, style):
        self._number_style = style
        self.edit.toggle_list(style)

    def _pick_icon(self, icon: str):
        self._icon = icon
        self.icon_btn.setText(icon)
        self.edit.toggle_icon(icon)

    def _update_buttons(self, *_):
        fmt = self.edit.currentCharFormat()
        self.bold_btn.setChecked(fmt.fontWeight() > QFont.Normal)
        self.italic_btn.setChecked(fmt.fontItalic())
        self.under_btn.setChecked(fmt.fontUnderline())
        self.strike_btn.setChecked(fmt.fontStrikeOut())
        block = self.edit.textCursor().block()
        lst = block.textList()
        style = lst.format().style() if lst is not None else None
        self.bullet_btn.setChecked(style is not None and not _is_numbered(style))
        self.number_btn.setChecked(style is not None and _is_numbered(style))
        self.icon_btn.setChecked(bool(icon_of(block)))

    # ----- loading and saving -----
    def load(self, note_id: str) -> None:
        self.save()
        self.note_id = note_id
        self._reload()
        self.edit.moveCursor(QTextCursor.End)

    def _reload(self):
        self._loading = True
        pos = self.edit.textCursor().position()
        self.edit.setHtml(self.store.html(self.note_id))
        self.edit.normalize()
        self.edit.document().clearUndoRedoStacks()
        c = self.edit.textCursor()
        c.setPosition(min(pos, max(0, self.edit.document().characterCount() - 1)))
        self.edit.setTextCursor(c)
        self._loading = False
        self._update_buttons()

    def _on_text_changed(self):
        if not self._loading and self.note_id:
            self._save_timer.start()

    def save(self) -> None:
        """Write a pending edit now (also called before switching notes, hiding and quitting)."""
        if self._save_timer.isActive():
            self._save_timer.stop()
            self.store.set_html(self.note_id, self.edit.toHtml(), source=self)

    def _on_note_edited(self, note_id: str, source):
        if note_id == self.note_id and source is not self:
            self._save_timer.stop()      # the other editor's copy is newer
            self._reload()

    def set_font_size(self, pt: int) -> None:
        f = QFont(self.edit.font())
        f.setPointSize(pt)
        self.edit.setFont(f)
        self.edit.document().setDefaultFont(f)
        self._loading = True
        self.edit.normalize()
        self._loading = False
