"""The look of the program: a classic engineering tool.

Flat surfaces in grey blue, square corners, one-pixel lines and small letters, always light.
The colours and sizes follow ``docs/previa-interface.html``.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtCore import QDir, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QPalette, QWindow
from PyQt6.QtWidgets import QApplication, QWidget

from . import icons

FACE, MENU, STATUS = "#d9e4ed", "#e6ecf2", "#f0f0f0"
TITLE = "#87b3ce"                         # title bar of the windows
TAB, LINE, FIELD, GRID = "#bdd0e1", "#a1b6c4", "#728bab", "#92b2cb"
HOT, CURRENT = "#ffdb90", "#f2da74"       # what the pointer or the keyboard is on
BUTTON, MAIN_BUTTON = "#e6edf3", "#a2cded"
POPUP, POPUP_LINE = "#f3f6f9", "#8aa5ba"
TRACK, THUMB = "#dde7ef", "#b4c9db"
TEXT, DISABLED, ERROR = "#000000", "#8494a1", "#c00000"
TYPED = "#0033cc"                                       # a value that is not in the circuit yet
BUS_NAME = "#c00000"                      # in the grids of the windows
PHASES = {1: "#e00000", 2: "#009a00", 3: "#0030d0", 4: "#808080"}
FONT, FONT_PX = "Tahoma", 11
ROW = 21                                  # height of a row in the grids

_SHEET = """
QMenuBar { background: %(MENU)s; spacing: 0; }
QMenuBar::item { background: transparent; padding: 4px 8px; }
QMenuBar::item:selected, QMenuBar::item:pressed { background: %(HOT)s; }
QMenu { background: %(POPUP)s; border: 1px solid %(POPUP_LINE)s; padding: 1px; }
QMenu::item { padding: 3px 22px 3px 8px; }
QMenu::item:selected { background: %(HOT)s; color: %(TEXT)s; }
QMenu::item:disabled { color: %(DISABLED)s; }
QMenu::separator { height: 1px; background: %(LINE)s; margin: 2px 1px 2px 26px; }
QMenu::icon { padding-left: 5px; }
QMenu::indicator { width: 11px; height: 11px; left: 7px; }
QMenu::indicator:non-exclusive:checked { image: url(theme:check.svg); }
QMenu::indicator:exclusive:checked { image: url(theme:dot.svg); }
QMenu::right-arrow { image: url(theme:submenu.svg); width: 9px; height: 9px; right: 6px; }

QToolBar { background: %(FACE)s; border: 0; border-bottom: 1px solid %(LINE)s; padding: 1px 3px; spacing: 0; }
QToolBar::separator { background: %(LINE)s; width: 1px; margin: 3px; }
QToolButton { background: transparent; border: 1px solid transparent; padding: 2px; }
QToolBar QToolButton { padding: 1px; }
QToolButton:hover { background: #eef3f7; border-color: %(LINE)s; }
QToolButton:pressed, QToolButton:checked { background: #c3d5e4; border-color: %(FIELD)s; }

QPushButton { background: %(BUTTON)s; border: 1px solid %(LINE)s; padding: 3px 10px; min-height: 14px; }
QPushButton:hover { background: #f2f6f9; border-color: %(FIELD)s; }
QPushButton:pressed { background: %(TAB)s; border-color: %(FIELD)s; }
QPushButton:checked { background: %(HOT)s; }
QPushButton:default { background: %(MAIN_BUTTON)s; border-color: #7fa9c5; }
QPushButton:default:hover { background: #b4d8f2; }
QPushButton:focus { border-color: %(FIELD)s; }
QPushButton:disabled { background: #dfe7ee; color: %(DISABLED)s; border-color: #b9c8d3; }
QDialogButtonBox { button-layout: 0; dialogbuttonbox-buttons-have-icons: 0; }
QDialogButtonBox QPushButton { min-width: 68px; }

QLineEdit, QAbstractSpinBox, QComboBox, QPlainTextEdit, QTextEdit {
    background: #ffffff; border: 1px solid %(FIELD)s; selection-background-color: #a2cded; selection-color: %(TEXT)s; }
QLineEdit { padding: 1px 2px; placeholder-text-color: #5f7180; }
QLineEdit:read-only { background: #e9eff4; border-color: %(LINE)s; }
QAbstractSpinBox { padding: 1px 1px; }
QComboBox { padding: 1px 2px 1px 3px; min-height: 14px; }
QLineEdit:disabled, QAbstractSpinBox:disabled, QComboBox:disabled { background: #e9eff4; color: %(DISABLED)s; border-color: %(LINE)s; }
QComboBox::drop-down { width: 15px; border: 0; }
QComboBox::down-arrow { image: url(theme:down.svg); width: 9px; height: 9px; }
QComboBox QAbstractItemView { background: #ffffff; border: 1px solid %(FIELD)s; selection-background-color: %(HOT)s;
    selection-color: %(TEXT)s; outline: 0; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { width: 14px; border: 0; background: transparent; }
QAbstractSpinBox::up-arrow { image: url(theme:small-up.svg); width: 7px; height: 5px; }
QAbstractSpinBox::down-arrow { image: url(theme:small-down.svg); width: 7px; height: 5px; }

QTabWidget::pane { background: %(FACE)s; border: 1px solid %(LINE)s; top: -1px; }
QTabWidget::tab-bar { left: 3px; }
QTabBar { background: transparent; }
QTabBar::tab { background: %(TAB)s; border: 1px solid %(LINE)s; padding: 2px 6px 3px 6px; margin: 2px 0 0 0; }
QTabBar::tab:selected { background: %(FACE)s; border-bottom-color: %(FACE)s; margin-top: 0; padding-bottom: 5px; }
QTabBar::tab:middle, QTabBar::tab:last { margin-left: -1px; }

QTreeView, QListView, QTableView { background: #ffffff; border: 1px solid %(FIELD)s; gridline-color: %(GRID)s; outline: 0;
    selection-background-color: %(HOT)s; selection-color: %(TEXT)s; }
QFrame#paper { background: #ffffff; border: 1px solid %(FIELD)s; }
QTreeView::item { min-height: 16px; border: 0; }
QTreeView::item:selected { background: %(HOT)s; color: %(TEXT)s; }
QTreeView::branch { background: #ffffff; }
QTreeView::branch:has-children:closed { image: url(theme:closed.svg); }
QTreeView::branch:has-children:open { image: url(theme:opened.svg); }
QHeaderView { background: %(FACE)s; border: 0; }
QHeaderView::section { background: %(FACE)s; border: 0; border-right: 1px solid %(GRID)s; border-bottom: 1px solid %(GRID)s;
    padding: 2px 4px; }
QTableCornerButton::section { background: %(FACE)s; border: 0; border-right: 1px solid %(GRID)s; border-bottom: 1px solid %(GRID)s; }

QScrollBar { background: %(TRACK)s; border: 0; }
QScrollBar:vertical { width: 17px; margin: 17px 0; }
QScrollBar:horizontal { height: 17px; margin: 0 17px; }
QScrollBar::handle { background: %(THUMB)s; border: 1px solid %(LINE)s; }
QScrollBar::handle:hover { background: #a6bfd4; }
QScrollBar::handle:vertical { min-height: 24px; }
QScrollBar::handle:horizontal { min-width: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { background: %(TAB)s; border: 1px solid %(LINE)s; subcontrol-origin: margin; }
QScrollBar::add-line:vertical { height: 15px; subcontrol-position: bottom; }
QScrollBar::sub-line:vertical { height: 15px; subcontrol-position: top; }
QScrollBar::add-line:horizontal { width: 15px; subcontrol-position: right; }
QScrollBar::sub-line:horizontal { width: 15px; subcontrol-position: left; }
QScrollBar::up-arrow { image: url(theme:up.svg); width: 9px; height: 9px; }
QScrollBar::down-arrow { image: url(theme:down.svg); width: 9px; height: 9px; }
QScrollBar::left-arrow { image: url(theme:left.svg); width: 9px; height: 9px; }
QScrollBar::right-arrow { image: url(theme:right.svg); width: 9px; height: 9px; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QAbstractScrollArea::corner { background: %(TRACK)s; }

QGroupBox { border: 1px solid %(LINE)s; margin-top: 7px; padding-top: 6px; }
QGroupBox::title { subcontrol-origin: margin; left: 7px; padding: 0 2px; color: #44617f; }
QCheckBox::indicator, QRadioButton::indicator { width: 11px; height: 11px; border: 1px solid %(LINE)s; background: #ffffff; }
QRadioButton::indicator { border-radius: 6px; }
QCheckBox::indicator:checked { image: url(theme:check.svg); background: #f8efb5; border-color: %(FIELD)s; }
QRadioButton::indicator:checked { image: url(theme:dot.svg); background: #f8efb5; border-color: %(FIELD)s; }
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled { background: #e9eff4; }

QStatusBar { background: %(STATUS)s; border-top: 1px solid %(LINE)s; }
QStatusBar::item { border: 0; }
QToolTip { background: #ffffe1; color: %(TEXT)s; border: 1px solid #767676; padding: 1px 2px; }
QProgressBar { background: #ffffff; border: 1px solid %(LINE)s; text-align: center; }
QProgressBar::chunk { background: #7fb4d8; }
QDockWidget { titlebar-close-icon: url(theme:close.svg); titlebar-normal-icon: url(theme:float.svg); }
QDockWidget::title { padding: 2px 6px; }
QDockWidget::close-button, QDockWidget::float-button { background: transparent; border: 0; padding: 0; }
QMainWindow::separator { background: %(FACE)s; width: 4px; height: 4px; }
QSplitter::handle { background: %(FACE)s; }
"""


def apply(app: QApplication) -> None:
    """Give the whole program its look (once, before the first window)."""
    if app.property("dssdraw-theme"):
        return
    app.setProperty("dssdraw-theme", True)
    QDir.addSearchPath("theme", str(Path(__file__).parent / "images"))
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)            # also when Windows is dark
    app.setStyle("Fusion")
    app.setPalette(_palette())
    font = QFont(FONT)
    font.setPixelSize(FONT_PX)
    font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    app.setFont(font)
    app.setStyleSheet(_SHEET % {k: v for k, v in globals().items() if k.isupper()})
    app.setWindowIcon(icons.program())
    app.focusWindowChanged.connect(_on_window)


def brush(color: str) -> QBrush:
    return QBrush(QColor(color))


def _palette() -> QPalette:
    p, r, g = QPalette(), QPalette.ColorRole, QPalette.ColorGroup
    for role, color in ((r.Window, FACE), (r.WindowText, TEXT), (r.Base, "#ffffff"), (r.AlternateBase, POPUP), (r.Text, TEXT),
                        (r.Button, BUTTON), (r.ButtonText, TEXT), (r.BrightText, "#ffffff"), (r.Highlight, HOT),
                        (r.HighlightedText, TEXT), (r.ToolTipBase, "#ffffe1"), (r.ToolTipText, TEXT), (r.Link, "#0033cc"),
                        (r.PlaceholderText, "#6d7f8d"), (r.Light, "#f6f9fb"), (r.Midlight, BUTTON), (r.Mid, LINE),
                        (r.Dark, FIELD), (r.Shadow, "#44617f"), (r.Accent, FIELD)):
        p.setColor(role, QColor(color))
    for role in (r.WindowText, r.Text, r.ButtonText, r.HighlightedText):
        p.setColor(g.Disabled, role, QColor(DISABLED))
    p.setColor(g.Disabled, r.Base, QColor("#e9eff4"))
    return p


# ------------------------------------------------------------ title bars (Windows 11)
_CORNERS, _BORDER, _CAPTION, _CAPTION_TEXT = 33, 34, 35, 36           # DwmSetWindowAttribute
_DONT_ROUND = 1
_SET_ICON = 0x80                                                      # a message of Windows


def frame(window: QWidget | QWindow) -> None:
    """Title bar and corners of a window.  An older Windows ignores what it does not know."""
    if sys.platform != "win32" or QApplication.platformName() != "windows":
        return
    import ctypes
    from ctypes import wintypes

    def bgr(color: str) -> int:
        c = QColor(color)
        return c.red() | c.green() << 8 | c.blue() << 16

    hwnd = wintypes.HWND(int(window.winId()))
    for what, value in ((_CORNERS, _DONT_ROUND), (_BORDER, bgr("#6f97b3")), (_CAPTION, bgr(TITLE)),
                        (_CAPTION_TEXT, bgr("#ffffff"))):
        v = ctypes.c_uint(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, what, ctypes.byref(v), ctypes.sizeof(v))
    flags = window.flags() if isinstance(window, QWindow) else window.windowFlags()
    if not flags & Qt.WindowType.WindowSystemMenuHint:                # see plain: Qt gives it the one of the program
        for size in (0, 1):
            ctypes.windll.user32.SendMessageW(hwnd, _SET_ICON, wintypes.WPARAM(size), wintypes.LPARAM(0))


def plain(window: QWidget) -> None:
    """The title bar of the dialogs of ATPDraw: no icon, and only the X.  The window is hidden after it."""
    t = Qt.WindowType
    window.setWindowFlags(t.Dialog | t.CustomizeWindowHint | t.WindowTitleHint | t.WindowCloseButtonHint)


def _on_window(w: QWindow | None) -> None:
    """The dialogs, message boxes included, get theirs as they come to the front."""
    t = Qt.WindowType
    if w is not None and w.type() in (t.Window, t.Dialog, t.Tool) and not w.property("dssdraw-frame"):
        w.setProperty("dssdraw-frame", True)
        frame(w)
