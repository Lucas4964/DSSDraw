"""What the windows that ask for something have in common: a plain title bar, the values, a line for
what is wrong with them, and the row of buttons of ATPDraw: OK, Cancel and Help."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout

from . import help, theme


class Dialog(QDialog):
    """``submitted`` when OK is clicked and the values make sense (see ``wrong``); whoever takes them
    answers with :meth:`finish`.  ``topic``: its page of help."""

    submitted = pyqtSignal()

    def __init__(self, topic: str, parent=None):
        super().__init__(parent)
        theme.plain(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.error = QLabel(wordWrap=True)
        self.error.setStyleSheet(f"color: {theme.ERROR}")
        self.error.hide()
        kinds = QDialogButtonBox.StandardButton
        self.buttons = QDialogButtonBox(kinds.Ok | kinds.Cancel | kinds.Help)
        self.ok = self.buttons.button(kinds.Ok)
        self.buttons.accepted.connect(self._submit)
        self.buttons.rejected.connect(self.reject)
        self.buttons.helpRequested.connect(lambda: help.show_topic(topic, self))

    def fill(self, *parts) -> None:
        """Put these widgets and layouts one below the other, and the error and the buttons after them."""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)
        for part in parts:
            lay.addWidget(part) if part.isWidgetType() else lay.addLayout(part)
        lay.addWidget(self.error)
        lay.addStretch(1)
        lay.addWidget(self.buttons)

    def say(self, error: str) -> None:
        self.error.setText(error)
        self.error.setVisible(bool(error))

    def wrong(self) -> str:
        """What is wrong with the values, in words."""
        return ""

    def _submit(self) -> None:
        if not self.wrong():
            self.submitted.emit()

    def finish(self, taken: bool, error: str = "") -> None:
        """The answer to ``submitted``: close, or stay and say why."""
        self.accept() if taken else self.say(error)
