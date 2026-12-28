"""Tools > Line geometries: where the phases and the neutral of a line are, without saying which cables.

A line takes a geometry and a cable, and its phases choose the places (:mod:`..project.line_geometry`).  The table and
the drawing are the ones of the window that makes a LineCode from cables.  All the geometries of the circuit are here:
OK makes one undoable edit of what changed, and a CSV file takes them elsewhere.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton, QVBoxLayout

from ..project import cables, tables
from ..project import line_geometry as geo
from ..project.arrangement import LETTERS, Arrangement, Conductor, Problem
from ..project.planner import valid_name
from . import settings
from .dialog import Dialog
from .line_code_dialog import PHASE, X, CableGrid, CableView, Drawing

_FILE = "geometries/file"                                # the last one, for any circuit


@dataclass
class _Geometry:
    """One of the window.  ``old``: its name in the circuit, or "" if it is not there."""
    old: str
    name: str
    columns: list[list[str]]                             # of the table: no cable, phase, X and Y
    offered: str = ""                                    # the name that the window gave to a new one

    def rows(self) -> list[int]:
        """The ones that count: without X and Y, there is no conductor there."""
        return [r for r, (_cable, _phase, x, y) in enumerate(zip(*self.columns)) if x or y]

    def arrangement(self) -> Arrangement:
        return Arrangement(cables.typed(self.name), tuple(Conductor("", *(c[r] for c in self.columns[PHASE:])) for r in self.rows()))

    @property
    def blank(self) -> bool:
        """Nobody has filled it in."""
        return not self.old and self.name == self.offered and not self.rows()


def _columns(g: Arrangement) -> list[list[str]]:
    return [list(c) for c in zip(*(("", c.phase, c.x, c.y) for c in g.conductors))]


class LineGeometryDialog(Dialog):
    """``geometries``: those of the circuit.  ``made``: how many LineCodes were made with each one.  ``others``: names
    that a geometry cannot have.  All of them by name in small letters."""

    def __init__(self, geometries: geo.Geometries, made: Mapping[str, int], others: set[str], parent=None):
        super().__init__("line_geometries", parent)
        self.setWindowTitle(self.tr("Line geometries"))
        self.made, self.others = made, others
        self.geometries = [_Geometry(g.name, g.name, _columns(g)) for g in geometries.values()]
        self._loading = False

        self.list = QListWidget()
        self.list.setFixedWidth(150)
        self.list.addItems([g.name for g in self.geometries])
        self.list.currentRowChanged.connect(lambda _k: self._load())
        self.add_button = self._button(self.tr("Add"), self.add)
        self.copy_button = self._button(self.tr("Copy"), self.copy)
        self.copy_button.setToolTip(self.tr("Another one like this, to change it"))
        self.delete_button = self._button(self.tr("Delete"), self.delete)
        low = QHBoxLayout()
        low.setSpacing(3)
        for b in (self.add_button, self.copy_button, self.delete_button):
            b.setStyleSheet("padding-left: 4px; padding-right: 4px")
            low.addWidget(b, 1)
        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(self.list, 1)
        left.addLayout(low)

        self.name = QLineEdit()
        self.name.textEdited.connect(self._named)
        self.name.editingFinished.connect(self._tidy_name)
        top = QHBoxLayout()
        top.addWidget(QLabel(self.tr("Name")))
        top.addWidget(self.name, 1)
        self.grid = CableGrid(self)
        self.view = CableView(self.grid, self, places=True)
        self.view.message.connect(lambda text: self.status.setText(text))
        self.status = QLabel(wordWrap=True)
        self.status.setMinimumHeight(3 * self.fontMetrics().lineSpacing())
        self.status.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        middle = QVBoxLayout()
        middle.setSpacing(6)
        middle.addLayout(top)
        middle.addWidget(self.view, 1)
        middle.addWidget(self.status)

        self.drawing = Drawing(self.tr("The conductors appear here"))
        self.drawing.picked.connect(lambda r: (self.view.go(r, PHASE), self.view.setFocus()))
        parts = QHBoxLayout()
        parts.setSpacing(8)
        parts.addLayout(left)
        parts.addLayout(middle, 1)
        parts.addLayout(self.drawing.with_buttons(), 1)

        self.load_button = self._button(self.tr("Import..."), self.import_file)
        self.load_button.setToolTip(self.tr("Geometries of a CSV file: name;phase;x;y"))
        self.save_button = self._button(self.tr("Export..."), self.export_file)
        self.save_button.setToolTip(self.tr("Save all of them in a CSV file, for other circuits"))
        self.fill(parts)
        lay = self.layout()
        lay.setStretch(0, 100)
        lay.removeWidget(self.buttons)
        foot = QHBoxLayout()
        foot.addWidget(self.load_button)
        foot.addWidget(self.save_button)
        foot.addWidget(self.buttons, 1)
        lay.addLayout(foot)
        for b in self.buttons.buttons():
            b.setAutoDefault(False)                          # Enter belongs to the table
        self.resize(720, 380)

        self.grid.edited.connect(self._typed)
        self.view.selectionModel().currentChanged.connect(lambda *_: self._draw())
        self._there = self._kept = self.edited()             # in the circuit; and what is not lost with Cancel
        if self.geometries:
            self.show_one(0)
        else:
            self.add()

    def _button(self, text: str, action) -> QPushButton:
        b = QPushButton(text, autoDefault=False)
        b.clicked.connect(lambda _on: action())
        return b

    # ------------------------------------------------------- the one on the screen
    @property
    def current(self) -> _Geometry | None:
        k = self.list.currentRow()
        return self.geometries[k] if 0 <= k < len(self.geometries) else None

    def show_one(self, k: int) -> None:
        self.list.setCurrentRow(k)
        self.view.setFocus()

    def show_name(self, name: str) -> None:
        """Begin with this one, if it is there."""
        k = next((k for k, g in enumerate(self.geometries) if g.name.lower() == name.lower()), None)
        if k is not None:
            self.show_one(k)

    def _load(self) -> None:
        g = self.current
        self._loading = True
        self.name.setText(g.name if g else "")
        self.grid.load([list(c) for c in g.columns] if g else [[], [], [], []])
        self._loading = False
        self.view.go(0, X)
        for w in (self.name, self.view, self.copy_button, self.delete_button):
            w.setEnabled(g is not None)
        self.drawing.fit()
        self._changed()

    def _typed(self) -> None:
        """In the table."""
        if not self._loading and self.current is not None:
            self.current.columns = [list(c) for c in self.grid.columns]
            self._changed()

    def _named(self, text: str) -> None:
        self.current.name = text
        self.list.currentItem().setText(cables.typed(text))
        self._changed()

    def _tidy_name(self) -> None:
        """In capitals, as it goes to the circuit."""
        if self.current is not None and (text := cables.typed(self.name.text())) != self.name.text():
            self.name.setText(text)
            self._named(text)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.name.hasFocus():
            self.view.go(0, X)                               # after the name come the places
            self.view.setFocus()
        else:
            super().keyPressEvent(event)

    def _draw(self) -> None:
        at = [(r, p, float(x), float(y)) for r, (_c, p, x, y) in enumerate(zip(*self.grid.columns)) if x and y]
        self.drawing.show_cables(at, self.view.currentIndex().row())

    def _changed(self) -> None:
        self.say("")
        self._draw()
        g, text = self.current, []
        if g is None:
            text = [self.tr("There are no geometries. Add makes one, and Import opens a CSV file that has them")]
        elif p := self._problem(g):
            text = [self.view.words(p)]
        else:
            a, n = g.arrangement(), self.made.get(g.old.lower(), 0)
            if (g.old, a) in self._there:
                text = [self.tr("LineCodes made with it: %d") % n] * bool(n)
            elif n:
                text = [self.tr("LineCodes made with it: %d. OK makes them again, and their lines change") % n]
            if len(a.phases) < 3:
                text.append(self.tr("It is for any line with %d phase(s), in the order A, B, C") % len(a.phases))
        self.status.setText(". ".join(text))

    # ------------------------------------------------------------------ actions
    def _free(self, name: str) -> str:
        """A name like this one, that no other has: N1, N2..."""
        stem, number = re.fullmatch(r"(.*?)(\d*)", name).groups()
        used, n = self.others | {o.lower() for g in self.geometries for o in (g.old, cables.typed(g.name))}, int(number or 1)
        while f"{stem}{n}".lower() in used:
            n += 1
        return f"{stem}{n}"

    def _insert(self, g: _Geometry) -> None:
        self.geometries.append(g)
        self.list.addItem(g.name)

    def add(self) -> None:
        k = next((k for k, g in enumerate(self.geometries) if g.blank), None)
        if k is None:
            name, n = self._free("G1"), len(LETTERS)
            k = len(self.geometries)
            self._insert(_Geometry("", name, [[""] * n, list(LETTERS), [""] * n, [""] * n], name))
        self.show_one(k)
        self.name.setFocus()
        self.name.selectAll()

    def copy(self) -> None:
        g = self.current
        self._insert(_Geometry("", self._free(cables.typed(g.name) or "G1"), [list(c) for c in g.columns]))
        self.show_one(len(self.geometries) - 1)
        self.name.setFocus()
        self.name.selectAll()

    def delete(self) -> None:
        k = self.list.currentRow()
        if k >= 0:
            del self.geometries[k]
            self.list.takeItem(k)                            # (the list goes to another one by itself)
            self._load()

    # ------------------------------------------------------------------ the file
    def _file(self) -> str:
        store = settings.store()
        return store.value(_FILE, "") or str(Path(store.value("last_dir", "")) / "line_geometries.csv")

    def import_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Import geometries"), self._file(),
                                              self.tr("Geometries (*.csv *.txt);;All files (*)"))
        if path:
            self.load_file(path)

    def load_file(self, path: str) -> None:
        """One with a name that is already here takes its place."""
        name = Path(path).name
        try:
            found = geo.read(tables.decode(Path(path).read_bytes()))
        except OSError as e:
            self.say(str(e))
            return
        except ValueError as e:
            what, about, line = e.args
            text = {
                "columns": self.tr("the first line has to name the columns name;phase;x;y, and these are missing: %s"),
                "number": self.tr("'%s' is not a number"),
                "no name": self.tr("the name of the geometry is missing"),
                "phase": self.tr("'%s' is not a phase: A, B or C, or N for a neutral or a shield wire"),
                "phase twice": self.tr("this geometry has the phase twice"),
                "no place": self.tr("%s is missing"),
                "ground": self.tr("Y, the height, has to be above zero"),
                "same place": self.tr("another conductor is in the same place"),
                "empty": self.tr("it has no geometries"),
            }[what]
            self.say(self.tr("%s, line %d: %s") % (name, line, text % about if "%s" in text else text))
            return
        settings.store().setValue(_FILE, str(Path(path)))
        for k in reversed([k for k, g in enumerate(self.geometries) if g.blank]):
            del self.geometries[k]
            self.list.takeItem(k)
        for a in found:
            g = next((g for g in self.geometries if cables.typed(g.name).lower() == a.name.lower()), None)
            if g is None:
                self._insert(_Geometry("", a.name, _columns(a)))
            else:
                g.columns = _columns(a)
        self.list.setCurrentRow(-1)
        self.show_name(found[0].name)
        self.status.setText(self.tr("%d geometries from %s. OK puts them in the circuit") % (len(found), name))

    def export_file(self) -> None:
        if error := self.wrong():
            self.say(error)
            return
        found = [a for _old, a in self.edited()]
        if not found:
            self.say(self.tr("There are no geometries to save"))
            return
        path, _ = QFileDialog.getSaveFileName(self, self.tr("Export the geometries"), self._file(), self.tr("Geometries (*.csv)"))
        if not path:
            return
        path = Path(path) if Path(path).suffix else Path(path + ".csv")
        try:
            path.write_bytes(geo.write(found))
        except OSError as e:
            self.say(str(e))
            return
        settings.store().setValue(_FILE, str(path))
        self._kept = self.edited()
        self.status.setText(self.tr("%d geometries saved in %s") % (len(found), path))

    # --------------------------------------------------------------- OK, Cancel
    def edited(self) -> list[tuple[str, Arrangement]]:
        """The geometries that the circuit has to have, each with the name that it has there now."""
        return [(g.old, g.arrangement()) for g in self.geometries if not g.blank]

    def changed(self) -> bool:
        return self.edited() != self._there

    def _problem(self, g: _Geometry) -> Problem | None:
        """What is wrong or missing.  Its row is the one of the table, where some do not count."""
        a, rows, name = g.arrangement(), g.rows(), cables.typed(g.name)
        low, there = name.lower(), {old.lower() for old, _a in self._there}
        if (p := geo.check(a)) is not None:
            about = str(rows[int(p.about) - 1] + 1) if p.what in ("phase twice", "same place") else p.about
            return p._replace(row=rows[p.row] if p.row >= 0 else -1, about=about)
        if not name:
            return Problem(-1, -1, "no name")
        if not valid_name(name):
            return Problem(-1, -1, "name", name)
        if low == g.old.lower():
            return None                                      # (another one took it, and that one is wrong)
        if low in self.others or any(o is not g and cables.typed(o.name).lower() == low for o in self.geometries if not o.blank):
            return Problem(-1, -1, "name twice", name)
        if low in there and (g.old or any(o.old.lower() == low for o in self.geometries)):
            return Problem(-1, -1, "name still there", name)
        return None

    def wrong(self) -> str:
        self._tidy_name()
        for k, g in enumerate(self.geometries):
            if g.blank or (p := self._problem(g)) is None:
                continue
            self.show_one(k)
            if p.row >= 0 or p.column >= 0:
                self.view.go(max(p.row, 0), max(p.column, 0))
            else:
                self.name.setFocus()
            self.status.clear()
            return self.tr("%s: %s") % (cables.typed(g.name), self.view.words(p)) if g.name else self.view.words(p)
        return ""

    def _submit(self) -> None:
        if error := self.wrong():
            self.say(error)
        else:
            self.submitted.emit()

    def reject(self) -> None:
        if not self.isEnabled():
            return                                           # OpenDSS is reading what OK sent
        if self.edited() != self._kept and QMessageBox.question(self, self.windowTitle(), self.tr("Discard the changes?")) != \
                QMessageBox.StandardButton.Yes:
            return
        super().reject()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange and self.isEnabled():
            self.view.setFocus()
