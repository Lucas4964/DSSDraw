"""Element symbols (IEC 60617 style), as plain geometry.

Every symbol is drawn on a grid where its radius is 16 and the scene's y grows
downwards.  Its axis is x: terminal 1 enters at the left, further terminals at
the right, so a symbol is turned to face its buses.  ``upright`` parts (letters,
sine waves) keep their orientation, and so do the ``signs`` (wye, delta), whose
place turns with the symbol.  Each part belongs to a side (terminal), which gives
it the colour of that side's voltage level.

The set covers the common classes; any other class gets a box with its name, so
that no class of the engine is missing from the diagram.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF

from ..model.circuit import ATTACHED, LINE, NO_ROLE, SHUNT, CircuitModel, nodes_of

R = 16.0


def circle_points(n: int) -> np.ndarray:
    """Unit polygon with ``n`` sides as segments (n, 4)."""
    a = np.arange(n + 1) * (2 * np.pi / n)
    x, y = np.cos(a), np.sin(a)
    return np.stack([x[:-1], y[:-1], x[1:], y[1:]], axis=1)


@dataclass
class Symbol:
    name: str
    segs: list = field(default_factory=list)          # (x1, y1, x2, y2, side)
    circles: list = field(default_factory=list)       # (x, y, r, side)
    upright: list = field(default_factory=list)       # like segs, not turned
    fills: list = field(default_factory=list)         # [(x, y), ...] filled polygons, side 0
    texts: list = field(default_factory=list)         # (text, x, y, height), upright
    signs: list = field(default_factory=list)         # (u, v, x1, y1, x2, y2, side): upright, at the point (u, v)
    ports: tuple = ((-R, 0.0), (R, 0.0))              # where the wires of the terminals end
    reach: float = 1.0                                # half length along the axis, in radii
    free: bool = False                                # turns to any angle beside a bus (else by quarters)
    bold: bool = True                                 # its texts
    gap: tuple = (0.0, 0.0)                           # on a line: the part of the axis it takes from it
    paper: np.ndarray | None = None                   # upright polygon that hides what is behind it

    def __post_init__(self):
        self.seg_array = np.array(self.segs, float).reshape(-1, 5)
        self.up_array = np.array([(0, 0, *s) for s in self.upright], float).reshape(-1, 7)
        self.sign_array = np.array(self.signs, float).reshape(-1, 7)
        self.circle_array = np.array(self.circles, float).reshape(-1, 4)
        self.port_array = np.array([*self.ports, self.ports[-1]][:3], float)
        # points around it: of what turns with the symbol, and of what stays upright
        ring = circle_points(16)[:, :2]
        self.outline = np.concatenate([self.seg_array[:, :4].reshape(-1, 2), *(ring * r + (x, y) for x, y, r, _s in self.circles),
                                       *(np.array(p, float) for p in self.fills), np.zeros((1, 2))])
        self.upright_outline = np.concatenate([self.up_array[:, 2:6].reshape(-1, 2), np.zeros((1, 2))])
        self.round = self.free or len(self.circles) > 0 and self.circles[0][:3] == (0, 0, 16)
        self.boxed = len(self.upright) > 0 and not self.circles

    def angle(self, angle: float, hangs: bool) -> float:
        """The angle it is drawn at, for the direction of its axis: along or across the page, except what
        looks well at any (``hangs``: beside a bus)."""
        by_quarters = self.boxed or hangs and not self.round
        return round(angle / (math.pi / 2)) * (math.pi / 2) if by_quarters else angle


def _path(pts, side=0):
    return [(*a, *b, side) for a, b in zip(pts, pts[1:])]


def _rect(x, y, w, h, side=0):
    return _path([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], side)


def _wave(x, y, w, h, side=0, n=10):
    """One period of a sine, centred at (x, y)."""
    return _path([(x - w / 2 + w * k / n, y - h * math.sin(2 * math.pi * k / n)) for k in range(n + 1)], side)


def _arc(x, y, r, a0, a1, side=0, n=6):
    return _path([(x + r * math.cos(a0 + (a1 - a0) * k / n), y + r * math.sin(a0 + (a1 - a0) * k / n))
                  for k in range(n + 1)], side)


def _hang(segs, shift=0.0):
    """A part drawn hanging from its bus (y down, away from the bus) -> axis x."""
    return [(y1 - shift, -x1, y2 - shift, -x2, s) for x1, y1, x2, y2, s in segs]


def _corners(w, h):
    return np.array([(-w, -h), (w, -h), (w, h), (-w, h)], float)


def _box(name, label, w=18.5, h=10.0, size=13.5):
    return Symbol(name, upright=_rect(-w, -h, 2 * w, 2 * h), texts=[(label, 0, 0, size)],
                  ports=((-w, 0), (w, 0)), reach=w / R, bold=False, paper=_corners(w, h))


def _wye(u, v, side=0):
    return [(u, v, 0, 0, x, y, side) for x, y in ((-4.8, -4), (4.8, -4), (0, 6))]


def _wye_ground(u, v, side=0):
    return _wye(u, v - 3, side) + [(u, v - 3, -w, y, w, y, side) for w, y in ((5, 6), (3, 8.5), (1, 11))]


def _delta(u, v, side=0):
    return [(u, v, *a, *b, side) for a, b in (((0, -6), (5.5, 3.5)), ((5.5, 3.5), (-5.5, 3.5)), ((-5.5, 3.5), (0, -6)))]


_SIGNS = {"y": _wye, "g": _wye_ground, "d": _delta}
_GROUND = [(-12, 14, 12, 14, 0), (-8, 19, 8, 19, 0), (-4, 24, 4, 24, 0)]
_VARY = [(-20, 24, 20, -24, 0), (12, -21, 20, -24, 0), (19, -15, 20, -24, 0)]     # adjustable: arrow across
_BEZIER = [(28, 0), (27, -9), (23, -17), (16, -22), (8, -21), (0, -15)]
_PLATES = [(-17, -4, 17, -4, 0), (-17, 4, 17, 4, 0), (0, 4, 0, 14, 0)]
_COIL_HANG = [s for k in range(3) for s in _arc(0, -18 + 6 + 12 * k, 6, -math.pi / 2, math.pi / 2)]
_COIL_AXIS = [s for k in range(3) for s in _arc(-12 + 12 * k, 0, 6, math.pi, 2 * math.pi)]

_ALL = [
    Symbol("xfmr2", circles=[(-10, 0, 16, 0), (10, 0, 16, 1)], ports=((-26, 0), (26, 0)), reach=1.65),
    Symbol("xfmr3", circles=[(-11, 0, 14, 0), (8, -11, 14, 1), (8, 11, 14, 2)],
           ports=((-25, 0), (22, -11), (22, 11)), reach=1.6),
    Symbol("xfmr3j", circles=[(-11, 0, 14, 0), (8, -11, 14, 1), (8, 11, 14, 1)],     # both secondaries on one bus
           segs=[(22, -11, 29, 0, 1), (22, 11, 29, 0, 1)], ports=((-25, 0), (29, 0)), reach=1.8),
    Symbol("auto", circles=[(0, 0, 15, 0)], segs=_path(_BEZIER, 1), ports=((-15, 0), (28, 0)), reach=1.6),
    # a switch in its actual state: closed (the line itself is the blade), or blade lifted
    Symbol("switch", circles=[(-16, 0, 3, 0)], segs=[(16, -9, 16, 9, 0)],
           ports=((-13, 0), (16, 0)), gap=(-19, -13)),
    Symbol("switch_open", circles=[(-16, 0, 3, 0)], segs=[(-14, -2, 13, -18, 0), (16, -9, 16, 9, 0)],
           ports=((-19, 0), (16, 0)), gap=(-19, 16)),
    Symbol("fuse", segs=_rect(-18, -8, 36, 16), ports=((-18, 0), (18, 0)), reach=1.1),
    Symbol("breaker", segs=[(-6, -6, 6, 6, 0), (-6, 6, 6, -6, 0)], ports=((0, 0), (0, 0)), reach=0.7),
    Symbol("vsource", circles=[(0, 0, 16, 0)], upright=_wave(0, 0, 20, 7)),
    Symbol("isource", circles=[(0, 0, 16, 0)], segs=[(0, -16, 0, 16, 0)]),
    Symbol("generator", circles=[(0, 0, 16, 0)], texts=[("G", 0, -3, 16)], upright=_wave(0, 9, 12, 2.5)),
    Symbol("motor", circles=[(0, 0, 16, 0)], texts=[("M", 0, -3, 15)], upright=_wave(0, 9, 12, 2.5)),
    Symbol("pv", segs=_hang(_rect(-19, -16, 38, 32) + _path([(-19, -16), (0, 2), (19, -16)])
                            + [(-42, -20, -27, -8, 0), (-34, -8, -27, -8, 0), (-29, -15, -27, -8, 0),
                               (-42, -6, -27, 6, 0), (-34, 6, -27, 6, 0), (-29, -1, -27, 6, 0)])),
    Symbol("storage", segs=_hang([(-17, -12, 17, -12, 0), (-8, -4, 8, -4, 0), (-17, 4, 17, 4, 0), (-8, 12, 8, 12, 0)]),
           ports=((-12, 0), (12, 0))),
    Symbol("wind", circles=[(0, 0, 16, 0), (0, 0, 2, 0)],
           upright=[(0, -2, 0, -13, 0), (1.7, 1, 11.3, 6.5, 0), (-1.7, 1, -11.3, 6.5, 0)]),
    Symbol("converter", upright=_rect(-17, -17, 34, 34) + [(-17, 17, 17, -17, 0), (-13, -10, -4, -10, 0),
                                                         (-13, -6, -4, -6, 0)] + _wave(8, 9, 12, 3),
           ports=((-17, 0), (17, 0))),
    Symbol("load", fills=[[(-2, 8.5), (-2, -8.5), (16, 0)]], ports=((-2, 0), (16, 0)), free=True),
    Symbol("cap_shunt", segs=_hang(_PLATES + _GROUND, 10), ports=((-14, 0), (14, 0))),
    Symbol("cap_open", segs=_hang(_PLATES, 10), ports=((-14, 0), (14, 0))),            # not to the ground
    Symbol("cap_series", segs=[(-4, -16, -4, 16, 0), (4, -16, 4, 16, 1)], ports=((-4, 0), (4, 0))),
    Symbol("reactor_shunt", segs=_hang(_COIL_HANG + [(0, 18, 0, 22, 0)]
                                       + [(a, b + 8, c, d + 8, s) for a, b, c, d, s in _GROUND], 4),
           ports=((-22, 0), (28, 0)), reach=1.7),
    Symbol("reactor_open", segs=_hang(_COIL_HANG + [(0, 18, 0, 22, 0)], 4), ports=((-22, 0), (28, 0)), reach=1.7),
    Symbol("reactor_series", segs=_COIL_AXIS, ports=((-18, 0), (18, 0)), reach=1.15),
    Symbol("fault", segs=_hang(_path([(0, -16), (-9, 3), (7, -1), (-3, 18)]) + [(-8, 11, -3, 18, 0), (4, 14, -3, 18, 0)]),
           ports=((-16, 0), (18, 0)), free=True),
    Symbol("energymeter", upright=_rect(-17, -17, 34, 34) + [(-17, -8, 17, -8, 0)], texts=[("Wh", 0, 5, 14)],
           ports=((-17, 0), (17, 0)), paper=_corners(17, 17)),
    Symbol("monitor", upright=_rect(-17, -17, 34, 34) + _path([(-12, 7), (-6, -7), (0, 7), (6, -7), (12, 7)]),
           ports=((-17, 0), (17, 0)), paper=_corners(17, 17)),
    Symbol("sensor", circles=[(0, 0, 16, 0)], texts=[("V,A", 0, 0, 12)]),
]
SYMBOLS: list[Symbol] = list(_ALL)
INDEX: dict[str, int] = {s.name: i for i, s in enumerate(SYMBOLS)}

_BY_CLASS = {
    "vsource": "vsource", "gicsource": "vsource", "isource": "isource", "generator": "generator",
    "indmach012": "motor", "pvsystem": "pv", "storage": "storage", "windgen": "wind", "vsconverter": "converter",
    "load": "load", "fault": "fault", "fuse": "fuse", "relay": "breaker", "recloser": "breaker",
    "energymeter": "energymeter", "monitor": "monitor", "sensor": "sensor",
}


def _named(name: str, make) -> int:
    if name not in INDEX:
        INDEX[name] = len(SYMBOLS)
        SYMBOLS.append(make())
    return INDEX[name]


# Where each symbol shows the connection of its terminals
_SIGN_AT = {"xfmr2": ((-15, 0), (15, 0)), "xfmr3": ((-15, 0), (12, -13), (12, 12)),
            "xfmr3j": ((-15, 0), (12, -13), (12, 12)), "cap_open": ((10, 0),), "reactor_open": ((25, 0),)}


def _signed(base: str, signs: str) -> int:
    """The symbol with the connection of each terminal: "d" delta, "y" wye, "g" wye with the
    neutral to the ground, " " nothing to show."""
    b = SYMBOLS[INDEX[base]]
    if not signs.strip() or base not in _SIGN_AT:
        return INDEX[base]
    name = f"{base}:{signs.replace(' ', '-')}"
    return _named(name, lambda: Symbol(
        name, b.segs, b.circles, b.upright, b.fills, b.texts,
        [s for (u, v), k, side in zip(_SIGN_AT[base], signs, range(3)) if k in _SIGNS
         for s in _SIGNS[k](u, v, min(side, len(b.ports) - 1))], b.ports, b.reach))


def _connection(m: CircuitModel, i: int) -> str:
    """The signs of an element for :func:`_signed`."""
    phases, specs, conns = int(m.elem_phases[i]), m.elem_specs[i], m.elem_conns.get(i, ())
    out = ""
    for k, conn in enumerate(conns):
        if phases < 2 or k >= len(specs):
            out += " "                                     # the letters of its phases say it all
        elif conn[:1].lower() == "d" or conn.lower() == "ll":
            out += "d"
        else:
            neutral = nodes_of(specs[k], phases)[phases:phases + 1]
            out += "g" if neutral in ([], ["0"]) else "y"
    return out


def _shunt_kind(m: CircuitModel, i: int, base: str) -> int:
    """A capacitor or a reactor on one bus: to the ground, in delta or with its own neutral."""
    conn, specs = m.elem_conns.get(i, ("",))[0], m.elem_specs[i]
    delta = len(specs) < 2 or conn[:1].lower() == "d"
    if not delta and set(nodes_of(specs[1], int(m.elem_phases[i]))) == {"0"}:
        return INDEX[base + "_shunt"]
    return _signed(base + "_open", " " if m.elem_phases[i] < 2 else "d" if delta else "y")


def _varying(base: str) -> int:
    """The symbol with an arrow across it: a transformer whose tap a RegControl moves."""
    b = SYMBOLS[INDEX[base]]
    return _named(base + "+reg", lambda: Symbol(base + "+reg", b.segs + _VARY, b.circles, b.upright, b.fills, b.texts,
                                                b.signs, b.ports, b.reach))


def kind_for_class(cls: str, role: int, terminals: int = 2, buses: int = 1) -> int:
    """Symbol of an element of class ``cls`` (used for the toolbar icons too)."""
    c = cls.lower()
    if c in ("transformer", "autotrans", "gictransformer"):
        if c == "autotrans":
            return INDEX["auto"]
        return INDEX["xfmr2" if terminals < 3 else "xfmr3" if buses > 2 else "xfmr3j"]
    if c in ("capacitor", "reactor"):
        return INDEX[("cap" if c == "capacitor" else "reactor") + ("_shunt" if role == SHUNT else "_series")]
    if c in _BY_CLASS:
        return INDEX[_BY_CLASS[c]]
    if c.endswith("control") or c.endswith("controller") or role == ATTACHED:
        label = cls
        for tail in ("Controller", "Control"):
            label = label.removesuffix(tail)
        return _named("ctl:" + c, lambda: _box("ctl:" + c, label[:4]))
    return _named("box:" + c, lambda: _box("box:" + c, cls[:9], 26, 13, min(13, 78 / max(len(cls[:9]), 6))))


def kind_for_new(cls: str, role: int, phases: int) -> int:
    """Symbol of an element that is being placed, with the connections it has by default."""
    if cls.lower() == "switch":
        return INDEX["switch"]
    if cls.lower() == "transformer" and phases > 1:
        return _signed("xfmr2", "gg")
    return kind_for_class(cls, role)


def symbol_kinds(m: CircuitModel) -> np.ndarray:
    """Symbol index of every element (-1: drawn without a symbol)."""
    out = np.full(len(m.elem_names), -1, np.int32)
    cache: dict[tuple, int] = {}
    for i, (cls, role, specs, nbus) in enumerate(zip(m.elem_class, m.elem_role.tolist(), m.elem_specs,
                                                     m.elem_nbus.tolist())):
        if role in (NO_ROLE, LINE):
            continue
        low = cls.lower()
        if role == SHUNT and low in ("capacitor", "reactor"):
            out[i] = _shunt_kind(m, i, "cap" if low == "capacitor" else low)
            continue
        signs = _connection(m, i) if i in m.elem_conns else ""
        key = (cls, role, len(specs), nbus, signs)
        if key not in cache:
            cache[key] = _signed(SYMBOLS[kind_for_class(cls, role, len(specs), nbus)].name, signs)
        out[i] = cache[key]
    for i in np.flatnonzero(m.elem_switch & (m.elem_role == LINE)).tolist():
        out[i] = INDEX["switch_open" if m.elem_open[i] else "switch"]
    for i, t in m.elem_target.items():
        if out[i] < 0:                                      # a control on a disabled element, for instance
            out[i] = kind_for_class(m.elem_class[i], ATTACHED)
        if m.elem_class[i].lower() == "regcontrol" and out[t] >= 0:
            base = SYMBOLS[out[t]].name
            if base.partition(":")[0] in ("xfmr2", "xfmr3", "xfmr3j", "auto"):
                out[t] = _varying(base)
    return out


def draw(painter: QPainter, kind: int, x: float, y: float, radius: float, angle: float = 0.0,
         color: QColor = QColor("#2b2d42"), width: float = 1.4, signs: bool = False) -> None:
    """Draw one symbol with plain painter calls (icons and previews)."""
    s = SYMBOLS[kind]
    k = radius / R
    c, sn = math.cos(angle), math.sin(angle)
    pen = QPen(color, width)
    pen.setCosmetic(True)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def at(u, v):
        return QPointF(x + k * (c * u - sn * v), y + k * (sn * u + c * v))

    painter.drawLines([QLineF(at(a, b), at(d, e)) for a, b, d, e, _s in s.segs]
                      + [QLineF(x + k * a, y + k * b, x + k * d, y + k * e) for a, b, d, e, _s in s.upright])
    for u, v, r, _s in s.circles:
        painter.drawEllipse(at(u, v), k * r, k * r)
    if signs and s.signs:
        painter.drawLines([QLineF(at(u, v) + QPointF(k * a, k * b), at(u, v) + QPointF(k * d, k * e))
                           for u, v, a, b, d, e, _s in s.signs])
    painter.setBrush(color)
    for poly in s.fills:
        painter.drawPolygon(QPolygonF([at(u, v) for u, v in poly]))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    draw_texts(painter, [(s, x, y, radius)], color)


def draw_texts(painter: QPainter, items, color: QColor | None = None) -> None:
    """Letters of the symbols: ``items`` = (symbol, x, y, radius[, colour]) in scene coordinates."""
    t = painter.worldTransform()
    scale = math.hypot(t.m11(), t.m12())
    painter.save()
    painter.resetTransform()
    font = QFont(painter.font())
    now = None
    for it in items:
        s, x, y, radius = it[:4]
        k = radius * scale / R
        p = t.map(QPointF(x, y))
        painter.setPen(it[4] if len(it) > 4 else color)
        for text, u, v, h in s.texts:
            size = max(int(round(h * k)), 1), s.bold
            if size != now:
                now = size
                font.setPixelSize(size[0])
                font.setBold(size[1])
                painter.setFont(font)
            w = 60 * k
            painter.drawText(QRectF(p.x() + u * k - w, p.y() + v * k - h * k, 2 * w, 2 * h * k),
                             Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()
