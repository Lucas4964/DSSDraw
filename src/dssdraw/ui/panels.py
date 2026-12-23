"""The tree of the objects of the circuit, the console and the messages."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QIcon
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from ..project.operations import terminal_count
from ..schema import model as sm
from . import icons, theme

_DATA = Qt.ItemDataRole.UserRole
MONOSPACE = "Consolas"


class ExplorerPanel(QWidget):
    """The objects by class.  The names of a class are listed when its branch is opened."""

    object_selected = pyqtSignal(str, str)
    object_activated = pyqtSignal(str, str)              # double click
    object_menu = pyqtSignal(str, str, QPoint)           # right click, global position

    def __init__(self, parent=None):
        super().__init__(parent)
        self.filter = QLineEdit(placeholderText=self.tr("Filter"), clearButtonEnabled=True)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        lay.addWidget(self.filter)
        lay.addWidget(self.tree)
        self._objects: dict[str, list[str]] = {}
        self._icons: dict[str, QIcon] = {}
        self._open: set[str] = set()                     # classes whose branch the user opened
        self._classes: dict[str, QTreeWidgetItem] = {}
        self.tree.itemExpanded.connect(self._expanded)
        self.tree.itemCollapsed.connect(lambda item: self._open.discard((item.data(0, _DATA) or ("", ""))[1]))
        self.tree.currentItemChanged.connect(lambda cur, _prev: self._emit(cur, self.object_selected))
        self.tree.itemDoubleClicked.connect(lambda item, _c: self._emit(item, self.object_activated))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(
            lambda p: self._emit(self.tree.itemAt(p), self.object_menu, self.tree.viewport().mapToGlobal(p)))
        self.filter.textChanged.connect(self._refill)

    def set_schema(self, schema: sm.Schema) -> None:
        self._icons = {name: icons.of_class(name, terminal_count(schema, name)) for name in schema.classes}

    def set_objects(self, objects: dict[str, list[str]]) -> None:
        if objects != self._objects:
            self._objects = objects
            self._refill()

    def _refill(self) -> None:
        text, was = self.filter.text().strip().lower(), set(self._open)
        self.tree.clear()
        self._classes = {}
        found = {}
        for cls in sorted(self._objects, key=str.lower):
            names = self._objects[cls]
            if text and text not in cls.lower():
                names = [n for n in names if text in n.lower()]
            if names:
                found[cls] = names
        if not found:
            return
        root = QTreeWidgetItem([f"ObjectList ({sum(map(len, found.values()))})"])
        self.tree.addTopLevelItem(root)
        for cls, names in found.items():
            it = self._classes[cls.lower()] = QTreeWidgetItem([f"{cls} ({len(names)})"])
            it.setIcon(0, self._icons.get(cls, QIcon()))
            it.setData(0, _DATA, ("class", cls, names))
            it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            root.addChild(it)
        root.setExpanded(True)
        for cls, names in found.items():
            if cls in was or text and len(names) <= 200:
                self._classes[cls.lower()].setExpanded(True)
        self._open = was                                 # what the filter opened does not stay open

    def _expanded(self, item: QTreeWidgetItem) -> None:
        kind, cls, names = item.data(0, _DATA) or ("", "", ())
        if kind == "class":
            self._open.add(cls)
            if not item.childCount():
                rows = [QTreeWidgetItem([n]) for n in names]
                for n, it in zip(names, rows):
                    it.setData(0, _DATA, ("object", cls, n))
                item.addChildren(rows)

    @staticmethod
    def _emit(item: QTreeWidgetItem | None, signal, *args) -> None:
        data = item.data(0, _DATA) if item else None
        if data and data[0] == "object":
            signal.emit(data[1], data[2], *args)

    def _set_current(self, item: QTreeWidgetItem | None) -> None:
        self.tree.blockSignals(True)
        self.tree.setCurrentItem(item)
        self.tree.blockSignals(False)

    def clear_current(self) -> None:
        self._set_current(None)

    def reveal(self, cls: str, name: str) -> None:
        """Select an object in the tree, without telling anyone."""
        branch = self._classes.get(cls.lower())
        if branch is None:
            return
        branch.setExpanded(True)
        for k in range(branch.childCount()):
            if branch.child(k).text(0).lower() == name.lower():
                self._set_current(branch.child(k))
                self.tree.scrollToItem(branch.child(k))
                return


class ConsolePanel(QWidget):
    """Native OpenDSS command console (runs on the Study engine)."""

    submitted = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        self.out = QPlainTextEdit(readOnly=True)
        self.out.setFont(QFont(MONOSPACE, 9))
        self.out.setMaximumBlockCount(5000)
        row = QHBoxLayout()
        row.addWidget(QLabel("DSS>"))
        self.inp = QLineEdit()
        self.inp.setFont(QFont(MONOSPACE, 9))
        row.addWidget(self.inp)
        lay.addWidget(self.out)
        lay.addLayout(row)
        self._history: list[str] = []
        self._pos = 0
        self.inp.returnPressed.connect(self._submit)
        self.inp.installEventFilter(self)

    def _submit(self) -> None:
        text = self.inp.text().strip()
        if not text:
            return
        self._history.append(text)
        self._pos = len(self._history)
        self.out.appendPlainText(f"DSS> {text}")
        self.inp.clear()
        self.submitted.emit(text)

    def show_result(self, res) -> None:
        if res.error_code:
            self.out.appendPlainText(f"[error {res.error_code}] {res.error_text.strip()}")
        elif res.result:
            self.out.appendPlainText(res.result.strip())

    def eventFilter(self, obj, event) -> bool:
        if obj is self.inp and event.type() == QEvent.Type.KeyPress and self._history:
            if event.key() == Qt.Key.Key_Up:
                self._pos = max(0, self._pos - 1)
                self.inp.setText(self._history[self._pos])
                return True
            if event.key() == Qt.Key.Key_Down:
                self._pos = min(len(self._history), self._pos + 1)
                self.inp.setText(self._history[self._pos] if self._pos < len(self._history) else "")
                return True
        return super().eventFilter(obj, event)


class MessagesPanel(QPlainTextEdit):
    COLORS = {"warning": "#8a5a00", "error": theme.ERROR}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setMaximumBlockCount(10000)

    def add(self, level: str, text: str) -> None:
        if level == "debug":
            return
        safe = text.replace("&", "&amp;").replace("<", "&lt;")
        self.appendHtml(f'<span style="color:{self.COLORS.get(level, theme.TEXT)}">[{level}] {safe}</span>')
