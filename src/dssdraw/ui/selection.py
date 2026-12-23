"""The classes of OpenDSS in the groups of the selection menu.

The groups are written once, for the Selection tab, the Library menu and the menu of the
right button.  A class that the engine has and no group names goes to "Other classes", so
none is ever out of reach.
"""

from __future__ import annotations

from PyQt6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (QDialog, QLineEdit, QListWidget, QListWidgetItem, QMenu, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout)

from ..project.operations import terminal_count
from ..schema import model as sm
from . import icons, theme

_GROUPS = (                                               # None: a line between groups, in the menus
    (QT_TRANSLATE_NOOP("Selection", "Sources"), "Vsource Isource GICsource"),
    None,
    (QT_TRANSLATE_NOOP("Selection", "Lines/Cables"),
     "Line LineCode LineGeometry LineSpacing WireData CNData TSData GICLine"),
    (QT_TRANSLATE_NOOP("Selection", "Transformers"), "Transformer AutoTrans XfmrCode GICTransformer"),
    (QT_TRANSLATE_NOOP("Selection", "Loads"), "Load"),
    (QT_TRANSLATE_NOOP("Selection", "Capacitors, reactors"), "Capacitor Reactor"),
    None,
    (QT_TRANSLATE_NOOP("Selection", "Switches, protection"), "SwtControl Fuse Relay Recloser Fault"),
    (QT_TRANSLATE_NOOP("Selection", "Generation, storage"),
     "Generator PVSystem Storage WindGen IndMach012 Generic5 VCCS VSConverter UPFC"),
    None,
    (QT_TRANSLATE_NOOP("Selection", "Controls"),
     "RegControl CapControl InvControl ExpControl StorageController GenDispatcher UPFCControl ESPVLControl pyControl"),
    (QT_TRANSLATE_NOOP("Selection", "Monitors, meters"), "Monitor EnergyMeter Sensor FMonitor"),
    None,
    (QT_TRANSLATE_NOOP("Selection", "Curves, data"),
     "LoadShape GrowthShape TShape PriceShape Spectrum TCC_Curve XYcurve DynamicExp"),
)
_OTHER = QT_TRANSLATE_NOOP("Selection", "Other classes")
_FIRST_OPEN = "Lines/Cables"


def groups(schema: sm.Schema) -> list[tuple[str, list[sm.ClassInfo]] | None]:
    """(title, classes of the engine) of each group; None between two sets of groups."""
    known = {name.lower(): ci for name, ci in schema.classes.items()}
    out: list = []
    for g in _GROUPS:
        if g is None:
            out.append(None)
            continue
        found = [ci for name in g[1].split() if (ci := known.pop(name.lower(), None)) is not None]
        if found:
            out.append((g[0], found))
    if known:
        out.append((_OTHER, sorted(known.values(), key=lambda c: c.name.lower())))
    return out


def _title(text: str) -> str:
    return QCoreApplication.translate("Selection", text)


def _icon(schema: sm.Schema, ci: sm.ClassInfo):
    return icons.of_class(ci.name, terminal_count(schema, ci.name))


def _tip(ci: sm.ClassInfo) -> str:
    if ci.properties:
        return _title("%s: %d properties") % (ci.name, len(ci.properties))
    return _title("%s: the engine cannot use this class (%s)") % (ci.name, ci.probe_error)


def fill_menu(menu: QMenu, schema: sm.Schema, choose, keys: dict[str, str], everything) -> None:
    """The groups as submenus.  ``keys``: letters that draw a class, shown beside its name."""
    for g in groups(schema):
        if g is None:
            menu.addSeparator()
            continue
        sub = menu.addMenu(_title(g[0]))
        for ci in g[1]:
            key = keys.get(ci.name)
            a = sub.addAction(_icon(schema, ci), ci.name + (f"\t{key}" if key else ""))
            a.setEnabled(bool(ci.properties))
            a.triggered.connect(lambda _on, cls=ci.name: choose(cls))
    menu.addSeparator()
    menu.addAction(icons.icon("list"), _title("All classes..."), everything)


class SelectionTree(QTreeWidget):
    """The groups in the side bar.  A click on an element starts placing it; data (a curve, a
    line code...) needs a double click or Enter, because that creates it at once."""

    chosen = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setExpandsOnDoubleClick(False)
        self.itemClicked.connect(self._clicked)
        self.itemActivated.connect(self._activated)

    def set_schema(self, schema: sm.Schema) -> None:
        self.clear()
        for g in groups(schema):
            if g is None:
                continue
            top = QTreeWidgetItem([_title(g[0])])
            for ci in g[1]:
                it = QTreeWidgetItem([ci.name])
                it.setIcon(0, _icon(schema, ci))
                it.setData(0, Qt.ItemDataRole.UserRole, (ci.name, ci.is_circuit_element or ci.category in (sm.CONTROL, sm.METER)))
                it.setToolTip(0, _tip(ci))
                if not ci.properties:
                    it.setForeground(0, QBrush(QColor(theme.DISABLED)))
                top.addChild(it)
            self.addTopLevelItem(top)
            top.setExpanded(g[0] == _FIRST_OPEN)

    def _clicked(self, item: QTreeWidgetItem) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data is None:
            item.setExpanded(not item.isExpanded())
        elif data[1]:
            self.chosen.emit(data[0])

    def _activated(self, item: QTreeWidgetItem) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data is not None and not data[1]:
            self.chosen.emit(data[0])

    def keyPressEvent(self, event) -> None:
        item = self.currentItem()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and item is not None:
            data = item.data(0, Qt.ItemDataRole.UserRole)
            if data is None or data[1]:
                self._clicked(item)
                return
        super().keyPressEvent(event)


class ClassDialog(QDialog):
    """Every class of OpenDSS by name, with a filter."""

    chosen = pyqtSignal(str)

    def __init__(self, schema: sm.Schema, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("All classes"))
        self.filter = QLineEdit(placeholderText=self.tr("Filter"))
        self.list = QListWidget()
        for ci in sorted(schema.classes.values(), key=lambda c: c.name.lower()):
            if ci.properties:
                it = QListWidgetItem(_icon(schema, ci), ci.name, self.list)
                it.setToolTip(_tip(ci))
        self.filter.textChanged.connect(self._refilter)
        self.filter.returnPressed.connect(lambda: self._take(self.list.currentItem()))
        self.list.itemActivated.connect(self._take)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(self.filter)
        lay.addWidget(self.list)
        self.resize(220, 420)
        self._refilter("")

    def _refilter(self, text: str) -> None:
        first = None
        for r in range(self.list.count()):
            it = self.list.item(r)
            it.setHidden(text.strip().lower() not in it.text().lower())
            if first is None and not it.isHidden():
                first = it
        self.list.setCurrentItem(first)

    def _take(self, item: QListWidgetItem | None) -> None:
        if item is not None:
            self.accept()
            self.chosen.emit(item.text())
