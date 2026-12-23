"""M5: editing from the UI - property panel, script editor and console stay
consistent with the document and the engine; undo restores everything."""

from __future__ import annotations

import pytest
from PyQt6.QtWidgets import QComboBox

from dssdraw.ui.main_window import MainWindow

T = 120_000


@pytest.fixture
def window(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    with qtbot.waitSignal(win.ctl.schema_ready, timeout=T):
        win.ctl.start()
    yield win
    win.dirty = False                          # never block teardown on the save prompt
    win.script._pending = False
    win.close()


def _engine(win, prop, winding=None):
    """The value the window got from the engine (not one just typed)."""
    return None if win.props.pending or win.props._sent else win.props.value(prop, winding)


def _type(win, prop, value, winding=None):
    win.props.set_value(prop, value, winding)
    win.props.ok()


def _select(qtbot, win, cls, name):
    win._select_object(cls, name)
    qtbot.waitUntil(lambda: win.props.current == (cls, name) and win.props.table.rowCount() > 0, timeout=T)


def test_edit_from_panel_script_and_console(qtbot, window, case_copy):
    win = window
    master = case_copy("ieee13")
    original = master.read_bytes()
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        win.ctl.open(master)
    session = win.project.session

    # 1. property panel -> transaction -> engine value, script text, dirty title
    _select(qtbot, win, "Line", "650632")
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        _type(win, "length", "2500")
    qtbot.waitUntil(lambda: _engine(win, "length") == "2500", timeout=T)
    assert "Length=2500" in win.script.edit.toPlainText()
    assert win.windowTitle() == "dssdraw - [IEEE13Nodeckt.dss]" and win.status.modified.text() == "Modified"

    # 2. typed editors come from the schema (enum -> combo with the engine's values)
    table = win.props.table
    at = next(k for k, c in table.cells.items() if c.info.name == "units")
    editor = table.itemDelegate().createEditor(table, None, table.model().index(*at))
    assert isinstance(editor, QComboBox) and editor.findText("ft") >= 0

    # 3. an edit the engine rejects is rolled back; the panel keeps what was typed and says why
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T) as blocker:
        _type(win, "phases", "x")
    assert not blocker.args[0].ok and blocker.args[0].rolled_back
    qtbot.waitUntil(lambda: bool(win.props.status.text()), timeout=T)
    assert win.props.pending == [("phases", "x", None)]
    win.props.cancel()
    assert _engine(win, "phases") == "3" and not win.props.status.text()

    # 4. script editor: typing + commit -> RawText transaction -> panel updates
    text = win.script.edit.toPlainText().replace("Length=2500", "Length=3000")
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.script.edit.setPlainText(text)
        win.script.commit()
    qtbot.waitUntil(lambda: _engine(win, "length") == "3000", timeout=T)
    assert not win.props.read_only

    # 5. console: model-changing commands are journaled into the script
    out = []
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.ctl.console("New Load.cx bus1=671.1 phases=1 kV=2.4 kW=5", out.append)
    qtbot.waitUntil(lambda: bool(out), timeout=T)
    assert "cx" in [n.lower() for n in win.project.objects["Load"]]
    assert "New Load.cx" in win.script.edit.toPlainText()
    assert out[0].error_code == 0 and "recorded" in out[0].result

    # 6. per-winding edit (transformer winding 2)
    _select(qtbot, win, "Transformer", "XFM1")
    other = _engine(win, "%R", 1)
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        _type(win, "%R", "0.7", 2)
    qtbot.waitUntil(lambda: _engine(win, "%R", 2) == "0.7", timeout=T)
    assert _engine(win, "%R", 1) == other

    # 7. the Model engine equals a fresh replay of the edited document
    assert win.ctl.session_exec.submit(session.check_consistency).result(timeout=60) == []

    # 8. undo everything -> the original bytes, a clean title
    for _ in range(4):
        with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
            win.ctl.undo()
    assert win.ctl.session_exec.submit(lambda: next(iter(session.buffers.values()))).result() == original
    assert win.status.modified.text() == ""
    assert "Length=2000" in win.script.edit.toPlainText()
