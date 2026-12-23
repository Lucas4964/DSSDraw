"""Script editor: the document's .dss files as text.

The CST (the file bytes) is the truth.  Typing does not touch the document
until the buffer is *committed* (1 s idle, focus out or Ctrl+Enter); a commit
is a RawText transaction (always a full rebuild; engine errors are kept as
diagnostics, not rolled back).  Untouched lines keep their exact bytes and
line terminators; only the minimal changed byte range is sent.
"""

from __future__ import annotations

import difflib
from collections import Counter
from pathlib import Path

from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QKeySequence, QShortcut, QSyntaxHighlighter, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QPlainTextEdit, QTextEdit, QToolTip, QVBoxLayout,
                             QWidget)

from ..dsl.cst import SourceFile
from ..dsl.lexer import tokenize
from ..engine.commands import CommandCatalog

COMMIT_DELAY_MS = 1000


def text_encoding(sf: SourceFile) -> str:
    return "utf-8" if sf.display_encoding == "utf-8" else "cp1252"


def display_text(sf: SourceFile) -> str:
    enc = text_encoding(sf)
    text = "\n".join(l.content.decode(enc, "replace") for l in sf.lines)
    if sf.lines and sf.lines[-1].eol:
        text += "\n"
    return text


def can_edit_as_text(sf: SourceFile) -> str:
    """'' if the file round-trips through a text widget, else the reason."""
    if any(b"\r" in l.content for l in sf.lines):
        return "contains a lone CR inside a line"
    enc = text_encoding(sf)
    try:
        for l in sf.lines:
            l.content.decode(enc)
    except UnicodeDecodeError:
        return f"is not valid {enc}"
    return ""


def rebuild_bytes(sf: SourceFile, new_text: str) -> bytes:
    """New file bytes for ``new_text``; unchanged lines keep their original bytes."""
    enc = text_encoding(sf)
    old = [l.content.decode(enc, "replace") for l in sf.lines]
    ends_nl = new_text.endswith("\n")
    new = new_text.split("\n")
    if ends_nl:
        new = new[:-1]
    eols = Counter(l.eol for l in sf.lines if l.eol)
    default_eol = eols.most_common(1)[0][0] if eols else b"\r\n"
    parts: list[list[bytes]] = []
    sm = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i1, i2):
                parts.append([sf.lines[k].content, sf.lines[k].eol or default_eol])
        else:
            for off, k in enumerate(range(j1, j2)):
                # a modified line keeps the terminator of the line it replaces
                eol = sf.lines[i1 + off].eol if tag == "replace" and i1 + off < i2 else b""
                parts.append([new[k].encode(enc), eol or default_eol])
    if parts:
        if not ends_nl:
            parts[-1][1] = b""                 # the text ends without a line break
        elif sf.lines and sf.lines[-1].eol == b"" and parts[-1][0] == sf.lines[-1].content \
                and len(parts) == len(sf.lines):
            parts[-1][1] = default_eol         # user added a final line break
    return b"".join(c + e for c, e in parts)


def minimal_edit(old: bytes, new: bytes) -> tuple[int, int, bytes] | None:
    if old == new:
        return None
    p = 0
    n = min(len(old), len(new))
    while p < n and old[p] == new[p]:
        p += 1
    s = 0
    while s < n - p and old[len(old) - 1 - s] == new[len(new) - 1 - s]:
        s += 1
    return p, len(old) - s, new[p:len(new) - s]


class DssHighlighter(QSyntaxHighlighter):
    def __init__(self, doc, catalog: CommandCatalog | None):
        super().__init__(doc)
        self.catalog = catalog
        self.f_comment = self._fmt("#6a737d", italic=True)
        self.f_command = self._fmt("#3b82c4", bold=True)
        self.f_name = self._fmt("#1f9d8b")
        self.f_quoted = self._fmt("#b86e1d")
        self.f_unknown = self._fmt("#d62828", bold=True)

    @staticmethod
    def _fmt(color: str, bold=False, italic=False) -> QTextCharFormat:
        f = QTextCharFormat()
        f.setForeground(QColor(color))
        if bold:
            f.setFontWeight(QFont.Weight.Bold)
        f.setFontItalic(italic)
        return f

    def highlightBlock(self, text: str) -> None:
        prev = self.previousBlockState()
        in_block = prev == 1
        if not in_block and text.startswith("/*"):
            in_block = True
        if in_block:
            self.setFormat(0, len(text), self.f_comment)
            self.setCurrentBlockState(0 if "*/" in text else 1)
            return
        self.setCurrentBlockState(0)
        raw = text.encode("cp1252", "replace")
        toks = tokenize(raw)
        end = toks[-1].value_span[1] if toks else 0
        rest = raw[end:].lstrip(b" \t,")
        if rest.startswith(b"!") or rest.startswith(b"//"):
            start = end + (len(raw[end:]) - len(rest))
            self.setFormat(start, len(text) - start, self.f_comment)
        for k, t in enumerate(toks):
            if k == 0 and not t.name:
                ok = self.catalog is None or self.catalog.resolve(t.value) is not None
                s, e = t.value_span
                self.setFormat(s, e - s, self.f_command if ok else self.f_unknown)
                continue
            if t.name_span:
                s, e = t.name_span
                self.setFormat(s, e - s, self.f_name)
            if t.quoted:
                s, e = t.value_span
                self.setFormat(s, e - s, self.f_quoted)


class ScriptEditor(QWidget):
    commit_requested = pyqtSignal(str, int, int, bytes)   # path, start, end, replacement
    pending_changed = pyqtSignal(bool)                     # uncommitted text exists

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        row = QHBoxLayout()
        self.files = QComboBox()
        self.status = QLabel()
        row.addWidget(QLabel(self.tr("File:")))
        row.addWidget(self.files, 1)
        row.addWidget(self.status)
        self.edit = QPlainTextEdit()
        self.edit.setFont(QFont("Consolas", 10))
        self.edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.edit.setMouseTracking(True)
        lay.addLayout(row)
        lay.addWidget(self.edit, 1)
        self.highlighter = DssHighlighter(self.edit.document(), None)
        self.timer = QTimer(self, singleShot=True, interval=COMMIT_DELAY_MS)
        self.timer.timeout.connect(self.commit)
        self.edit.textChanged.connect(self._typed)
        self.files.currentIndexChanged.connect(self._file_selected)
        self.edit.installEventFilter(self)
        self.edit.viewport().installEventFilter(self)
        QShortcut(QKeySequence("Ctrl+Return"), self.edit, activated=self.commit)
        self._doc = None
        self._sf: SourceFile | None = None
        self._loading = False
        self._pending = False
        self._diag: dict[int, str] = {}

    def set_catalog(self, catalog: CommandCatalog) -> None:
        self.highlighter.catalog = catalog
        self.highlighter.rehighlight()

    @property
    def pending(self) -> bool:
        return self._pending

    # ------------------------------------------------------------ document
    def set_document(self, doc) -> None:
        """Called after every model change; keeps uncommitted text untouched."""
        self._doc = doc
        current = str(self._sf.path) if self._sf else None
        self.files.blockSignals(True)
        self.files.clear()
        root = Path(doc.files[0].path).parent
        for sf in doc.files:
            try:
                label = str(Path(sf.path).relative_to(root))
            except ValueError:
                label = str(sf.path)
            self.files.addItem(label, str(sf.path))
        idx = self.files.findData(current) if current else 0
        self.files.setCurrentIndex(max(idx, 0))
        self.files.blockSignals(False)
        if not self._pending:
            self._load(self.files.currentIndex())
        self._update_diagnostics()

    def _file_selected(self, idx: int) -> None:
        if self._pending:
            self.commit()
        self._load(idx)

    def _load(self, idx: int) -> None:
        if self._doc is None or idx < 0:
            return
        path = self.files.itemData(idx)
        sf = next((f for f in self._doc.files if str(f.path) == path), None)
        if sf is None:
            return
        self._sf = sf
        reason = can_edit_as_text(sf)
        self._loading = True
        cur = self.edit.textCursor().position()
        scroll = self.edit.verticalScrollBar().value()
        self.edit.setPlainText(display_text(sf))
        self.edit.document().setModified(False)
        c = self.edit.textCursor()
        c.setPosition(min(cur, len(self.edit.toPlainText())))
        self.edit.setTextCursor(c)
        self.edit.verticalScrollBar().setValue(scroll)
        self._loading = False
        self.edit.setReadOnly(bool(reason))
        self.status.setText(self.tr("read-only: file %s") % reason if reason else
                            (self.tr("UTF-8 file: OpenDSS reads it as ANSI") if sf.encoding_mismatch else ""))
        self._set_pending(False)
        self._update_diagnostics()

    def _update_diagnostics(self) -> None:
        self._diag = {}
        sels = []
        if self._doc is None or self._sf is None:
            return
        idx = next((i for i, f in enumerate(self._doc.files) if f is self._sf or str(f.path) == str(self._sf.path)),
                   -1)
        fmt = QTextCharFormat()
        fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
        fmt.setUnderlineColor(QColor("#e5383b"))
        fmt.setBackground(QColor(229, 56, 59, 40))
        for st in self._doc.report.statements:
            if st.file == idx and (st.error or st.action.value == "invalid-array"):
                self._diag[st.line] = st.message.strip() or f"error {st.error}"
                block = self.edit.document().findBlockByNumber(st.line - 1)
                if block.isValid():
                    sel = QTextEdit.ExtraSelection()
                    sel.format = fmt
                    sel.cursor = QTextCursor(block)
                    sel.cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock,
                                            QTextCursor.MoveMode.KeepAnchor)
                    sels.append(sel)
        self.edit.setExtraSelections(sels)

    # ------------------------------------------------------------- editing
    def _typed(self) -> None:
        # textChanged also fires on re-highlighting (format changes): only a
        # real edit marks the document modified.
        if self._loading or not self.edit.document().isModified():
            self._set_pending(False)
            return
        self._set_pending(True)
        self.timer.start()

    def _set_pending(self, on: bool) -> None:
        if on != self._pending:
            self._pending = on
            self.pending_changed.emit(on)

    def commit(self) -> None:
        self.timer.stop()
        if not self._pending or self._sf is None:
            return
        new_bytes = rebuild_bytes(self._sf, self.edit.toPlainText())
        edit = minimal_edit(self._sf.to_bytes(), new_bytes)
        self._set_pending(False)
        if edit is not None:
            self.commit_requested.emit(str(self._sf.path), *edit)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.edit and event.type() == QEvent.Type.FocusOut:
            self.commit()
        if obj is self.edit.viewport() and event.type() == QEvent.Type.ToolTip:
            block = self.edit.cursorForPosition(event.pos()).block()
            msg = self._diag.get(block.blockNumber() + 1)
            if msg:
                QToolTip.showText(event.globalPos(), msg[:600], self.edit)
            else:
                QToolTip.hideText()
            return True
        return super().eventFilter(obj, event)
