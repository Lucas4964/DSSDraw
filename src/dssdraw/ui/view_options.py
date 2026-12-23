"""View > Options: how the drawing looks and how the mouse moves over it.

The choices are the user's, for every circuit; they stay in the settings of the program.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QDialog, QDialogButtonBox, QGridLayout, QGroupBox,
                             QLabel, QPushButton, QRadioButton, QTabWidget, QVBoxLayout, QWidget)

from ..viz.network import KV_COLORS, KV_LIMITS
from . import settings, theme


@dataclass(frozen=True)
class ViewOptions:
    by_level: bool = False                       # colours by voltage level while there are no results, or black
    thick: bool = False                          # lines with one stroke, or a thin one for each phase
    grid: bool = False                           # its dots are shown
    snap: bool = True
    tips: bool = False                           # what the pointer is over, also beside it
    wheel_zooms: bool = True                     # or it scrolls
    node_size: float = 1.0
    colors: tuple[str, ...] = KV_COLORS

    @classmethod
    def load(cls) -> "ViewOptions":
        s, kept = settings.store(), {}
        for f in fields(cls):
            value = s.value(f"view/{f.name}")
            try:
                if value is None:
                    continue
                if f.name == "colors":
                    value = tuple(str(value).split())
                    ok = len(value) == len(KV_COLORS) and all(QColor(c).isValid() for c in value)
                elif f.name == "node_size":
                    value = float(value)
                    ok = 0.1 <= value <= 5.0
                else:
                    value, ok = str(value).lower() == "true", True
            except ValueError:
                ok = False
            if ok:
                kept[f.name] = value
        return cls(**kept)

    def save(self) -> None:
        for f in fields(self):
            value = getattr(self, f.name)
            settings.store().setValue(f"view/{f.name}", " ".join(value) if f.name == "colors" else value)


class ColorButton(QPushButton):
    """Shows a colour; a click changes it."""

    def __init__(self, color: str, what: str, parent=None):
        super().__init__(parent)
        self.what = what
        self.setAutoDefault(False)
        self.setFixedSize(60, 20)
        self.set_color(color)
        self.clicked.connect(self._choose)

    def set_color(self, color: str) -> None:
        self.color = QColor(color).name()
        self.setStyleSheet(f"ColorButton {{ background: {self.color}; border: 1px solid #44617f; }}")

    def _choose(self) -> None:
        c = QColorDialog.getColor(QColor(self.color), self, self.what)
        if c.isValid():
            self.set_color(c.name())


class OptionsDialog(QDialog):
    """``applied`` with the options, from OK or Apply."""

    applied = pyqtSignal(object)

    def __init__(self, options: ViewOptions, parent=None):
        super().__init__(parent)
        theme.plain(self)
        self.setWindowTitle(self.tr("View options"))
        self.options = options
        self.black, self.by_level = QRadioButton(self.tr("Black")), QRadioButton(self.tr("By voltage level"))
        self.strokes = QRadioButton(self.tr("A thin stroke for each phase"))
        self.thick = QRadioButton(self.tr("One stroke, thicker with more phases"))
        self.grid, self.snap = QCheckBox(self.tr("Show the grid")), QCheckBox(self.tr("Snap to the grid"))
        self.tips = QCheckBox(self.tr("Tip beside the pointer"))
        self.wheel, self.scroll = QRadioButton(self.tr("Zooms")), QRadioButton(self.tr("Scrolls; with Ctrl it zooms"))
        for pair in ((self.black, self.by_level), (self.strokes, self.thick), (self.wheel, self.scroll)):
            group = QButtonGroup(self)
            for w in pair:
                group.addButton(w)
        circuit = QWidget()
        lay = QVBoxLayout(circuit)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        for title, widgets in ((self.tr("Color, while there are no results"), (self.black, self.by_level)),
                               (self.tr("Lines"), (self.strokes, self.thick)),
                               (self.tr("Drawing"), (self.grid, self.snap, self.tips)),
                               (self.tr("Mouse wheel"), (self.wheel, self.scroll))):
            box = QGroupBox(title)
            column = QVBoxLayout(box)
            column.setContentsMargins(8, 4, 8, 6)
            column.setSpacing(3)
            for w in widgets:
                column.addWidget(w)
            lay.addWidget(box)
        lay.addStretch(1)

        voltage = QWidget()
        lay = QGridLayout(voltage)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setVerticalSpacing(6)
        names = [self.tr("Low voltage (below %g kV)") % KV_LIMITS[0], self.tr("Medium voltage (below %g kV)") % KV_LIMITS[1],
                 self.tr("High voltage (below %g kV)") % KV_LIMITS[2], self.tr("Extra high voltage")]
        self.colors = [ColorButton(c, n) for c, n in zip(options.colors, names)]
        for r, (name, b) in enumerate(zip(names, self.colors)):
            lay.addWidget(QLabel(name), r, 0)
            lay.addWidget(b, r, 1)
        self.first_colors = QPushButton(self.tr("Default colors"))
        self.first_colors.setAutoDefault(False)
        self.first_colors.clicked.connect(lambda: [b.set_color(c) for b, c in zip(self.colors, KV_COLORS)])
        lay.addWidget(self.first_colors, len(names), 1)
        lay.setColumnStretch(0, 1)
        lay.setRowStretch(len(names) + 1, 1)

        self.tabs = QTabWidget()
        self.tabs.addTab(circuit, self.tr("Circuit"))
        self.tabs.addTab(voltage, self.tr("Voltage colors"))
        kinds = QDialogButtonBox.StandardButton
        self.buttons = QDialogButtonBox(kinds.Ok | kinds.Apply | kinds.Cancel)
        self.buttons.accepted.connect(lambda: (self._apply(), self.accept()))
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(kinds.Apply).clicked.connect(self._apply)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self.buttons)
        for w, on in ((self.black, not options.by_level), (self.by_level, options.by_level), (self.strokes, not options.thick),
                      (self.thick, options.thick), (self.grid, options.grid), (self.snap, options.snap), (self.tips, options.tips),
                      (self.wheel, options.wheel_zooms), (self.scroll, not options.wheel_zooms)):
            w.setChecked(on)

    def _apply(self) -> None:
        self.options = replace(self.options, by_level=self.by_level.isChecked(), thick=self.thick.isChecked(),
                               grid=self.grid.isChecked(), snap=self.snap.isChecked(), tips=self.tips.isChecked(),
                               wheel_zooms=self.wheel.isChecked(), colors=tuple(b.color for b in self.colors))
        self.applied.emit(self.options)
