"""The icons of the program: 16 px, thin strokes, drawn for it.

Each one is a few SVG elements on a 16 x 16 square.  The icons of the classes are the same
symbols the diagram uses (:mod:`dssdraw.viz.symbols`).
"""

from __future__ import annotations

import math
from functools import lru_cache

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtSvg import QSvgRenderer

from ..model.circuit import SERIES, SHUNT
from ..viz import symbols

SIZE = 16
INK, GREEN, BLUE, RED, GOLD = "#3c557c", "#1c7a3c", "#0033cc", "#a32020", "#a87b12"
_BLACK = QColor("#1a1a1a")
_TONE, _PAPER = "#c9d8e8", "#ffffff"
_PAGE = f'<path d="M3.5 1.5h6l3 3v10h-9z" fill="{_PAPER}"/><path d="M9.5 1.5v3h3"/>'
_WINDOW = f'<path d="M1.5 2.5h13v11h-13z" fill="{_PAPER}"/><path d="M1.5 2.5h13v3h-13z" fill="{_TONE}"/>'
_GLASS = (f'<circle cx="6.5" cy="6.5" r="4.6" fill="#e4f0f8"/>'
          f'<path d="M10 10l4.2 4.2" stroke="{GOLD}" stroke-width="2.2"/>')
_LOCK = '<path d="M3.5 7.5h9v7h-9z" fill="#f2da74"/><path d="M8 10v2"/>'

_SHAPES = {
    "new": _PAGE,
    "open": f'<g stroke="{GOLD}"><path d="M1.5 13.5v-10h4l1.5 2h5.5v2" fill="#f7e3a1"/>'
            '<path d="M1.5 13.5l2.5-6h11l-2.5 6z" fill="#fdf3cf"/></g>',
    "save": f'<path d="M1.5 1.5h11l2 2v11h-13z" fill="{_TONE}"/><path d="M4.5 1.5h6v4h-6z" fill="{_PAPER}"/>'
            f'<path d="M4.5 9.5h7v5h-7z" fill="{_PAPER}"/>',
    "export": f'<path d="M8.5 14.5h-6v-13h6l3 3v3" fill="{_PAPER}"/><path d="M8.5 1.5v3h3"/>'
              f'<path d="M6 11h8M11.5 8.5L14 11l-2.5 2.5" stroke="{GREEN}" stroke-width="1.4"/>',
    "import": f'<path d="M7.5 14.5h6v-10l-3-3h-6v3" fill="{_PAPER}"/><path d="M10.5 1.5v3h3"/>'
              f'<path d="M1.5 9.5h8M7 7l2.5 2.5L7 12" stroke="{GREEN}" stroke-width="1.4"/>',
    "undo": '<path d="M2.5 6h7a3.5 3.5 0 0 1 0 7h-3.5M5.5 2.8L2.3 6l3.2 3.2" stroke-width="1.4"/>',
    "redo": '<path d="M13.5 6h-7a3.5 3.5 0 0 0 0 7h3.5M10.5 2.8L13.7 6l-3.2 3.2" stroke-width="1.4"/>',
    "cut": '<path d="M5.2 10.4L11 1.5M10.8 10.4L5 1.5" stroke-width="1.2"/><circle cx="4" cy="12.2" r="2.1"/>'
           '<circle cx="12" cy="12.2" r="2.1"/>',
    "copy": f'<path d="M1.5 1.5h7v9h-7z" fill="{_PAPER}"/><path d="M6.5 5.5h5l3 3v6h-8z" fill="{_PAPER}"/>'
            '<path d="M8.5 10.5h4M8.5 12.5h4"/>',
    "paste": f'<path d="M1.5 2.5h9v11h-9z" fill="#ecd9a6"/><path d="M4 1.5h4v2h-4z" fill="{_PAPER}"/>'
             f'<path d="M6.5 6.5h5l3 3v5h-8z" fill="{_PAPER}"/><path d="M8.5 11.5h4"/>',
    "duplicate": f'<path d="M5.5 1.5h9v9h-9z" fill="{_PAPER}"/><path d="M1.5 5.5h9v9h-9z" fill="{_PAPER}"/>'
                 f'<path d="M6 7.5v5M3.5 10h5" stroke="{GREEN}" stroke-width="1.4"/>',
    "delete": '<path d="M3 3l10 10M13 3L3 13" stroke="#c03030" stroke-width="1.8"/>',
    "select_all": f'<path d="M1.5 1.5h13v13h-13z" stroke-dasharray="2 1.7"/><path d="M4.5 4.5h7v7h-7z" fill="{_TONE}"/>',
    "polygon": '<path d="M2 6.5L7.5 1.5l6.5 4-2 8.5-7.5-1.5z" stroke-dasharray="2 1.7"/>',
    "rotate_r": f'<g stroke="{GREEN}" stroke-width="1.4"><path d="M13 9a5 5 0 1 1-1.5-3.6"/><path d="M12.4 1.6v4h-4"/></g>',
    "rotate_l": f'<g stroke="{GREEN}" stroke-width="1.4"><path d="M3 9a5 5 0 1 0 1.5-3.6"/><path d="M3.6 1.6v4h4"/></g>',
    "flip": f'<g stroke="{GREEN}"><path d="M5.5 3.5v9H.8z" fill="#cfe6d5"/><path d="M9.5 3.5v9h4.7z" fill="{_PAPER}"/>'
            '<path d="M7.5 1v14" stroke-dasharray="2 1.5" stroke-linecap="butt"/></g>',
    "fit": f'<path d="M1.5 5V1.5H5M11 1.5h3.5V5M14.5 11v3.5H11M5 14.5H1.5V11"/><path d="M5.5 5.5h5v5h-5z" fill="{_TONE}"/>',
    "lock": f'<path d="M5.5 7.5V4.6a2.5 2.5 0 0 1 5 0v2.9" stroke-width="1.3"/>{_LOCK}',
    "unlock": f'<path d="M10.5 7.5V4.1a2.4 2.4 0 0 1 4.6-1" stroke-width="1.3" transform="translate(-1 0)"/>{_LOCK}',
    "line": f'<path d="M1.8 4.7l9.5 9.5M3.3 3.2l9.5 9.5M4.8 1.7l9.5 9.5" stroke="{BLUE}"/>',
    "solve": f'<path d="M4.5 2.2v11.6L13 8z" fill="#cfe6d5" stroke="{GREEN}" stroke-width="1.3"/>',
    "stop": f'<path d="M3.5 3.5h9v9h-9z" fill="#f0c9c9" stroke="{RED}" stroke-width="1.3"/>',
    "plot": f'<path d="M2.5 1.5v12h12"/><path d="M4.5 10.5l3-4 2.5 2.5L14 3" stroke="{RED}" stroke-width="1.4"/>',
    "results": f'<path d="M1.5 2.5h13v11h-13z" fill="{_PAPER}"/><path d="M1.5 2.5h13v3h-13z" fill="{_TONE}"/>'
               '<path d="M1.5 9.5h13M6.5 2.5v11M10.5 5.5v8"/>',
    "script": f'{_PAGE}<path d="M5.5 7.5h5M5.5 9.5h5M5.5 11.5h3"/>',
    "settings": f'<path d="M2.5 2.5h11v12h-11z" fill="{_PAPER}"/><path d="M5.5 1.5h5v2h-5z" fill="#f2da74"/>'
                f'<path d="M8 6.5h3.5M8 9h3.5M8 11.5h3.5"/><path d="M4.2 6.4l1 1 1.5-1.8M4.2 11.4l1 1 1.5-1.8" stroke="{RED}"/>',
    "bases": f'<path d="M8 2.5v11"/><g stroke-width="2.4"><path d="M1.5 2.7h13" stroke="{RED}"/>'
             f'<path d="M1.5 8h13" stroke="{BLUE}"/><path d="M1.5 13.3h13" stroke="{GREEN}"/></g>',
    "zoom_in": f'{_GLASS}<path d="M4.2 6.5h4.6M6.5 4.2v4.6" stroke="{BLUE}" stroke-width="1.3"/>',
    "zoom_out": f'{_GLASS}<path d="M4.2 6.5h4.6" stroke="{BLUE}" stroke-width="1.3"/>',
    "connection": f'<path d="M4 7.3l7.5-4M4 8h7.5M4 8.7l7.5 4"/><circle cx="3" cy="8" r="1.7" fill="{INK}"/>'
                  f'<path d="M11.5 1.8h3v3h-3zM11.5 6.5h3v3h-3zM11.5 11.2h3v3h-3z" fill="{_PAPER}"/>',
    "split": f'<path d="M1 7.5h13M7.5 2v3M7.5 10v3"/><circle cx="7.5" cy="7.5" r="2" fill="{RED}" stroke="{RED}"/>',
    "align_h": f'<path d="M.5 7.5h15" stroke="{RED}"/><path d="M2.5 3.5h4v8h-4zM9.5 4.5h4v6h-4z" fill="{_TONE}"/>',
    "align_v": f'<path d="M7.5 .5v15" stroke="{RED}"/><path d="M3.5 2.5h8v4h-8zM4.5 9.5h6v4h-6z" fill="{_TONE}"/>',
    "grid": '<path d="M2.5 2v1M2.5 7.5v1M2.5 13v1M8 2v1M8 7.5v1M8 13v1M13.5 2v1M13.5 7.5v1M13.5 13v1" stroke-width="1.6"/>',
    "node": '<circle cx="8" cy="8" r="6.5" fill="#000000" stroke="none"/>',
    "map": f'<path d="M1.5 2.5h13v11h-13z" fill="{_PAPER}"/><path d="M3.5 5.5h1M5.5 10.5h1M10.5 4.5h1M12 11h1" stroke-width="1.6"/>'
           f'<path d="M6.5 5.5h5v4h-5z" stroke="{RED}"/>',
    "select": f'<path d="M4.5 1.8v11l2.8-2.6 1.9 4 1.7-.8-1.9-3.9h3.8z" fill="{_PAPER}"/>',
    "pan": '<path d="M7.5 1v13M1 7.5h13M5.5 3l2-2 2 2M5.5 12l2 2 2-2M3 5.5l-2 2 2 2M12 5.5l2 2-2 2"/>',
    "component": f'{_WINDOW}<path d="M7.5 5.5v8M1.5 9.5h13"/>',
    "warning": f'<path d="M8 1.8L14.8 14H1.2z" fill="#f6d55c" stroke="{GOLD}"/><path d="M8 6v4M8 12v.2" stroke-width="1.4"/>',
    "messages": f'{_WINDOW}<path d="M4 8h8M4 10.5h6"/>',
    "console": f'<path d="M1.5 2.5h13v11h-13z" fill="{_PAPER}"/><path d="M4 5.5L6.8 8 4 10.5M8 10.5h4" stroke-width="1.3"/>',
    "wires": f'<path d="M8 6.5v8M2 6.5h12" stroke-width="1.4"/><g stroke="none"><circle cx="2.9" cy="3.8" r="1.9" fill="{RED}"/>'
             f'<circle cx="8" cy="3.8" r="1.9" fill="{GREEN}"/><circle cx="13.1" cy="3.8" r="1.9" fill="{BLUE}"/></g>',
    "places": f'<path d="M8 8.5v6.5M2 8.5h12" stroke-width="1.4"/><path d="M2.9 1.6h10.2M2.9.4v2.4M13.1.4v2.4" stroke="{RED}"/>'
              f'<g fill="{_PAPER}"><circle cx="2.9" cy="6.2" r="1.7"/><circle cx="8" cy="6.2" r="1.7"/><circle cx="13.1" cy="6.2" r="1.7"/></g>',
    "values": f'<path d="M1.5 2.5h11v11h-11z" fill="{_PAPER}"/><path d="M1.5 6h11M1.5 9.5h11M7 2.5v11"/>'
              f'<path d="M9 11.5l5-5.5 1.3 1.2-5 5.4-1.8.6z" fill="#f2da74" stroke="{GOLD}"/>',
    "dock": f'{_WINDOW}<path d="M9.5 5.5h5v8h-5z" fill="{_TONE}"/>',
    "list": f'<path d="M1.5 1.5h13v13h-13z" fill="{_PAPER}"/><path d="M3.5 4.5h1M3.5 8h1M3.5 11.5h1" stroke-width="1.6"/>'
            '<path d="M6.5 4.5h6M6.5 8h6M6.5 11.5h6"/>',
    "curve": f'<path d="M2.5 1.5v12h12"/><path d="M3 12c3 0 3-8.5 6-8.5S12 9 14 9" stroke="{RED}" stroke-width="1.3"/>',
    "help": f'<circle cx="8" cy="8" r="6.5" fill="{_PAPER}"/><path d="M6 6.2a2 2 0 1 1 2.9 1.9c-.7.4-.9.8-.9 1.6" stroke-width="1.4"/>'
            '<path d="M8 11.2v1.2" stroke-width="1.5"/>',
    "about": f'<circle cx="8" cy="8" r="6.5" fill="{_PAPER}"/><path d="M8 7v5" stroke-width="1.6"/><path d="M8 4v1.4" stroke-width="1.6"/>',
    # the program: a transformer between two buses
    "dssdraw": '<path d="M.5.5h15v15H.5z" fill="#ffffff" stroke="#3c557c"/><g stroke="#0a2a5e" stroke-width="1.2">'
               '<path d="M8 1.5v2M8 12.5v2"/><circle cx="8" cy="6.3" r="2.8"/><circle cx="8" cy="9.7" r="2.8"/></g>'
               '<path d="M3.5 1.8h9M3.5 14.2h9" stroke="#a32020" stroke-width="1.6"/>',
}


def _svg(name: str) -> QSvgRenderer:
    return QSvgRenderer(QByteArray((
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="none" stroke-linejoin="round" '
        f'stroke-linecap="round" stroke="{INK}" stroke-width="1">{_SHAPES[name]}</svg>').encode()))


def _pixmap(draw, size: int, ratio: int) -> QPixmap:
    pm = QPixmap(size * ratio, size * ratio)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(ratio, ratio)
    draw(p)
    p.end()
    pm.setDevicePixelRatio(ratio)
    return pm


@lru_cache(maxsize=None)
def icon(name: str, size: int = SIZE) -> QIcon:
    svg, out = _svg(name), QIcon()
    for ratio in (1, 2, 3):
        out.addPixmap(_pixmap(lambda p: svg.render(p, QRectF(0, 0, size, size)), size, ratio))
    return out


@lru_cache(maxsize=None)
def two_state(off: str, on: str) -> QIcon:
    """The icon of a button that stays down: ``on`` while it is."""
    out = QIcon()
    for name, state in ((off, QIcon.State.Off), (on, QIcon.State.On)):
        svg = _svg(name)
        for ratio in (1, 2, 3):
            out.addPixmap(_pixmap(lambda p: svg.render(p, QRectF(0, 0, SIZE, SIZE)), SIZE, ratio), QIcon.Mode.Normal, state)
    return out


@lru_cache(maxsize=None)
def program() -> QIcon:
    svg, out = _svg("dssdraw"), QIcon()
    for size in (16, 24, 32, 48, 256):
        out.addPixmap(_pixmap(lambda p, s=size: svg.render(p, QRectF(0, 0, s, s)), size, 1))
    return out


@lru_cache(maxsize=None)
def of_class(cls: str, terminals: int = 1) -> QIcon:
    """The symbol of a class; the definitions have none, so they get a sheet of data."""
    low = cls.lower()
    if low == "line":
        return icon("line")
    if low in _DATA:
        return icon(_DATA[low])
    kind = symbols.INDEX["switch_open"] if low == "switch" else symbols.kind_for_class(cls, SERIES if terminals > 1 else SHUNT)
    box = symbols.SYMBOLS[kind].name.partition(":")[0] in ("ctl", "box")
    out = QIcon()
    for ratio in (1, 2, 3):
        out.addPixmap(_pixmap(lambda p: _box(p, cls[:1].upper()) if box else _symbol(p, kind, terminals < 2), SIZE, ratio))
    return out


def _box(p: QPainter, letter: str) -> None:
    """A class whose symbol is a box with its name: the first letter is all that can be read here."""
    p.setPen(QPen(_BLACK, 1.0))
    p.drawRect(QRectF(1.5, 2.5, 13, 11))
    font = QFont("Tahoma")
    font.setPixelSize(10)
    font.setBold(True)
    p.setFont(font)
    p.drawText(QRectF(1.5, 2, 13, 12), Qt.AlignmentFlag.AlignCenter, letter)


def _symbol(p: QPainter, kind: int, hangs: bool) -> None:
    """The symbol of the diagram as large as it fits, hanging from its bus if it has only one."""
    s, angle = symbols.SYMBOLS[kind], math.pi / 2 if hangs else 0.0
    points = [(x, y) for a in (s.segs, s.upright) for x1, y1, x2, y2, _s in a for x, y in ((x1, y1), (x2, y2))]
    points += [(x + d * r, y + e * r) for x, y, r, _s in s.circles for d, e in ((1, 0), (-1, 0), (0, 1), (0, -1))]
    points += [q for poly in s.fills for q in poly]
    if hangs and not s.upright and not s.texts:
        points = [(-y, x) for x, y in points]
    x0, x1 = min(x for x, _ in points), max(x for x, _ in points)
    y0, y1 = min(y for _, y in points), max(y for _, y in points)
    k = min((SIZE - 1.6) / max(x1 - x0, y1 - y0), 0.55)
    symbols.draw(p, kind, SIZE / 2 - k * (x0 + x1) / 2, SIZE / 2 - k * (y0 + y1) / 2, k * symbols.R, angle, _BLACK, 1.1)


_DATA = {**dict.fromkeys(("loadshape", "growthshape", "priceshape", "tshape", "tcc_curve", "xycurve", "spectrum"), "curve"),
         **dict.fromkeys(("linecode", "linegeometry", "linespacing", "wiredata", "cndata", "tsdata", "xfmrcode",
                          "dynamicexp"), "script")}
