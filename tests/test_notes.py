import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QKeyEvent, QTextCursor, QTextListFormat
from PySide6.QtTest import QTest

from multitool.tools.notes.editor import CHECKED, SEP, UNCHECKED, NoteEditor, NotesEdit, icon_of
from multitool.tools.notes.store import NotesStore, clean_html

S = QTextListFormat.Style


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def edit(qapp):
    e = NotesEdit()
    e.resize(400, 300)
    return e


def type_text(edit, text):
    for ch in text:
        if ch == "\n":
            key(edit, Qt.Key_Return)
        else:
            QTest.keyClicks(edit, ch)


def key(edit, k, mods=Qt.NoModifier):
    edit.keyPressEvent(QKeyEvent(QKeyEvent.KeyPress, k, mods))


def blocks(edit):
    out, b = [], edit.document().begin()
    while b.isValid():
        out.append(b)
        b = b.next()
    return out


# ---------- store ----------
def test_store_roundtrip(tmp_path, qapp):
    path = tmp_path / "notes.json"
    s = NotesStore(path)
    first = s.ensure_one()
    second = s.add("  Boss tips ")
    s.set_html(second, '<html><body style=" font-family:\'Segoe UI\'; font-size:9pt;"><p>hi</p></body></html>')
    s.rename(first, "Todo")
    again = NotesStore(path)
    assert again.ids() == [first, second]
    assert again.title(first) == "Todo" and again.title(second) == "Boss tips"
    assert "font-size:9pt" not in again.html(second) and "<p>hi</p>" in again.html(second)


def test_store_reorder_delete_and_bad_file(tmp_path, qapp):
    path = tmp_path / "notes.json"
    s = NotesStore(path)
    a, b, c = s.add("a"), s.add("b"), s.add("c")
    s.reorder([c, a])
    assert s.ids() == [c, a, b]
    s.delete(a)
    assert NotesStore(path).ids() == [c, b]
    path.write_text("not json", encoding="utf-8")
    broken = NotesStore(path)
    assert broken.ids() == [] and broken.ensure_one()


def test_clean_html_only_strips_body_style():
    assert clean_html('<body style="x"><p style="y">a</p>') == '<body><p style="y">a</p>'


def test_edit_signal_names_source(tmp_path, qapp):
    s = NotesStore(tmp_path / "n.json")
    n = s.ensure_one()
    seen = []
    s.note_edited.connect(lambda i, src: seen.append((i, src)))
    s.set_html(n, "<p>x</p>", source="me")
    s.set_html(n, "<p>x</p>", source="me")          # unchanged: no signal
    assert seen == [(n, "me")]


# ---------- bulleted / numbered lists ----------
def test_dash_space_starts_bullets_and_enter_continues(edit):
    type_text(edit, "- one\ntwo")
    b1, b2 = blocks(edit)
    assert b1.text() == "one" and b2.text() == "two"
    assert b1.textList() is not None and b1.textList() is b2.textList()
    assert b1.textList().format().style() == S.ListDisc


def test_number_space_starts_numbered_list(edit):
    type_text(edit, "1. first\nsecond")
    lst = blocks(edit)[0].textList()
    assert lst.format().style() == S.ListDecimal and lst.count() == 2
    assert lst.itemText(blocks(edit)[1]) == "2."


def test_enter_on_empty_item_ends_list(edit):
    type_text(edit, "- one\n\nafter")
    b = blocks(edit)
    assert [x.text() for x in b] == ["one", "after"]
    assert b[1].textList() is None


def test_tab_nests_and_shift_tab_unnests(edit):
    type_text(edit, "1. top\nchild")
    key(edit, Qt.Key_Tab)
    top, child = blocks(edit)
    assert child.textList() is not top.textList()
    assert child.textList().format().indent() == 2
    assert child.textList().format().style() == S.ListLowerAlpha
    type_text(edit, "\nsecond child")
    assert blocks(edit)[2].textList() is child.textList()
    key(edit, Qt.Key_Backtab)
    assert blocks(edit)[2].textList() is top.textList()
    assert top.textList().itemText(blocks(edit)[2]) == "2."
    # moving between lists must not stack the old list's indent on the new one's
    assert all(b.blockFormat().indent() == 0 for b in blocks(edit))


def test_toggle_list_off_and_switch_kind(edit):
    edit.setPlainText("a\nb")
    c = edit.textCursor()
    c.select(QTextCursor.Document)
    edit.setTextCursor(c)
    edit.toggle_list(S.ListDisc)
    assert all(b.textList() is not None for b in blocks(edit))
    edit.toggle_list(S.ListUpperRoman)          # bullets -> numbers: a fresh numbered list
    assert blocks(edit)[0].textList().format().style() == S.ListUpperRoman
    assert blocks(edit)[0].textList() is blocks(edit)[1].textList()
    edit.toggle_list(S.ListUpperRoman)
    assert all(b.textList() is None for b in blocks(edit))


def test_backspace_at_start_removes_bullet(edit):
    type_text(edit, "- item")
    edit.moveCursor(QTextCursor.StartOfBlock)
    key(edit, Qt.Key_Backspace)
    assert blocks(edit)[0].textList() is None and blocks(edit)[0].text() == "item"


# ---------- icon bullets ----------
def test_icon_bullets_continue_and_end(edit):
    edit.toggle_icon("★")
    type_text(edit, "loot\nboss\n")
    b = blocks(edit)
    assert [x.text() for x in b] == [f"★{SEP}loot", f"★{SEP}boss", f"★{SEP}"]
    assert b[0].blockFormat().textIndent() < 0 < b[0].blockFormat().leftMargin()
    key(edit, Qt.Key_Return)                   # Enter on the empty item ends the list
    last = blocks(edit)[-1]
    assert last.text() == "" and not icon_of(last) and last.blockFormat().leftMargin() == 0


def test_icon_replaces_bullet_and_toggles_off(edit):
    type_text(edit, "- thing")
    edit.toggle_icon("⚠")
    b = blocks(edit)[0]
    assert b.textList() is None and icon_of(b) == "⚠"
    edit.toggle_icon("⚠")
    assert blocks(edit)[0].text() == "thing"


def test_icon_nesting_and_backspace(edit):
    edit.toggle_icon("➤")
    type_text(edit, "a\nb")
    key(edit, Qt.Key_Tab)
    assert blocks(edit)[1].blockFormat().indent() == 1
    key(edit, Qt.Key_Backtab)
    assert blocks(edit)[1].blockFormat().indent() == 0
    c = edit.textCursor()
    c.setPosition(blocks(edit)[1].position() + 2)
    edit.setTextCursor(c)
    key(edit, Qt.Key_Backspace)
    assert blocks(edit)[1].text() == "b"


def test_checkbox_shortcut_and_click(edit):
    edit.show()
    type_text(edit, "[] buy map\nnext")
    b = blocks(edit)
    assert icon_of(b[0]) == UNCHECKED and icon_of(b[1]) == UNCHECKED
    rect = edit.cursorRect(QTextCursor(b[0]))
    assert edit._toggle_checkbox_at(QPoint(rect.x() + 3, rect.center().y()))
    assert icon_of(blocks(edit)[0]) == CHECKED
    c = edit.textCursor()
    c.setPosition(blocks(edit)[0].position() + blocks(edit)[0].length() - 1)
    edit.setTextCursor(c)
    key(edit, Qt.Key_Return)                   # a new item after a ticked one starts unticked
    assert icon_of(blocks(edit)[1]) == UNCHECKED
    edit.hide()


def test_icons_survive_save_and_reload(tmp_path, qapp):
    store = NotesStore(tmp_path / "n.json")
    note = store.ensure_one()
    ed = NoteEditor(store)
    ed.load(note)
    ed.edit.toggle_icon("✔")
    type_text(ed.edit, "done\n")
    ed.edit.toggle_list(S.ListDecimal)
    type_text(ed.edit, "step")
    ed._save_timer.start()
    ed.save()
    other = NoteEditor(NotesStore(tmp_path / "n.json"))
    other.load(note)
    b = blocks(other.edit)
    assert b[0].text() == f"✔{SEP}done" and b[0].blockFormat().textIndent() < 0
    assert b[1].text() == "step" and b[1].textList().format().style() == S.ListDecimal


def test_other_editor_reloads_on_edit(tmp_path, qapp):
    store = NotesStore(tmp_path / "n.json")
    note = store.ensure_one()
    a, b = NoteEditor(store), NoteEditor(store)
    a.load(note)
    b.load(note)
    type_text(a.edit, "hello")
    a.save()
    assert b.edit.toPlainText() == "hello"
