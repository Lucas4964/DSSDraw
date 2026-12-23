"""Help > Keys and mouse, and the Help button of the windows."""

from __future__ import annotations

from PyQt6.QtCore import QCoreApplication, Qt
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QHeaderView, QTableWidget, QTableWidgetItem, QTextBrowser,
                             QVBoxLayout, QWidget)

from . import theme


def _topic(name: str) -> tuple[str, list[str]]:
    """The title and the paragraphs of the help of a window."""
    def tr(text: str) -> str:
        return QCoreApplication.translate("Help", text)

    return {
        "values": (tr("Edit values"), [
            tr("Type over a cell, or double click it. Enter goes to the next row."),
            tr("Ctrl+C and Ctrl+V copy and paste cells, also from Excel. Ctrl+Z undoes, Delete clears the cells."),
            tr("The empty row at the end takes new values."),
            tr("Interval (h) is the time between two rows. With 0, each row has its own hour."),
            tr("The matrices are symmetric: a value also goes to the cell that mirrors it."),
            tr("Nothing changes in the circuit before OK, which makes one step of Undo."),
        ]),
    }[name]


def show_topic(name: str, parent: QWidget) -> QDialog:
    """The help of a window, beside it."""
    title, paragraphs = _topic(name)
    d = QDialog(parent)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    d.setWindowTitle(QCoreApplication.translate("Help", "Help: %s") % title)
    text = QTextBrowser()
    text.setPlainText("\n\n".join(paragraphs))
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
    buttons.accepted.connect(d.accept)
    lay = QVBoxLayout(d)
    lay.setContentsMargins(8, 8, 8, 8)
    lay.addWidget(text)
    lay.addWidget(buttons)
    d.resize(400, 260)
    d.show()
    return d


class KeysDialog(QDialog):
    """What the mouse does on the drawing, and the shortcuts (read from the actions)."""

    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle(self.tr("Keys and mouse"))
        rows = [
            (self.tr("Mouse on the drawing"), ""),
            (self.tr("Click"), self.tr("Select. Again at the same point: the next thing under it")),
            (self.tr("Shift + click"), self.tr("Add to the selection, or take from it")),
            (self.tr("Drag on an empty place"), self.tr("Select what is inside the rectangle (Shift adds it)")),
            (self.tr("Double click on an empty place"), self.tr("Select inside a polygon: click the corners, right click closes it")),
            (self.tr("Double click"), self.tr("Open the element or the bus")),
            (self.tr("Right click"), self.tr("Menu of what is selected")),
            (self.tr("Right click on an empty place"), self.tr("Choose a component to put there")),
            (self.tr("Shift + right click"), self.tr("Turn it to the right")),
            (self.tr("Drag an element or a bus"), self.tr("Move it. With Shift, a bus takes its loads along")),
            (self.tr("Drag a square of the selected element"), self.tr("Connect that end to another bus")),
            (self.tr("Drag with the right button"), self.tr("Move the view (also the middle button, or Space + drag)")),
            (self.tr("Wheel"), self.tr("Zoom at the pointer")),
            (self.tr("Placing a component"), ""),
            (self.tr("Click"), self.tr("Put it there. A terminal near a bus is connected to it. With Shift, place another one")),
            (self.tr("Right click"), self.tr("Rotate, flip or cancel")),
            (self.tr("Drawing with a letter, or with the button of the line"), ""),
            (self.tr("Click, click"), self.tr("From bus to bus; an empty place makes a new bus")),
            (self.tr("Right click or Enter"), self.tr("End the sequence of lines")),
            (self.tr("Esc"), self.tr("Give up what is being done, or leave the tool")),
            (self.tr("Keys"), ""),
        ]
        seen = set()
        for a in win.findChildren(QAction):
            key = a.shortcut().toString(a.shortcut().SequenceFormat.NativeText)
            if key and key not in seen:
                seen.add(key)
                rows.append((key, a.toolTip().removesuffix(f" ({a.shortcut().toString()})")))
        t = QTableWidget(len(rows), 2)
        t.horizontalHeader().hide()
        t.verticalHeader().hide()
        t.verticalHeader().setDefaultSectionSize(20)
        t.setEditTriggers(t.EditTrigger.NoEditTriggers)
        t.setSelectionMode(t.SelectionMode.NoSelection)
        for r, (key, what) in enumerate(rows):
            for c, text in enumerate((key, what)):
                it = QTableWidgetItem(text)
                if c == 0 or not what:
                    it.setBackground(theme.brush(theme.FACE))
                t.setItem(r, c, it)
            if not what:
                t.setSpan(r, 0, 1, 2)
        t.resizeColumnToContents(0)
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(t)
        lay.addWidget(buttons)
        self.table = t
        self.resize(560, 560)
