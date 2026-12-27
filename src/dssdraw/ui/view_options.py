"""View > Options: how the drawing looks and how the mouse moves over it.

The choices are the user's, for every circuit; they stay in the settings of the program.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, fields, replace

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QDialog, QDialogButtonBox, QGridLayout, QGroupBox,
                             QLabel, QPushButton, QRadioButton, QTabWidget, QVBoxLayout, QWidget)

from ..viz.network import KV_COLORS, KV_LIMITS, SAME_KV, level_color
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
    base_colors: tuple[tuple[float, str], ...] = ()      # of the voltage bases (kV) that have their own

    def color_of(self, kv: float) -> str:
        """The colour of a voltage base: its own, or the one of its level."""
        own = min(self.base_colors, key=lambda b: abs(b[0] - kv), default=None)
        return own[1] if own is not None and abs(own[0] - kv) <= SAME_KV * own[0] else level_color(kv, self.colors)

    def with_colors(self, chosen: dict[float, str]) -> tuple[tuple[float, str], ...]:
        """``base_colors`` after these choices.  The other bases, of other circuits, keep theirs."""
        kept = [(b, c) for b, c in self.base_colors if not any(abs(b - kv) <= SAME_KV * b for kv in chosen)]
        return tuple(sorted([*kept, *((float(kv), QColor(c).name()) for kv, c in chosen.items())]))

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
                elif f.name == "base_colors":
                    pairs = [p.partition("=") for p in str(value).split()]
                    value = tuple(sorted((float(kv), c) for kv, _eq, c in pairs))
                    ok = all(0 < kv < math.inf and QColor(c).isValid() for kv, c in value)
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
            if f.name == "colors":
                value = " ".join(value)
            elif f.name == "base_colors":
                value = " ".join(f"{kv:g}={c}" for kv, c in value)
            settings.store().setValue(f"view/{f.name}", value)


class ColorButton(QPushButton):
    """Shows a colour; a click changes it."""

    chosen = pyqtSignal(str)                             # by the user

    def __init__(self, color: str, what: str, parent=None):
        super().__init__(parent)
        self.what = what
        self.setAutoDefault(False)
        self.setFixedSize(60, 20)
        self.set_color(color)
        self.clicked.connect(self._choose)

    def set_color(self, color: str) -> None:
        self.color = QColor(color).name()
        self.setStyleSheet(f"ColorButton {{ background: {self.color}; border: 1px solid #44617f; padding: 0; min-height: 0; }}")

    def _choose(self) -> None:
        c = QColorDialog.getColor(QColor(self.color), self, self.what)
        if c.isValid():
            self.set_color(c.name())
            self.chosen.emit(self.color)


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
        lay.addWidget(QLabel(self.tr("A voltage base can have a color of its own: OpenDSS > Voltage bases."), wordWrap=True),
                      len(names) + 1, 0, 1, 2)
        lay.setColumnStretch(0, 1)
        lay.setRowStretch(len(names) + 2, 1)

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
