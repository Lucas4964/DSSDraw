"""The line below the drawing: what the mouse does now, changes not saved, the calculation, a hint."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QWidget

from . import icons, theme


class StatusLine(QWidget):
    progress_clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(f"StatusLine {{ background: {theme.STATUS}; }}")
        self.mode = QLabel()
        self.mode.setMinimumWidth(96)
        self.modified = QLabel()
        self.modified.setMinimumWidth(46)
        self.messages = QPushButton(self.tr("Solve progress..."))
        self.messages.setToolTip(self.tr("Show the messages of the calculation and of the program"))
        self.messages.setAutoDefault(False)
        self.messages.setStyleSheet("padding: 0 6px; min-height: 16px")
        self.messages.clicked.connect(self.progress_clicked)
        self.progress = QProgressBar(maximum=0, textVisible=False)
        self.progress.setFixedSize(80, 12)
        self.progress.hide()
        self.hint = QLabel()
        self.hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)      # a long text is cut
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 4, 0)
        lay.setSpacing(8)
        for w, stretch in ((self.mode, 0), (self.modified, 0), (self.messages, 0), (self.progress, 0), (self.hint, 1)):
            lay.addWidget(w, stretch)
        self.set_mode(self.tr("EDIT"))

    def set_mode(self, name: str) -> None:
        self.mode.setText(self.tr("MODE: %s") % name)

    def set_modified(self, on: bool) -> None:
        self.modified.setText(self.tr("Modified") if on else "")

    def set_unread(self, on: bool) -> None:
        """A mark on the button: there is a warning or an error that was not seen."""
        self.messages.setIcon(icons.icon("warning") if on else QIcon())
