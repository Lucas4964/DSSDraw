"""Nothing is lost from the window either: closing during an edit, a save that fails,
files changed by another program, a program that stops, and errors in the program itself."""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox

from dssdraw.engine.client import EngineCrashed
from dssdraw.project.planner import SetProperty
from dssdraw.ui import errors
from dssdraw.ui.main_window import MainWindow

T = 30_000
MASTER = b"clear\nnew circuit.x basekv=12.47\nnew line.l1 bus1=sourcebus bus2=b length=1 units=km\nredirect loads.dss\n"
LOADS = b"new load.a bus1=b kv=12.47 kw=100 pf=0.9\n"
SAVE, DISCARD, CANCEL = (getattr(QMessageBox.StandardButton, n) for n in ("Save", "Discard", "Cancel"))


@pytest.fixture
def windows(qtbot, monkeypatch):
    """Opens windows; at the end they close without questions."""
    def start(master=None):
        w = MainWindow()
        qtbot.addWidget(w, before_close_func=lambda w: setattr(w, "_confirm_discard", lambda: True))
        w._ask = lambda *_a: pytest.fail("no question expected")
        with qtbot.waitSignal(w.ctl.schema_ready, timeout=T):
            w.ctl.start()
        if master is not None:
            with qtbot.waitSignal(w.ctl.project_loaded, timeout=T):
                w.ctl.open(master)
        return w

    return start


@pytest.fixture
def files(tmp_path):
    master, loads = tmp_path / "c" / "m.dss", tmp_path / "c" / "loads.dss"
    master.parent.mkdir()
    master.write_bytes(MASTER)
    loads.write_bytes(LOADS)
    return master, loads


def _answers(monkeypatch, *replies):
    """The answers to "Save the changes?", in order."""
    left = list(replies)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: left.pop(0))
    return left


def _edit(win, value="2"):
    return win.ctl.apply(SetProperty("Line", "l1", "length", value))


def test_a_closed_window_does_not_react(qtbot, windows, files):
    win = windows(files[0])
    win.close()
    win.ctl.check_outside()                                       # nothing, not an error
    with qtbot.captureExceptions() as errs:
        app = QApplication.instance()
        app.applicationStateChanged.emit(app.applicationState())
        qtbot.wait(20)
    assert errs == []


def test_closing_right_after_an_edit(qtbot, windows, files, monkeypatch):
    master, _ = files
    win = windows(master)
    gate = threading.Event()
    win.ctl.session_exec.submit(gate.wait, 20)                    # OpenDSS is still at work
    _edit(win)
    assert not win.dirty                                          # the window does not know it yet
    threading.Timer(0.3, gate.set).start()
    left = _answers(monkeypatch, CANCEL, SAVE)
    assert win._confirm_discard() is False and win.dirty and len(left) == 1
    _edit(win, "3")
    assert win._confirm_discard() is True
    assert b"length=3" in master.read_bytes()

    # an undo under way, back to what is saved: nothing to ask
    _edit(win, "4").result(timeout=20)
    win.ctl.undo()
    assert win._confirm_discard() is True


def test_a_save_that_fails_keeps_the_window_open(qtbot, windows, files, monkeypatch):
    master, _ = files
    win = windows(master)
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: said.append(a[2]))
    replace = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError(13, "in use")) if
                        str(b).endswith(".dss") else replace(a, b))
    _edit(win)
    _answers(monkeypatch, SAVE)
    assert win._confirm_discard() is False and win.dirty and "in use" in said[0]
    assert master.read_bytes() == MASTER
    monkeypatch.setattr(os, "replace", replace)
    win.save()
    qtbot.waitUntil(lambda: not win.dirty, timeout=T)
    assert b"length=2" in master.read_bytes()


def test_files_changed_by_another_program(qtbot, windows, files, monkeypatch):
    master, loads = files
    win = windows(master)
    asked = []

    def ask(answer):
        win._ask = lambda title, text, buttons: asked.append(text) or answer

    # back in the window: reload
    ask(0)
    loads.write_bytes(LOADS + b"new load.b bus1=b kv=12.47 kw=50 pf=0.9\n")
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        win._on_app_state(QApplication.instance().applicationState().ApplicationActive)
    assert win.project.objects["Load"] == ["a", "b"] and "loads.dss" in asked.pop() and not win.dirty

    # keep mine: unsaved now, and asked only once
    ask(1)
    loads.write_bytes(LOADS)
    win.ctl.check_outside()
    qtbot.waitUntil(lambda: win.dirty, timeout=T)
    win.ctl.check_outside()
    win.ctl.session_exec.submit(lambda: None).result(timeout=20)
    qtbot.wait(50)
    assert len(asked) == 1 and win.project.objects["Load"] == ["a", "b"]
    _edit(win).result(timeout=20)
    win.save()
    qtbot.waitUntil(lambda: not win.dirty, timeout=T)
    assert b"load.b" in loads.read_bytes()

    # noticed when saving, here on the way out
    _edit(win, "9")
    loads.write_bytes(LOADS)
    _answers(monkeypatch, SAVE)
    assert win._confirm_discard() is True and len(asked) == 2
    assert b"load.b" in loads.read_bytes() and b"length=9" in master.read_bytes()


def test_recovery_after_a_sudden_end(qtbot, windows, files):
    master, loads = files
    win = windows(master)
    copy = win.ctl.recovery.path
    assert not copy.exists()
    _edit(win, "5")
    qtbot.waitUntil(copy.exists, timeout=T)

    # another window with the same circuit leaves the copy alone
    other = windows(master)
    assert not other.ctl.recovery.mine and copy.exists()
    other._confirm_discard = lambda: True
    other.close()
    assert copy.exists()

    # the program is gone: the lock is free and the copy stays
    win.ctl.recovery._lock.unlock()
    win.ctl.recovery = None
    win.ctl.check_outside = lambda: None
    new = windows()
    texts = []
    new._ask = lambda _t, text, _b: texts.append(text) or 0
    with qtbot.waitSignal(new.ctl.model_changed, timeout=T):
        new.ctl.open(master)
    assert len(texts) == 1 and new.dirty and master.read_bytes() == MASTER
    new._select_object("Line", "l1")
    qtbot.waitUntil(lambda: new.props.current == ("Line", "l1") and new.props.value("length") == "5", timeout=T)
    with qtbot.waitSignal(new.ctl.model_changed, timeout=T):
        new.act_undo.trigger()
    qtbot.waitUntil(lambda: not copy.exists(), timeout=T)         # nothing unsaved, no copy
    with qtbot.waitSignal(new.ctl.model_changed, timeout=T):
        new.ctl.redo()
    qtbot.waitUntil(copy.exists, timeout=T)
    new.save()
    qtbot.waitUntil(lambda: not copy.exists(), timeout=T)
    assert b"length=5" in master.read_bytes()

    # closing, also without saving, leaves nothing behind
    _edit(new, "6")
    qtbot.waitUntil(copy.exists, timeout=T)
    new._confirm_discard = lambda: True
    new.close()
    assert not copy.exists()


def test_recovery_that_fails(qtbot, windows, files, monkeypatch):
    """The copy cannot be brought back: it is kept as plain files."""
    master, _loads = files
    win = windows(master)
    copy = win.ctl.recovery.path
    _edit(win, "5")
    qtbot.waitUntil(copy.exists, timeout=T)
    left = copy.read_bytes()
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.ctl.undo()
    qtbot.waitUntil(lambda: not copy.exists(), timeout=T)

    messages = []
    win.ctl.message.connect(lambda level, text: messages.append((level, text)))
    copy.write_bytes(left)
    found, _when = win.ctl.recovery.read()
    def fail(*_a, **_k):
        raise EngineCrashed("the engine stopped")

    monkeypatch.setattr(win.ctl.session, "_build", fail)
    win.ctl.restore(found)
    qtbot.waitUntil(lambda: any(level == "error" for level, _t in messages), timeout=T)
    folder = [t for level, t in messages if level == "error"][-1].split(" are in ")[1]
    assert b"length=5" in (Path(folder) / "m.dss").read_bytes()
    assert not win.dirty and win.project.objects["Line"] == ["l1"]


def test_an_error_in_the_program_does_not_end_it(qtbot, windows, files, monkeypatch, capsys):
    win = windows(files[0])
    monkeypatch.setattr(errors, "_told", set())

    def fail():
        raise ValueError("a fault in a slot")

    hook = sys.excepthook, threading.excepthook
    try:
        errors.install()
        for _ in range(2):                                        # the second time it only goes to the log
            try:
                fail()
            except ValueError:
                sys.excepthook(*sys.exc_info())
            box = errors._box
            if box is not None:
                assert "a fault in a slot" in box.text() and str(errors.log_file()) in box.text()
                box.accept()
        assert errors._box is None and len(errors._told) == 1
    finally:
        sys.excepthook, threading.excepthook = hook
        for h in errors.log.handlers[:]:
            h.close()
            errors.log.removeHandler(h)
    text = errors.log_file().read_text(encoding="utf-8")
    assert text.count("ValueError: a fault in a slot") == 2 and "in fail" in text
    assert _edit(win).result(timeout=20)[0].ok
