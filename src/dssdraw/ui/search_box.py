"""A list of names that is searched while one types, for the cables, the LineCodes and whatever a property refers to.

Any pieces of the name do, in any order: ``336 nex`` finds ``336_CA_NEXANS``.
"""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QRect, QStringListModel, Qt, pyqtSignal
from PyQt6.QtWidgets import QAbstractItemView, QApplication, QComboBox, QCompleter

ARROW = 15                                                 # width of the button of a list, as the theme has it


def matching(names: list[str], text: str) -> list[str]:
    """The names with all the pieces of the text: the one that is the text, those that begin with it, the others."""
    said, pieces = text.strip().lower(), text.lower().split()
    found = [n for n in names if all(p in n.lower() for p in pieces)]
    return sorted(found, key=lambda n: (n.lower() != said, bool(pieces) and not n.lower().startswith(pieces[0])))


class SearchBox(QComboBox):
    """Typing leaves the names that match in the list.  Enter and Tab take the one that is highlighted, and Escape
    closes the list and keeps what was typed.  ``free``: another name is as good as those of the list, so none is
    highlighted before the arrows reach it.

    ``chosen``: one was taken from the list, with Enter or with a click."""

    chosen = pyqtSignal(str)

    def __init__(self, parent=None, free: bool = False):
        super().__init__(parent)
        self.free = free
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setCompleter(None)                            # the one of Qt only knows how the names begin
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._found = QStringListModel(self)
        self._search = QCompleter(self._found, self)
        self._search.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self._search.setWidget(self)                       # not the line of text: it would take what is highlighted
        self._search.setMaxVisibleItems(14)
        self._search.activated[str].connect(self._take)
        self.list = self._search.popup()
        self.list.installEventFilter(self)
        self.lineEdit().textEdited.connect(self._typed)

    def names(self) -> list[str]:
        return [self.itemText(k) for k in range(self.count())]

    def set_names(self, names: list[str]) -> None:
        """Other names to choose from; the text stays."""
        text = self.currentText()
        self.clear()
        self.addItems(names)
        self.set_text(text)

    def set_text(self, text: str) -> None:
        """Show it, whether it is one of the names or not."""
        self.setCurrentIndex(self.findText(text, Qt.MatchFlag.MatchFixedString))
        if self.currentIndex() < 0:
            self.setEditText(text)

    def _typed(self, text: str) -> None:
        self._show(matching(self.names(), text) if text.strip() else self.names(), 0 if text.strip() and not self.free else -1)

    def _show(self, names: list[str], at: int) -> None:
        """Open the list with these names, and highlight one."""
        self._found.setStringList(names)
        if not names:
            self.list.hide()
            return
        wide = self.list.sizeHintForColumn(0) + 2 * self.list.frameWidth() + 6
        if len(names) > self._search.maxVisibleItems():
            wide += self.list.verticalScrollBar().sizeHint().width()
        self._search.complete(QRect(0, 0, max(wide, self.width()), self.height()))
        index = self._search.completionModel().index(at, 0)
        self.list.setCurrentIndex(index)
        self.list.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)

    def _take(self, name: str) -> None:
        self.set_text(name)
        self.chosen.emit(self.currentText())

    # ---------------------------------------------------------- the list
    def showPopup(self) -> None:
        """All the names, with the present one highlighted."""
        self._show(self.names(), self.findText(self.currentText().strip(), Qt.MatchFlag.MatchFixedString))

    def hidePopup(self) -> None:
        self.list.hide()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.list and event.type() == QEvent.Type.KeyPress:
            enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            if (enter or event.key() == Qt.Key.Key_Tab) and event.modifiers() in (Qt.KeyboardModifier.NoModifier,
                                                                                 Qt.KeyboardModifier.KeypadModifier):
                name = self.list.currentIndex().data()
                self.list.hide()
                if name is not None and enter:
                    self._take(name)
                else:                                      # what Enter and Tab do here when the list is closed
                    if name is not None:
                        self.set_text(name)
                    QApplication.sendEvent(self, event)
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and not self.list.isVisible():
            self.showPopup()                               # Qt would take the next name at once
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event) -> None:
        event.ignore()                                     # the name would change with the pointer just passing over it
