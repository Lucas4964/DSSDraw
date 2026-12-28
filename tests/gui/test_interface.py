"""The frame of the program: menus, toolbar, side bar, windows.  Nothing of the older
interface is lost, and each key does one thing."""

from __future__ import annotations

from collections import defaultdict

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import QApplication, QMenu, QToolButton

from dssdraw.project.planner import SetProperty
from dssdraw.sim.studies import MODES
from dssdraw.ui import selection
from dssdraw.ui.main_window import COLOR_BLACK, MainWindow

from conftest import DAILY
from test_gestures import _key
from test_navigation import T, _open, window  # noqa: F401

MENUS = {
    "File": "New... | Open... | Save | Import cables... | Export (Save Circuit)... | Exit",
    "Edit": "Undo | Redo | Cut | Copy | Paste | Duplicate | Delete | Select | Rotate R | Rotate L | Flip | Align | "
            "Connection... | Split line",
    "View": "Side bar | Status bar | Zoom in | Zoom out | Fit | Lock | Color | Labels | Grid | Snap to the grid | Select | "
            "Pan | Options...",
    "OpenDSS": "Settings... | Voltage bases... | Solve | Results | Plot | Script",
    "Tools": "Line geometries... | Line code from cables... | Edit values... | Console | Messages",
    "Window": "Map | Component | Script | Results | Messages | Console | Docked",
    "Help": "Keys and mouse | About dssdraw",
}
TOOLBAR = ("new open save export undo redo cut copy paste duplicate select_all rotate_r rotate_l flip fit lock LINE solve plot "
           "results script A B C N")
KEYS = {"solve": "F2", "circuit": "F3", "script": "F4", "results": "F5", "plot": "F8", "keys": "F1", "map": "Ctrl+M",
        "select": "S", "pan": "H", "fit": "F", "rotate_r": "Ctrl+R", "rotate_l": "Ctrl+L", "flip": "Ctrl+F", "cut": "Ctrl+X",
        "copy": "Ctrl+C", "paste": "Ctrl+V", "duplicate": "Ctrl+D", "delete": "Del", "undo": "Ctrl+Z", "redo": "Ctrl+Y"}


def _texts(menu: QMenu) -> list[str]:
    return [a.text().replace("&", "").partition("\t")[0] for a in menu.actions() if not a.isSeparator()]


def test_everything_has_its_place(window):  # noqa: F811
    win = window
    bar = {a.text().replace("&", ""): a.menu() for a in win.menuBar().actions()}
    assert list(bar) == ["File", "Edit", "View", "OpenDSS", "Library", "Tools", "Window", "Help"]
    for title, items in MENUS.items():
        assert _texts(bar[title]) == items.split(" | "), title
    for title, inside in (("Align", "In a row | In a column"), ("Color", " | ".join(win.color_mode.itemText(k) for k in range(7))),
                          ("Labels", "Names | Values | Phases | None"),
                          ("Docked", "Component | Script | Results | Messages | Console | Map")):
        sub = next(a.menu() for m in bar.values() for a in m.actions() if a.menu() and a.text().replace("&", "") == title)
        assert _texts(sub) == inside.split(" | "), title
    # one row of icons without text; the phases at its end
    shown = [win.toolbar.widgetForAction(a) for a in win.toolbar.actions() if not a.isSeparator()]
    want = [win.phase_buttons[n] if len(n) == 1 else win.draw_actions["Line"] if n == "LINE" else getattr(win, f"act_{n}")
            for n in TOOLBAR.split()]
    assert [w if w in win.phase_buttons.values() else w.defaultAction() for w in shown] == want
    assert all(w.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly for w in shown if isinstance(w, QToolButton))
    assert win.toolbar.height() <= 28 and win.menuBar().height() <= 25 and win.status.parentWidget().height() <= 26
    assert [win.side.tabText(k) for k in range(3)] == ["Selection", "Simulation", "Project"]
    # Settings and Results are in the Simulation tab too
    assert win.side.simulation.settings_button.toolTip() == win.act_circuit.toolTip()


def test_one_key_does_one_thing(window):  # noqa: F811
    win, taken = window, defaultdict(list)
    for a in win.findChildren(QAction):
        for k in a.shortcuts():
            taken[k.toString()].append(a.text())
    assert {k: v for k, v in taken.items() if len(v) > 1} == {}
    for name, key in KEYS.items():
        assert getattr(win, f"act_{name}").shortcut() == QKeySequence(key), name
    assert {c: a.shortcut().toString() for c, a in win.draw_actions.items()} == {
        "Line": "L", "Transformer": "T", "Load": "O", "Generator": "G", "Capacitor": "C", "Reactor": "R"}


def test_every_class_is_in_the_selection_menu(qtbot, window, case_copy, monkeypatch):  # noqa: F811
    win = window
    got, menu, chosen = [], QMenu(), []
    selection.fill_menu(menu, win.ctl.schema, chosen.append, lambda: None)
    for a in menu.actions():
        if a.menu():
            for c in a.menu().actions():
                got.append(c.text())
                c.trigger()
    assert sorted(got) == sorted(["Switch"] + [c.name for c in win.ctl.schema.classes.values()]) and len(set(got)) == len(got)
    usable = ["Switch"] + [c.name for c in win.ctl.schema.classes.values() if c.properties]
    assert sorted(chosen) == sorted(usable) and len(usable) >= 53
    assert _texts(win.select_menu) == _texts(menu)                         # the right button on an empty place
    assert _texts(win.library_menu) == _texts(menu)[:-1] + ["Draw click after click", "All classes..."]
    tree = win.library
    assert sorted(tree.topLevelItem(g).child(k).text(0) for g in range(tree.topLevelItemCount())
                  for k in range(tree.topLevelItem(g).childCount())) == sorted(got)
    # a class of a newer engine that no group names is still there
    monkeypatch.setattr(selection, "_GROUPS", selection._GROUPS[:3])
    title, rest = selection.groups(win.ctl.schema)[-1]
    assert title == "Other classes" and "Load" in [c.name for c in rest]


def test_the_menu_and_the_side_bar_show_the_same_choice(window):  # noqa: F811
    win = window
    view = next(a.menu() for a in win.menuBar().actions() if a.text() == "&View")
    color = next(a.menu() for a in view.actions() if a.menu() and "olor" in a.text())
    assert [a.isChecked() for a in color.actions()].index(True) == win.color_mode.currentIndex() == COLOR_BLACK
    color.actions()[3].trigger()
    assert win.color_mode.currentIndex() == 3
    win.color_mode.setCurrentIndex(1)
    assert [a.isChecked() for a in color.actions()] == [False, True, False, False, False, False, False]


def test_f2_solves_and_stops(qtbot, window, case_copy):  # noqa: F811
    win = window
    _open(qtbot, win, case_copy("ieee123"))
    errors = []
    win.ctl.message.connect(lambda level, text: errors.append(text) if level == "error" else None)
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()
        assert "Stop" in win.act_solve.text() and win.ctl.study_running
    assert "Solve" in win.act_solve.text() and not win.ctl.study_running
    # a long study, with the mode of the Simulation tab
    page = win.side.simulation
    page.mode.setCurrentText("Yearly")
    page.number.setText(str(8760 * 20))
    win.act_solve.trigger()
    assert win.ctl.study_running and "Stop" in win.act_solve.text()
    qtbot.wait(700)
    with qtbot.waitSignal(win.ctl.study_finished, timeout=T) as end:
        win.act_solve.trigger()
    assert end.args == [False] and "Solve" in win.act_solve.text() and errors == []
    # and the plain Solve, also while the circuit is still being built
    page.mode.setCurrentIndex(0)
    with qtbot.waitSignal(win.ctl.study_finished, timeout=T) as end:
        win.act_solve.trigger()
        win.act_solve.trigger()
    assert end.args == [False] and errors == []
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()
    assert win.ctl.results["converged"]


def test_f5_solves_first_and_f8_goes_to_the_curves(qtbot, window, tmp_path):  # noqa: F811
    win = window
    (tmp_path / "d.dss").write_bytes(DAILY)
    _open(qtbot, win, tmp_path / "d.dss")
    solves = []
    win.ctl.solved.connect(lambda _res: solves.append(1))
    assert not win.results_dock.isVisible()
    win.act_results.trigger()
    qtbot.waitUntil(lambda: win.results_dock.isVisible() and win.results.elements.values is not None, timeout=T)
    assert len(solves) == 1 and win.results.table.rowCount() == 2
    win.results_dock.close()
    win.act_results.trigger()                                              # nothing changed: just open it
    qtbot.wait(300)
    assert win.results_dock.isVisible() and len(solves) == 1
    # an edit makes the results old: F5 solves again
    before = win.vmin.copy()
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win._apply_edits("kW", [SetProperty("Load", "l", "kW", "4000")], lambda ok, error: None)
        win.act_results.trigger()
    assert win.vmin[win.project.model.bus_index["b2"]] < before[win.project.model.bus_index["b2"]]
    # F8 shows the curve of the monitor
    win.side.simulation.mode.setCurrentText("Daily")
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()
    win.results_dock.close()
    win.act_plot.trigger()
    qtbot.waitUntil(lambda: win.results_dock.isVisible(), timeout=T)
    assert win.results.tabs.currentWidget() is win.results.monitor_page and win.results.monitor_chart.ax.lines


def test_the_simulation_tab_says_what_it_will_use(qtbot, window, tmp_path):  # noqa: F811
    win, page = window, window.side.simulation
    (tmp_path / "d.dss").write_bytes(DAILY + b"set mode=daily number=12 stepsize=30m loadmult=0.9\n")
    _open(qtbot, win, tmp_path / "d.dss")
    assert page.spec() is None                                             # as in the script
    qtbot.waitUntil(lambda: page.number.placeholderText() == "12", timeout=T)
    assert "Daily" in page.mode.itemText(0) and page.stepsize.placeholderText() == "30m"
    assert page.loadmult.placeholderText() == "0.9" and not page.number.isEnabled()
    page.mode.setCurrentText("Yearly")
    assert (page.number.placeholderText(), page.stepsize.placeholderText()) == ("8760", "1h") and page.number.isEnabled()
    spec = page.spec()
    assert (spec.mode, spec.number, spec.stepsize, spec.hour, spec.loadmult, spec.controlmode) == ("Yearly", 8760, "1h", None, None, None)
    page.mode.setCurrentText("DutyCycle")                                  # it goes on with the number of the script
    assert (page.spec().number, page.spec().stepsize, page.spec().label) == (12, "1s", "DutyCycle, 12 x 1s")
    page.mode.setCurrentText("Yearly")
    for w, text in ((page.number, "48"), (page.stepsize, "15m"), (page.hour, "6"), (page.loadmult, "1,1")):
        w.setText(text)
    page.controlmode.setCurrentText("Off")
    spec = page.spec()
    assert (spec.number, spec.stepsize, spec.hour, spec.loadmult, spec.controlmode) == (48, "15m", 6.0, 1.1, "Off")
    page.mode.setCurrentText("Snapshot")                                   # one solution: no number, no step
    assert not page.number.isEnabled() and page.spec().number is None and page.spec().stepsize is None
    assert [page.mode.itemData(k) for k in range(1, page.mode.count())] == list(MODES)


def test_windows_open_where_they_were_left(qtbot):
    def start() -> MainWindow:
        w = MainWindow()
        qtbot.addWidget(w)
        w.resize(1300, 850)
        w.show()
        qtbot.waitExposed(w)
        return w

    win = start()
    assert not any(d.isVisible() for d in win.windows)                     # closed until they are asked for
    for act in (win.act_console, win.act_messages):
        act.trigger()
    screen = win.screen().availableGeometry()
    place = QRect(screen.x() + 210, screen.y() + 160, 500, 210)
    win.console_dock.setGeometry(place)
    win.messages_dock.set_docked(True)
    assert win.dockWidgetArea(win.messages_dock) == Qt.DockWidgetArea.BottomDockWidgetArea
    win.results_dock.set_docked(True)                                      # both below: one tab for each
    assert win.tabifiedDockWidgets(win.results_dock) == [win.messages_dock]
    win.console_dock.close()
    win.act_console.trigger()
    assert win.console_dock.geometry() == place
    win.close()

    win = start()
    assert not win.console_dock.isVisible() and win.console_dock.isFloating()
    assert not win.messages_dock.isFloating() and not win.results_dock.isFloating()
    assert not win.messages_dock.isHidden() and not win.results_dock.isHidden()
    win.act_console.trigger()
    assert win.console_dock.geometry() == place
    # the title bar moves it and nothing else: only the menu docks it
    win.messages_dock.close()
    win.act_messages.trigger()
    assert not win.messages_dock.isFloating() and win.messages_dock.isVisible()
    win.close()


def test_the_keys_work_in_every_window(qtbot, window, case_copy):  # noqa: F811
    """F2, F5, Ctrl+S...: also while one of the other windows is in front."""
    win, saved = window, []
    _open(qtbot, win, case_copy("ieee13"))
    whole = [getattr(win, f"act_{n}") for n in "new open save circuit solve results plot script map keys".split()]
    win.act_save.triggered.connect(lambda _on: saved.append(QApplication.activeWindow()))
    for d in win.windows:
        assert all(a in d.actions() for a in whole), d.objectName()
        d.open()
        _key(win, Qt.Key.Key_S, at=d)
        assert len(saved) == 1, d.objectName()
        saved.clear()
        d.close()
    win.results_dock.set_docked(True)                                      # and docked: once, not twice
    _key(win, Qt.Key.Key_S, at=win.results_dock)
    assert len(saved) == 1


def test_messages_opens_by_itself_when_something_goes_wrong(qtbot, window, case_copy):  # noqa: F811
    win = window
    _open(qtbot, win, case_copy("ieee13"))
    unread = lambda: not win.status.messages.icon().isNull()               # noqa: E731
    assert not win.messages_dock.isVisible() and not unread()
    win.ctl.message.emit("warning", "look at this")                        # a mark beside the button
    assert not win.messages_dock.isVisible() and unread()
    win.status.messages.click()
    assert win.messages_dock.isVisible() and not unread()
    win.messages_dock.close()
    win.activateWindow()
    win.canvas.setFocus()
    win.ctl.message.emit("error", "the script has an error")
    qtbot.wait(100)
    assert win.messages_dock.isVisible() and QApplication.activeWindow() is not win.messages_dock
    assert "the script has an error" in win.messages.toPlainText()


def test_the_project_tree_keeps_its_branches_open(qtbot, window, case_copy):  # noqa: F811
    win, tree = window, window.explorer.tree
    _open(qtbot, win, case_copy("ieee13"))
    assert tree.topLevelItem(0).text(0) == "ObjectList (%d)" % sum(map(len, win.explorer._objects.values()))

    def branch(cls):
        top = tree.topLevelItem(0)
        return next(top.child(k) for k in range(top.childCount()) if top.child(k).text(0).startswith(cls + " ("))

    assert branch("Load").text(0) == "Load (15)" and not branch("Load").icon(0).isNull()
    branch("Load").setExpanded(True)
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win._select_object("Load", "671")
        win.act_delete.trigger()
    assert branch("Load").text(0) == "Load (14)" and branch("Load").isExpanded() and not branch("Line").isExpanded()


def test_closing_twice_is_harmless(qtbot, window):  # noqa: F811
    window.close()
    window.winId()                                                          # (Qt does this for a window beside it)
    assert window.close()


def test_the_help_lists_every_key(window):  # noqa: F811
    from dssdraw.ui.help import KeysDialog

    d = KeysDialog(window)
    shown = " ".join(d.table.item(r, 0).text() for r in range(d.table.rowCount()))
    for key in (*KEYS.values(), "L", "T", "O", "G"):
        assert key in shown.split(), key
    d.close()
