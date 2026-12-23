"""The line below the drawing: what the mouse does now, changes not saved, the calculation, a
hint or what the pointer is over, the zoom and the size of the nodes."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QValidator
from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QToolButton, QWidget

from . import icons, theme

ZOOMS, NODE_SIZES = (25, 50, 75, 100, 125, 150, 200, 300, 400), (50, 75, 100, 125, 150, 200, 300)


class _Percent(QComboBox):
    """A size in percent, from the list or typed."""

    chosen = pyqtSignal(float)                      # 1.0 for 100 %

    class _Check(QValidator):
        """What is no percentage gives way to the value there was."""

        def validate(self, text, pos):
            return QValidator.State.Acceptable if _Percent.number(text) else QValidator.State.Intermediate, text, pos

        def fixup(self, _text) -> str:
            return self.parent().text()

    def __init__(self, values, tip: str, icon: str = ""):
        super().__init__(editable=True, toolTip=tip)
        self.addItems([f"{v} %" for v in values])
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setCompleter(None)
        self.setFixedSize(66 if icon else 60, 18)
        self.setStyleSheet("QComboBox { min-height: 12px; padding: 0 0 0 %dpx; }" % (12 if icon else 3))
        if icon:                                    # inside, before the number
            mark = QLabel(self, pixmap=icons.icon(icon).pixmap(7, 7))
            mark.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            mark.setGeometry(4, 5, 8, 8)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.show_value(1.0)
        self.setValidator(self._Check(self))
        self.activated.connect(self._choose)
        self.lineEdit().returnPressed.connect(self._choose)             # (``activated`` only tells of what is in the list)
        self.lineEdit().editingFinished.connect(lambda: self.show_value(self.value))

    @staticmethod
    def number(text: str) -> float:
        """0.0 if it says nothing."""
        try:
            value = float(text.replace("%", "").replace(",", ".").strip())
        except ValueError:
            return 0.0
        return value / 100.0 if 0.0 < value < 1e7 else 0.0

    def text(self) -> str:
        percent = 100.0 * self.value
        return f"{percent:.0f} %" if percent >= 9.95 else f"{percent:.2g} %"

    def show_value(self, value: float) -> None:
        self.value = value
        self.setEditText(self.text())

    def _choose(self) -> None:
        self.chosen.emit(self.value if self.currentText() == self.text() else self.number(self.currentText()) or self.value)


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
        self._message = self._over = ""
        self.zoom_out, self.zoom_in = QToolButton(autoRaise=True), QToolButton(autoRaise=True)
        for b in (self.zoom_out, self.zoom_in):
            b.setFixedSize(20, 20)
        self.zoom = _Percent(ZOOMS, self.tr("Zoom"))
        self.node_size = _Percent(NODE_SIZES, self.tr("Size of the buses"), "node")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 4, 0)
        lay.setSpacing(8)
        for w, stretch in ((self.mode, 0), (self.modified, 0), (self.messages, 0), (self.progress, 0), (self.hint, 1)):
            lay.addWidget(w, stretch)
        sizes = QHBoxLayout()
        sizes.setSpacing(2)
        for w, before in ((self.zoom_out, 0), (self.zoom_in, 0), (self.zoom, 2), (self.node_size, 6)):
            sizes.addSpacing(before)
            sizes.addWidget(w)
        lay.addLayout(sizes)
        self.set_mode(self.tr("EDIT"))

    def show_message(self, text: str) -> None:
        self._message = text
        self.hint.setText(self._over or text)

    def show_over(self, text: str) -> None:
        """What the pointer is over; "" shows the last message again."""
        self._over = text
        self.hint.setText(text or self._message)

    def set_mode(self, name: str) -> None:
        self.mode.setText(self.tr("MODE: %s") % name)

    def set_modified(self, on: bool) -> None:
        self.modified.setText(self.tr("Modified") if on else "")

    def set_unread(self, on: bool) -> None:
        """A mark on the button: there is a warning or an error that was not seen."""
        self.messages.setIcon(icons.icon("warning") if on else QIcon())
