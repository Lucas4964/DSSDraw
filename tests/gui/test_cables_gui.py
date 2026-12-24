"""File > Import cables: the file, the ticks and what the circuit gets."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QFileDialog

from dssdraw.ui import settings
from dssdraw.ui.cables_dialog import CablesDialog

from test_navigation import T, _open, window  # noqa: F401

HEAD = "name;type;Rac;Runits;GMRac;GMRunits;diam;radunits;normamps"
ROWS = ("CabA;CAA;0,20;km;0,60;cm;1,60;cm;400", "Cab B;CA;0,60;km;;;1,00;cm;200", "CabC;CA;0,60;banana;;;1,00;cm;200",
        "old;CA;0,70;km;;;1,00;cm;150")


@pytest.fixture
def circuit(qtbot, window, tmp_path):  # noqa: F811
    master = tmp_path / "m.dss"
    master.write_bytes(b"clear\r\nnew circuit.x basekv=13.8\r\nnew wiredata.OLD rac=9 runits=km diam=1 radunits=cm\r\n"
                       b"new line.l bus1=sourcebus bus2=b\r\n")
    _open(qtbot, window, master)
    return window


@pytest.fixture
def csv(tmp_path):
    f = tmp_path / "cables.csv"
    f.write_text("\n".join([HEAD, *ROWS]) + "\n")
    return f


def _choose(monkeypatch, path) -> list:
    """What the window of the files answers; the folders or files where it was opened."""
    asked = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda _p, _t, at, *_a: (asked.append(at), (str(path), ""))[1])
    return asked


def _dialog(qtbot, win) -> CablesDialog:
    win.act_import_cables.trigger()
    qtbot.waitUntil(lambda: any(d.isVisible() for d in win.findChildren(CablesDialog)), timeout=T)
    return next(d for d in win.findChildren(CablesDialog) if d.isVisible())


def _states(d) -> list:
    """Of each row: ticked, not ticked, or None if it has no box."""
    found = [d.table.item(r, 0).data(Qt.ItemDataRole.CheckStateRole) for r in range(d.table.rowCount())]
    return [None if s is None else Qt.CheckState(s) == Qt.CheckState.Checked for s in found]


def _click_tick(d, row: int) -> None:
    r = d.table.visualItemRect(d.table.item(row, 0))
    QTest.mouseClick(d.table.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(r.left() + 9, r.center().y()))


def _import(qtbot, win, d) -> None:
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T) as tx:
        qtbot.mouseClick(d.ok, Qt.MouseButton.LeftButton)
    assert tx.args[0].ok
    qtbot.waitUntil(lambda: not any(x.isVisible() for x in win.findChildren(CablesDialog)), timeout=T)


def _names(win) -> list[str]:
    return sorted(n.lower() for n in win.project.objects.get("WireData", []))


def _rac(win, name: str) -> str:
    return win.project.session.property_value("WireData", name, "Rac")


def test_import(qtbot, circuit, csv, monkeypatch):
    win, on, off = circuit, True, False
    _choose(monkeypatch, csv)
    d = _dialog(qtbot, win)
    t = d.table
    heads = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
    assert heads[:3] == ["name", "type", "Rac"] and [t.item(1, c).text() for c in range(3)] == ["CAB_B", "CA", "0,60"]
    assert _states(d) == [on, on, None, off]                         # new, new, wrong, in the circuit
    assert "Line 4: Runits: banana is not a unit" in t.item(2, t.columnCount() - 1).text()
    assert t.columnWidth(t.columnCount() - 1) >= t.fontMetrics().horizontalAdvance(t.item(2, t.columnCount() - 1).text())
    assert t.horizontalScrollBar().maximum() == 0                    # the whole reason can be read
    assert "tick it to replace" in t.item(3, t.columnCount() - 1).text()
    assert d.count.text() == "2 of 4 chosen; 1 with a problem, in red" and "type" in d.note.text()

    # the buttons and the ticks
    qtbot.mouseClick(d.none, Qt.MouseButton.LeftButton)
    assert _states(d) == [off, off, None, off] and not d.ok.isEnabled()
    qtbot.mouseClick(d.all, Qt.MouseButton.LeftButton)
    assert _states(d) == [on, on, None, off] and d.ok.isEnabled()
    _click_tick(d, 2)                                                # it cannot be chosen
    assert _states(d)[2] is None and len(d.chosen()) == 2

    _import(qtbot, win, d)
    assert _names(win) == ["cab_b", "caba", "old"] and _rac(win, "old") == "9" and _rac(win, "caba") == "0.2"
    assert "2 cable(s) imported" in win.statusBar().currentMessage()
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.act_undo.trigger()
    assert _names(win) == ["old"]


def test_replace_and_the_file_of_the_last_time(qtbot, circuit, csv, monkeypatch):
    win = circuit
    asked = _choose(monkeypatch, csv)
    d = _dialog(qtbot, win)
    qtbot.mouseClick(d.none, Qt.MouseButton.LeftButton)
    _click_tick(d, 3)
    assert [c.name for c in d.chosen()] == ["OLD"]
    _import(qtbot, win, d)
    assert _names(win) == ["old"] and _rac(win, "old") == "0.7"

    # the next time it opens at once, with what the file has now
    csv.write_text(f"{HEAD}\nnew;CA;0,5;km;;;1;cm;100\n")
    d = _dialog(qtbot, win)
    assert len(asked) == 1 and [c.name for c in d.cables] == ["NEW"] and d.path.text() == str(csv)
    other = csv.with_name("other.csv")
    other.write_text(f"{HEAD}\n")
    _choose(monkeypatch, other)
    qtbot.mouseClick(d.browse, Qt.MouseButton.LeftButton)
    assert d.table.rowCount() == 0 and "no cables" in d.error.text() and not d.ok.isEnabled()
    other.write_text("a;b\n1;2\n")
    qtbot.mouseClick(d.browse, Qt.MouseButton.LeftButton)
    assert "has to name the columns" in d.error.text() and not d.ok.isEnabled()
    _choose(monkeypatch, csv)
    qtbot.mouseClick(d.browse, Qt.MouseButton.LeftButton)
    assert not d.error.isVisible() and d.ok.isEnabled()
    d.reject()


def test_nothing_chosen_and_a_file_that_is_gone(qtbot, circuit, csv, monkeypatch):
    win = circuit
    settings.store().setValue("cables/file", str(csv.with_name("gone.csv")))
    asked = _choose(monkeypatch, "")
    win.act_import_cables.trigger()
    assert asked == [str(csv.with_name("gone.csv"))] and not any(d.isVisible() for d in win.findChildren(CablesDialog))
    assert not win.dirty


def test_refused_by_opendss_or_by_the_script(qtbot, circuit, csv, monkeypatch):
    """The window stays, with the reason, and the circuit as it was."""
    win = circuit
    _choose(monkeypatch, csv)
    d = _dialog(qtbot, win)
    d.existing.clear()                                               # as if "old" had been created meanwhile
    _click_tick(d, 3)
    qtbot.mouseClick(d.ok, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: d.error.isVisible(), timeout=T)
    assert "WireData.OLD already exists" in d.error.text() and d.isEnabled() and d.isVisible()
    assert _names(win) == ["old"] and not win.messages_dock.isVisible()
    d.reject()


def test_only_with_a_circuit(window):  # noqa: F811
    assert not window.act_import_cables.isEnabled()
