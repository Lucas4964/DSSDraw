"""Real mouse and keyboard input for the canvas: events go through the widget's
own handlers, with the buttons held during moves (QTest.mouseMove drops them)."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent, QWheelEvent
from PyQt6.QtWidgets import QApplication

LEFT, RIGHT, MIDDLE = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton
NOMOD = Qt.KeyboardModifier.NoModifier


def _send(view, kind, pos: QPoint, button, buttons, mods=NOMOD) -> None:
    vp = view.viewport()
    p = QPointF(pos)
    QApplication.sendEvent(vp, QMouseEvent(kind, p, QPointF(vp.mapToGlobal(pos)), button, buttons, mods))


def press(view, pos, button=LEFT, mods=NOMOD):
    _send(view, QEvent.Type.MouseButtonPress, pos, button, button, mods)


def move(view, pos, held=Qt.MouseButton.NoButton, mods=NOMOD):
    _send(view, QEvent.Type.MouseMove, pos, Qt.MouseButton.NoButton, held, mods)


def release(view, pos, button=LEFT, mods=NOMOD):
    _send(view, QEvent.Type.MouseButtonRelease, pos, button, Qt.MouseButton.NoButton, mods)


def click(view, pos, button=LEFT, mods=NOMOD):
    move(view, pos)
    press(view, pos, button, mods)
    release(view, pos, button, mods)


def drag(view, a: QPoint, b: QPoint, button=LEFT, mods=NOMOD, steps: int = 5):
    move(view, a)
    press(view, a, button, mods)
    for k in range(1, steps + 1):
        move(view, a + (b - a) * (k / steps), button, mods)
    release(view, b, button, mods)


def wheel(view, pos: QPoint, notches: float):
    vp = view.viewport()
    ev = QWheelEvent(QPointF(pos), QPointF(vp.mapToGlobal(pos)), QPoint(), QPoint(0, int(120 * notches)),
                     Qt.MouseButton.NoButton, NOMOD, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(vp, ev)
