"""File > Import cables: the cables of a CSV file, to choose which ones the circuit gets."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
                             QTableWidgetItem)

from ..project import cables
from ..project.tables import decode
from ..schema.model import ClassInfo
from . import settings, theme
from .dialog import Dialog

_FILE = "cables/file"                                # the last one, for any circuit


class CablesDialog(Dialog):
    """``existing``: the names of the WireData of the circuit, in small letters."""

    def __init__(self, ci: ClassInfo, existing: set[str], parent=None):
        super().__init__("cables", parent)
        self.setWindowTitle(self.tr("Import cables"))
        self.ci, self.existing = ci, existing
        self.cables: list[cables.Cable] = []
        self.path = QLabel()
        self.path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.browse = self._button(self.tr("Choose file..."), self.choose)
        top = QHBoxLayout()
        top.addWidget(self.path, 1)
        top.addWidget(self.browse)
        self.table = QTableWidget(0, 0)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(theme.ROW)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.itemChanged.connect(lambda _item: self._count())
        self.all = self._button(self.tr("All"), lambda: self._tick(True))
        self.none = self._button(self.tr("None"), lambda: self._tick(False))
        self.all.setToolTip(self.tr("Tick every cable that is not in the circuit yet"))
        self.count = QLabel()
        low = QHBoxLayout()
        low.addWidget(self.all)
        low.addWidget(self.none)
        low.addWidget(self.count, 1)
        self.note = QLabel(wordWrap=True)
        self.ok.setText(self.tr("Import"))
        self.fill(top, self.table, low, self.note)
        self.layout().setStretchFactor(self.table, 100)
        self.resize(780, 420)
        self._show([], [], 0)

    def _button(self, text: str, action) -> QPushButton:
        b = QPushButton(text, autoDefault=False)
        b.clicked.connect(lambda _on: action())
        return b

    # --------------------------------------------------------------- file
    def start(self) -> bool:
        """The file of the last time, or the one the user chooses now; False: none."""
        last = settings.store().value(_FILE, "")
        if last and Path(last).is_file():
            self.load(last)
            return True
        return self.choose()

    def choose(self) -> bool:
        store = settings.store()
        path, _ = QFileDialog.getOpenFileName(self.parentWidget() if self.isHidden() else self, self.tr("Import cables"),
                                              store.value(_FILE, "") or store.value("last_dir", ""),
                                              self.tr("Cables (*.csv *.txt);;All files (*)"))
        if path:
            self.load(path)
        return bool(path)

    def load(self, path: str) -> None:
        self.path.setText(str(Path(path)))
        self.say("")
        self.note.clear()
        try:
            f = cables.read(decode(Path(path).read_bytes()), self.ci)
        except OSError as e:
            self._show([], [], 0)
            self.say(str(e))
            return
        except ValueError:
            self._show([], [], 0)
            self.say(self.tr("The first line has to name the columns, and one of them has to be name. For example: "
                             "name;type;Rac;Runits;GMRac;GMRunits;diam;radunits;normamps"))
            return
        settings.store().setValue(_FILE, str(Path(path)))
        self._show(f.cables, f.columns, f.name_column)
        if not f.cables:
            self.say(self.tr("The file has no cables"))
        elif f.others:
            self.note.setText(self.tr("Only for you to see, because OpenDSS does not have them: %s.") % ", ".join(f.others))

    # -------------------------------------------------------------- table
    def _problem(self, what: str, about: str) -> str:
        text = {
            "cells": self.tr("more cells than columns"),
            "no name": self.tr("no name"),
            "name": self.tr("OpenDSS does not take this name: no . , = ( ) or quotes"),
            "twice": self.tr("the same name as in line %s"),
            "column twice": self.tr("two columns of %s"),
            "unit": self.tr("%s is not a unit: mi, kft, km, m, ft, in, cm or mm"),
            "number": self.tr("%s is not a number above zero"),
            "resistance": self.tr("no resistance: fill in Rac"),
            "no unit": self.tr("no unit: fill in %s"),
            "size": self.tr("no size: fill in diam"),
            "two sizes": self.tr("diam is not twice the radius"),
        }[what]
        return text % about if "%s" in text else text

    def _show(self, found: list[cables.Cable], columns: list[str], at: int) -> None:
        order = [at] + [k for k, h in enumerate(columns) if k != at and h] if columns else []
        t, self.cables = self.table, found
        t.blockSignals(True)
        t.clear()
        t.setColumnCount(len(order) + 1 if order else 0)
        t.setRowCount(len(found))
        t.setHorizontalHeaderLabels([columns[k] for k in order] + [""] if order else [])
        for r, c in enumerate(found):
            there = c.name.lower() in self.existing
            text = self.tr("Line %d: %s") % (c.line, self._problem(*c.problem)) if c.problem else \
                self.tr("In the circuit: tick it to replace") if there else ""
            for col, value in enumerate([c.name] + [c.cells[k] for k in order[1:]] + [text]):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if c.problem:
                    item.setForeground(theme.brush(theme.ERROR))
                t.setItem(r, col, item)
            first = t.item(r, 0)
            if not c.problem:
                first.setFlags(first.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                first.setCheckState(Qt.CheckState.Unchecked if there else Qt.CheckState.Checked)
        t.blockSignals(False)
        t.resizeColumnsToContents()
        wide = sum(t.columnWidth(k) for k in range(t.columnCount())) + 50
        self.resize(max(self.width(), min(wide, 1100)), self.height())             # the reasons are in the last column
        self._count()

    def _tick(self, on: bool) -> None:
        self.table.blockSignals(True)
        for r, c in enumerate(self.cables):
            if not c.problem:
                tick = on and c.name.lower() not in self.existing
                self.table.item(r, 0).setCheckState(Qt.CheckState.Checked if tick else Qt.CheckState.Unchecked)
        self.table.blockSignals(False)
        self._count()

    def chosen(self) -> list[cables.Cable]:
        return [c for r, c in enumerate(self.cables)
                if not c.problem and self.table.item(r, 0).checkState() == Qt.CheckState.Checked]

    def _count(self) -> None:
        n, bad = len(self.chosen()), sum(1 for c in self.cables if c.problem)
        text = self.tr("%d of %d chosen") % (n, len(self.cables)) if self.cables else ""
        self.count.setText(text + (self.tr("; %d with a problem, in red") % bad if bad else ""))
        self.ok.setEnabled(n > 0)

    def intents(self) -> list:
        return cables.intents(self.chosen(), self.existing)
