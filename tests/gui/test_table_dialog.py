"""The grid of "Edit values...", used with the keyboard and the mouse."""

from __future__ import annotations

import time

import pytest
from PyQt6.QtCore import QLocale, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialogButtonBox, QFileDialog, QLineEdit, QMessageBox

from dssdraw.project.session import same_value
from dssdraw.ui import table_dialog
from dssdraw.ui.table_dialog import TableDialog
from test_navigation import T, _open, window  # noqa: F401

KEY, CTRL = Qt.Key, Qt.KeyboardModifier.ControlModifier


class _Clipboard:
    """Stands for the system's: the tests must not overwrite what the user copied."""

    def __init__(self):
        self.content = ""

    def text(self) -> str:
        return self.content

    def setText(self, text: str) -> None:
        self.content = text


@pytest.fixture(autouse=True)
def clip(monkeypatch) -> _Clipboard:
    c = _Clipboard()
    monkeypatch.setattr(table_dialog, "clipboard", lambda: c)
    return c


def _circuit(qtbot, win, tmp_path, *lines: str):
    master = tmp_path / "Master.dss"
    master.write_text("\n".join(["Clear", "New Circuit.x", *lines, ""]))
    _open(qtbot, win, master)


def _grid(qtbot, win, cls: str, name: str) -> TableDialog:
    """Open the grid the way a user does, from the properties window."""
    win._select_object(cls, name)
    win.open_properties()
    qtbot.waitUntil(lambda: win.props.current == (cls, name) and win.props.values_button.isVisible(), timeout=T)
    QTest.mouseClick(win.props.values_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: bool(win.findChildren(TableDialog)), timeout=T)
    d, = win.findChildren(TableDialog)
    assert d.isVisible() and d.isModal()
    return d


def _type(d: TableDialog, text: str, key=KEY.Key_Return) -> None:
    QTest.keyClick(d.view, text[0])
    editor = d.view.findChildren(QLineEdit)[-1]                          # the last one may be on its way out
    QTest.keyClicks(editor, text[1:])
    QTest.keyClick(editor, key)
    QApplication.processEvents()                                         # the editor closes a moment later


def _at(d: TableDialog) -> tuple[int, int]:
    return d.view.currentIndex().row(), d.view.currentIndex().column()


def _ok(qtbot, win, d: TableDialog) -> None:
    QTest.mouseClick(d.buttons.button(QDialogButtonBox.StandardButton.Ok), Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: not win.findChildren(TableDialog), timeout=T)


def _value(win, cls, name, prop) -> str:
    return win.ctl.session_exec.submit(win.ctl.session.property_value, cls, name, prop).result(timeout=20)


def _script(win) -> str:
    return next(iter(win.ctl.session.buffers.values())).decode()


def test_type_a_new_curve(qtbot, window, tmp_path):  # noqa: F811
    win = window
    _circuit(qtbot, win, tmp_path, "New LoadShape.day")
    before = _script(win)
    d = _grid(qtbot, win, "LoadShape", "day")
    assert d.view.grid.rows == 0 and _at(d) == (0, 1)                   # the hour fills itself in
    for v in ("0.5", "0,75", "1"):
        _type(d, v)
    assert _at(d) == (3, 1) and [d.view.grid.text(r, 0) for r in range(3)] == ["1", "2", "3"]
    assert d.view.grid.columns[1] == ["0.5", "0.75", "1"] and "3 point(s)   max 1   mean 0.75" == d.summary.text()
    _type(d, "abc")
    assert d.preview.text().endswith("mult=(0.5 0.75 1)")
    assert "'abc' is not a number" in d.status.text() and d.view.grid.rows == 3
    assert _script(win) == before                                        # nothing before OK
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        _ok(qtbot, win, d)
    assert "New LoadShape.day npts=3 mult=(0.5 0.75 1)" in _script(win)
    assert same_value("0.5 0.75 1", _value(win, "LoadShape", "day", "mult"))
    # the properties show it, and one Ctrl+Z undoes it
    table = win.props.table
    qtbot.waitUntil(lambda: any(table.item(r, 1).text() == "[ 0.5 0.75 1]" for r in range(table.rowCount())), timeout=T)
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.ctl.undo()
    assert _script(win) == before


def test_paste_edit_and_undo_in_the_grid(qtbot, window, tmp_path, clip):  # noqa: F811
    win = window
    _circuit(qtbot, win, tmp_path, "New LoadShape.day npts=3 mult=[0.1 0.2 0.3]")
    d = _grid(qtbot, win, "LoadShape", "day")
    g = d.view.grid
    clip.setText("0,42\r\n0,39\r\n0,37\r\n0,55\r\n")
    QTest.mouseClick(d.paste_button, Qt.MouseButton.LeftButton)
    assert len(d.view.selectedIndexes()) == 1
    assert g.columns[1] == ["0.42", "0.39", "0.37", "0.55"] and "4 row(s) pasted" in d.status.text()
    QTest.keyClick(d.view, KEY.Key_Z, CTRL)
    assert g.columns[1] == ["0.1", "0.2", "0.3"]
    QTest.keyClick(d.view, KEY.Key_Y, CTRL)
    assert g.rows == 4
    # with the hours: at the top it is a whole curve, further down only the values count
    clip.setText("Hora\tP\n0,5\t0,9\n1\t0,8\n1,5\t0,37\n2\t0,55")
    d.view.go(0, 1)
    QTest.keyClick(d.view, KEY.Key_V, CTRL)
    assert g.step == 0.5 and g.columns[1] == ["0.9", "0.8", "0.37", "0.55"] and d.interval_edit.text() == "0.5"
    clip.setText("3\t0,1\n4\t0,2")
    d.view.go(2, 1)
    QTest.keyClick(d.view, KEY.Key_V, CTRL)
    assert g.columns[1] == ["0.9", "0.8", "0.1", "0.2"] and not any(g.columns[2]) and g.step == 0.5
    QTest.keyClick(d.view, KEY.Key_Z, CTRL)
    # copied cells go to Excel with the decimal sign of the system
    d.view.go(0, 1)
    QTest.keyClick(d.view, KEY.Key_C, CTRL)
    assert clip.content == "0.9".replace(".", QLocale.system().decimalPoint())
    # words are refused and change nothing
    kept = [list(c) for c in g.columns]
    clip.setText("0.1\nhello\n")
    QTest.keyClick(d.view, KEY.Key_V, CTRL)
    assert "'hello'" in d.status.text() and g.columns == kept
    # rows in the middle
    d.view.go(1, 1)
    QTest.mouseClick(d.add_button, Qt.MouseButton.LeftButton)
    assert g.columns[1] == ["0.9", "0.8", "", "0.37", "0.55"] and _at(d) == (2, 1)
    QTest.mouseClick(d.buttons.button(QDialogButtonBox.StandardButton.Ok), Qt.MouseButton.LeftButton)
    assert d.isVisible() and "Row 3 has no mult" in d.status.text()
    d.view.go(2, 1)
    QTest.mouseClick(d.delete_button, Qt.MouseButton.LeftButton)
    assert g.columns[1] == ["0.9", "0.8", "0.37", "0.55"]
    _ok(qtbot, win, d)
    assert "npts=4 mult=[0.9 0.8 0.37 0.55] interval=0.5" in _script(win)


def test_paste_active_and_reactive(qtbot, window, tmp_path, clip):  # noqa: F811
    win = window
    _circuit(qtbot, win, tmp_path, "New LoadShape.day npts=3 mult=[0.1 0.2 0.3]")
    d = _grid(qtbot, win, "LoadShape", "day")
    clip.setText("0,9\t0,3\n0,8\t0,2\n0,95\t0,25")
    assert d.view.isColumnHidden(2)
    QTest.mouseClick(d.paste_button, Qt.MouseButton.LeftButton)
    assert not d.view.isColumnHidden(2) and d.view.grid.columns[1:] == [["0.9", "0.8", "0.95"], ["0.3", "0.2", "0.25"]]
    d.view.grid.undo()                                                   # nothing to discard
    QTest.keyClick(d, KEY.Key_Escape)


def test_interval_hours_and_reactive_column(qtbot, window, tmp_path):  # noqa: F811
    win = window
    _circuit(qtbot, win, tmp_path, "New LoadShape.day npts=2 mult=(0.1 0.2)")
    d = _grid(qtbot, win, "LoadShape", "day")
    g = d.view.grid
    d.interval_edit.setText("0,25")
    d.interval_edit.editingFinished.emit()
    assert g.text(1, 0) == "0.5" and not g.flags(g.index(0, 0)) & Qt.ItemFlag.ItemIsEditable
    d.interval_edit.setText("0")
    d.interval_edit.editingFinished.emit()
    assert g.columns[0] == ["0.25", "0.5"] and g.flags(g.index(0, 0)) & Qt.ItemFlag.ItemIsEditable
    assert d.view.isColumnHidden(2)
    d.extra.setChecked(True)
    assert not d.view.isColumnHidden(2)
    d.view.go(0, 2)
    _type(d, "0.05")
    _type(d, "0.06")
    _ok(qtbot, win, d)
    for prop, value in (("interval", "0"), ("hour", "0.25 0.5"), ("mult", "0.1 0.2"), ("qmult", "0.05 0.06")):
        assert same_value(value, _value(win, "LoadShape", "day", prop)), prop


def test_import_a_file(qtbot, window, tmp_path, monkeypatch):  # noqa: F811
    win = window
    _circuit(qtbot, win, tmp_path, "New LoadShape.day npts=2 mult=(0.1 0.2)", "New XYcurve.eff npts=2 xarray=[0 1] yarray=[1 1]")
    files = {"day.csv": "hora;P;Q\n0,5;0,42;0,1\n1;0,39;0,2\n1,5;0,51;0,3\n", "bad.csv": "1;2;3;4;5\n", "words.csv": "1;2\n3;x\n"}
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    chosen = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a: (str(tmp_path / chosen[-1]), ""))

    def load(d, name):
        chosen.append(name)
        QTest.mouseClick(d.import_button, Qt.MouseButton.LeftButton)

    d = _grid(qtbot, win, "LoadShape", "day")
    load(d, "bad.csv")
    assert "bad.csv has 5 columns" in d.status.text() and d.view.grid.rows == 2
    load(d, "words.csv")
    assert "line 2: 'x' is not a number" in d.status.text() and d.view.grid.rows == 2
    load(d, "day.csv")
    assert d.interval_edit.text() == "0.5" and not d.view.isColumnHidden(2) and "3 row(s)" in d.status.text()
    _ok(qtbot, win, d)
    for prop, value in (("interval", "0.5"), ("npts", "3"), ("mult", "0.42 0.39 0.51"), ("qmult", "0.1 0.2 0.3")):
        assert same_value(value, _value(win, "LoadShape", "day", prop)), prop


def test_matrix(qtbot, window, case_copy, clip):  # noqa: F811
    win = window
    _open(qtbot, win, case_copy("ieee13"))
    d = _grid(qtbot, win, "LineCode", "mtx601")
    assert [d.tabs.tabText(k) for k in range(3)] == ["rmatrix", "xmatrix", "cmatrix"] and d.plot is None
    g = d.view.grid
    assert g.rowCount() == g.columnCount() == 3
    d.view.go(2, 0)
    _type(d, "0.5")
    assert g.text(2, 0) == g.text(0, 2) == "0.5"
    d.tabs.setCurrentIndex(1)
    clip.setText("1,1\t\t\n0,5\t1,2\t\n0,4\t0,3\t1,3")
    d.view.go(0, 0)
    QTest.keyClick(d.view, KEY.Key_V, CTRL)
    _ok(qtbot, win, d)
    r = _value(win, "LineCode", "mtx601", "rmatrix").strip("[] ").split("|")
    assert float(r[2].split()[0]) == float(r[0].split()[2]) == 0.5
    assert same_value("1.1 | 0.5 1.2 | 0.4 0.3 1.3", _value(win, "LineCode", "mtx601", "xmatrix"))


def test_only_where_there_is_a_table(qtbot, window, case_copy):  # noqa: F811
    win = window
    _open(qtbot, win, case_copy("ieee13"))
    win.open_properties()
    for cls, name, has in (("Load", "671", False), ("LineCode", "mtx601", True), ("Line", "650632", False)):
        win._select_object(cls, name)
        qtbot.waitUntil(lambda: win.props.current == (cls, name), timeout=T)
        assert win.props.values_button.isVisible() == has, cls


def test_refused_values_stay_on_the_screen(qtbot, window, tmp_path):  # noqa: F811
    win = window
    (tmp_path / "lib").mkdir()
    (tmp_path / "proj").mkdir()
    (tmp_path / "lib" / "shapes.dss").write_text("New LoadShape.day npts=2 mult=(0.1 0.2)\n")
    _circuit(qtbot, win, tmp_path / "proj", "Redirect ..\\lib\\shapes.dss")
    d = _grid(qtbot, win, "LoadShape", "day")
    d.view.go(0, 1)
    _type(d, "0.9")
    QTest.mouseClick(d.buttons.button(QDialogButtonBox.StandardButton.Ok), Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: "outside the project folder" in d.status.text(), timeout=T)
    assert d.isVisible() and d.view.isEnabled() and d.view.grid.columns[1][0] == "0.9"


def test_cancel(qtbot, window, tmp_path, monkeypatch):  # noqa: F811
    win = window
    _circuit(qtbot, win, tmp_path, "New LoadShape.day npts=2 mult=(0.1 0.2)")
    before, asked = _script(win), []
    answer = [QMessageBox.StandardButton.No]
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: asked.append(1) or answer[0])
    d = _grid(qtbot, win, "LoadShape", "day")
    QTest.keyClick(d, KEY.Key_Escape)                                    # nothing changed: closes at once
    qtbot.waitUntil(lambda: not win.findChildren(TableDialog), timeout=T)
    assert not asked
    d = _grid(qtbot, win, "LoadShape", "day")
    d.view.go(0, 1)
    _type(d, "0.9")
    QTest.keyClick(d, KEY.Key_Escape)
    assert asked == [1] and d.isVisible()
    answer[0] = QMessageBox.StandardButton.Yes
    QTest.keyClick(d, KEY.Key_Escape)
    qtbot.waitUntil(lambda: not win.findChildren(TableDialog), timeout=T)
    assert _script(win) == before


def test_a_year_of_quarter_hours(qtbot, window, tmp_path):  # noqa: F811
    """35 040 rows open, change and are written without a wait."""
    win, n = window, 35_040
    (tmp_path / "year.csv").write_text("\n".join(f"{0.3 + 0.5 * (k % 96) / 96:.7f}" for k in range(n)))
    _circuit(qtbot, win, tmp_path, f"New LoadShape.year npts={n} interval=0.25 mult=(file=year.csv)")
    d = _grid(qtbot, win, "LoadShape", "year")
    assert "year.csv" in d.note.text() and d.view.grid.rows == n
    assert d.view.grid.columns[1][1] == "0.3052083"                      # as in the file: the engine shows 0.305208
    QApplication.processEvents()                                         # the window appears
    d.grab()
    took = []
    for k in range(3):
        d.view.go(k * 7000, 1)
        t = time.perf_counter()
        _type(d, "0.77")
        d.grab()
        took.append(time.perf_counter() - t)
    print(f"\n35 040 rows: cell typed and drawn in {max(took) * 1000:.0f} ms")
    assert max(took) < 0.5
    _ok(qtbot, win, d)
    assert _value(win, "LoadShape", "year", "npts") == str(n)
    assert _value(win, "LoadShape", "year", "mult").split()[1:3] == ["0.77", "0.3052083"]
    assert (tmp_path / "year.csv").read_text().startswith("0.3000000")
