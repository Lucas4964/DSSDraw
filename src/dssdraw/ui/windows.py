"""The windows beside the main one: component, script, results, messages, console, map.

Each one opens where it was left.  It floats over the drawing, or stays docked at one side of
it: the user chooses, and both the choice and the place are remembered.
"""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QPainter
from PyQt6.QtWidgets import QDockWidget, QLineEdit, QMainWindow, QStyleOptionDockWidget, QWidget

from . import settings, theme

RIGHT, BELOW = Qt.DockWidgetArea.RightDockWidgetArea, Qt.DockWidgetArea.BottomDockWidgetArea
_AREAS = {RIGHT: Qt.DockWidgetArea.LeftDockWidgetArea | RIGHT, BELOW: Qt.DockWidgetArea.TopDockWidgetArea | BELOW}


class ToolWindow(QDockWidget):
    """``corner(size)`` gives its first place, in screen coordinates.  ``side`` is where it docks,
    ``room`` how much of the main window it takes there."""

    closing = pyqtSignal()                              # its X, or close()
    docked = pyqtSignal(bool)

    def __init__(self, main: QMainWindow, key: str, title: str, widget: QWidget, size: QSize, side, room: int, corner):
        super().__init__(title, main)
        self.setObjectName(key)
        self.setWidget(widget)
        self.key, self.first_size, self.side, self.room, self.corner = key, size, side, room, corner
        place = settings.store().value(f"{key}/place")
        self.place: QRect | None = place if isinstance(place, QRect) and place.isValid() else None
        stay, shown = (str(settings.store().value(f"{key}/{what}", "false")).lower() == "true" for what in ("docked", "open"))
        main.addDockWidget(side, self)
        self.topLevelChanged.connect(self._on_floating)
        if stay:
            self._on_floating(False)
            self._join()
            self.setVisible(shown)
        else:
            self.hide()                                 # (or it would appear for an instant)
            self.setFloating(True)
            self._on_floating(True)
        self.visibilityChanged.connect(self._on_visible)

    # ------------------------------------------------------------ opening
    def open(self, focus: QWidget | None = None, activate: bool = True) -> None:
        """Show it, in front of the others.  Without ``activate`` the keyboard stays where it is."""
        if not self.isVisible():
            if self.isFloating():
                self._place()
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, not activate)
            self.show()
        self.raise_()
        if activate:
            self.activateWindow()
            if focus is not None:
                focus.setFocus()
                if isinstance(focus, QLineEdit):
                    focus.selectAll()                                 # ready to type over

    def _place(self) -> None:
        """Where it was last; its title bar must be reachable on some screen (one may be gone)."""
        g = self.place
        if g is None or not any(s.availableGeometry().intersected(QRect(g.x(), g.y() - 30, g.width(), 60)).width() >= 80
                                for s in QGuiApplication.screens()):
            size = self.first_size.boundedTo(QSize(self.first_size.width(), max(self.parentWidget().height() - 140, 300)))
            g = QRect(self.corner(size), size)
        self.setGeometry(g)

    def set_docked(self, on: bool) -> None:
        if on == (not self.isFloating()):
            return
        if on:
            if self.isVisible():
                self.place = self.geometry()
            self.setFloating(False)
            self.show()
            self._join()
            self.parentWidget().resizeDocks([self], [self.room], Qt.Orientation.Horizontal if self.side == RIGHT else
                                            Qt.Orientation.Vertical)
        else:
            self.setFloating(True)
            if not self.isVisible():
                self._place()
                self.show()

    def _join(self) -> None:
        """Share the side with the windows already docked there, one tab for each."""
        main = self.parentWidget()
        for d in main.findChildren(ToolWindow):
            if d is not self and d.side == self.side and not d.isFloating() and not d.isHidden():
                main.tabifyDockWidget(d, self)
                self.raise_()
                return

    def save(self) -> None:
        """Remember the place and the choice for the next time the program starts."""
        s = settings.store()
        s.setValue(f"{self.key}/docked", not self.isFloating())
        s.setValue(f"{self.key}/open", not self.isHidden())
        if self.isFloating() and self.isVisible():
            self.place = self.geometry()
        if self.place is not None:
            s.setValue(f"{self.key}/place", self.place)

    # ------------------------------------------------------------- events
    def _on_floating(self, floating: bool) -> None:
        # while it floats only the menu or its button docks it: not a drag that ends near a
        # side, nor a double click on the title bar (see event)
        self.setAllowedAreas(Qt.DockWidgetArea.NoDockWidgetArea if floating else _AREAS[self.side])
        if floating:                                    # Qt gives it the frame of a tool palette
            shown, place = self.isVisible(), self.place
            theme.plain(self)                           # (this hides it, see _on_visible)
            self.place = place
            if shown:
                self._place()
                self.show()
        self.docked.emit(not floating)

    def _on_visible(self, visible: bool) -> None:
        if not visible and self.isFloating():           # closed: it opens there again
            self.place = self.geometry()

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.NonClientAreaMouseButtonDblClick and self.isFloating():
            return True
        return super().event(e)

    def paintEvent(self, e) -> None:
        """Its title while it is docked (Qt cuts the text of one with a style sheet)."""
        if self.isFloating():
            return super().paintEvent(e)
        o = QStyleOptionDockWidget()
        self.initStyleOption(o)
        p = QPainter(self)
        p.fillRect(o.rect, theme.brush(theme.TAB))
        p.setPen(QColor(theme.LINE))
        p.drawRect(o.rect.adjusted(0, 0, -1, -1))
        p.setPen(QColor(theme.TEXT))
        room = o.rect.adjusted(7, 0, -40, 0)
        p.drawText(room, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(o.title, Qt.TextElideMode.ElideRight, room.width()))

    def showEvent(self, e) -> None:
        if self.isWindow():
            theme.frame(self)
        super().showEvent(e)

    def closeEvent(self, e) -> None:
        self.closing.emit()
        super().closeEvent(e)


def beside(page: QWidget, right: int = 20, top: int = 60):
    """First place of a window: over the right side of the drawing."""
    return lambda size: page.mapToGlobal(QPoint(max(page.width() - size.width() - right, 10), top))


def over(page: QWidget, dx: int = 0, dy: int = 0):
    """First place of a window: over the middle of the drawing, a little beside the others."""
    return lambda size: page.mapToGlobal(QPoint(max((page.width() - size.width()) // 2 + dx, 10),
                                                max((page.height() - size.height()) // 2 + dy, 10)))
