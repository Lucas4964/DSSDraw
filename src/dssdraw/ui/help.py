"""Help > Keys and mouse."""

from __future__ import annotations

from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout

from . import theme


class KeysDialog(QDialog):
    """What the mouse does on the drawing, and the shortcuts (read from the actions)."""

    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle(self.tr("Keys and mouse"))
        rows = [
            (self.tr("Mouse on the drawing"), ""),
            (self.tr("Click"), self.tr("Select. Again at the same point: the next thing under it")),
            (self.tr("Double click"), self.tr("Open the element or the bus")),
            (self.tr("Right click"), self.tr("Menu of the element or the bus")),
            (self.tr("Drag an element or a bus"), self.tr("Move it. With Shift, a bus takes its loads along")),
            (self.tr("Drag a square of the selected element"), self.tr("Connect that end to another bus")),
            (self.tr("Drag on an empty place"), self.tr("Select what is inside the rectangle")),
            (self.tr("Drag with the right button"), self.tr("Move the view (also the middle button, or Space + drag)")),
            (self.tr("Wheel"), self.tr("Zoom at the pointer")),
            (self.tr("Drawing"), ""),
            (self.tr("Click, click"), self.tr("From bus to bus; an empty place makes a new bus")),
            (self.tr("Right click or Enter"), self.tr("End the sequence of lines")),
            (self.tr("Esc"), self.tr("Leave the tool")),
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
