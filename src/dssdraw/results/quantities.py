"""The tables of the Elements tab: one quantity at a time, in one unit, with a column for each phase.

OpenDSS gives the voltage and the current of every conductor (``engine.queries.element_values``).  Here they are
put by phase, and combined only by what defines each quantity: S = V I*, the difference between two phases, the
symmetrical components, a ratio.
"""

from __future__ import annotations

import copy
import math
import re
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from ..model.circuit import PHASE_LETTERS

BUS = "Bus"
NEUTRAL, TOTAL = 4, 100                      # places of columns; those of the phases A, B and C are 1, 2 and 3
WOUND = ("transformer", "autotrans", "gictransformer")
PAIRS = ((1, 2), (2, 3), (3, 1))
TURN = np.exp(2j * np.pi / 3)
SMALL_KVA = 0.01                             # with less than this a power factor or a loss in % says nothing

Columns = dict[tuple[int, str], np.ndarray]  # (place, title) -> a value for each row


def QT_TRANSLATE_NOOP(_context: str, text: str) -> str:
    """Marks the texts to translate (this module does not need Qt)."""
    return text


def natural(text: str) -> list:
    """To sort bus_2 before bus_10."""
    return [(0, int(x), "") if x.isdecimal() else (1, 0, x) for x in re.split(r"(\d+)", text.lower()) if x]


def _only(where: np.ndarray, x: np.ndarray) -> np.ndarray:
    return np.where(where, x, np.nan)


@dataclass
class Block:
    """Elements with the same terminals and conductors, one in each row; or one element, with an instant in each
    row.  Every array begins with the row, and one that is the same for all may have a single one."""

    nodes: np.ndarray                        # [terminal, conductor]: 1, 2, 3 are A, B, C; 0 the ground; -1 of another bus
    v: np.ndarray                            # [terminal, conductor] volts to ground, complex
    i: np.ndarray                            # [terminal, conductor] amperes that enter the element, complex
    base: np.ndarray                         # [terminal] volts to neutral; NaN: the bus has no voltage base
    amps: np.ndarray                         # [normal, emergency] limits; NaN: it has none
    losses: np.ndarray                       # W + j var; NaN: nothing goes through it
    phases: int
    wound: bool                              # a transformer
    many: bool                               # the rows are different elements
    numbers: bool = False                    # there are nodes above 4, so 4 is not the neutral
    times: float = 1.0                       # 3 in a circuit given by its positive sequence: one phase stands for three
    taps: np.ndarray | None = None           # [winding, (tap, lowest, highest, number of steps)]
    steps: np.ndarray | None = None          # [step] of a capacitor: 1 on, 0 off
    variable: Callable[[str], np.ndarray] | None = None

    def letter(self, node: int) -> str:
        return str(node) if node > NEUTRAL or node == NEUTRAL and self.numbers else PHASE_LETTERS[node]

    def at(self, t: int) -> list[int]:
        """The nodes of a terminal, without the ground."""
        return [n for n in np.unique(self.nodes[:, t]).tolist() if n > 0]

    def several(self, t: int) -> np.ndarray:
        """Does the terminal use more than one node, besides the ground?"""
        n = np.sort(self.nodes[:, t], axis=1)
        return (n[:, 0] > 0) + ((n[:, 1:] != n[:, :-1]) & (n[:, 1:] > 0)).sum(axis=1) > 1

    def first(self, t: int, node: int, x: np.ndarray) -> np.ndarray:
        """Of ``x`` [conductor], what the first conductor at the node has."""
        here = self.nodes[:, t] == node
        return _only(here.any(axis=1), np.where(here & (np.cumsum(here, axis=1) == 1), x, 0).sum(axis=1))

    def sum(self, t: int, node: int, x: np.ndarray) -> np.ndarray:
        """Of ``x`` [conductor], what all the conductors at the node have together."""
        here = self.nodes[:, t] == node
        return _only(here.any(axis=1), np.where(here, x, 0).sum(axis=1))

    def volts(self, t: int, node: int) -> np.ndarray:
        return self.first(t, node, self.v[:, t])

    def current(self, t: int, node: int) -> np.ndarray:
        return self.sum(t, node, self.i[:, t])

    def power(self, t: int) -> np.ndarray:
        """kVA that enter by each conductor of a terminal."""
        return np.where(self.nodes[:, t] > 0, self.v[:, t] * self.i[:, t].conj(), 0) / 1000

    def total(self, t: int) -> np.ndarray:
        """kVA that enter by a terminal."""
        return self.times * self.power(t).sum(axis=1)

    def largest(self) -> np.ndarray:
        """The largest current of the phases at the terminal 1: the one OpenDSS compares with the limits."""
        return np.abs(self.i[:, 0, :self.phases]).max(axis=1)


# ---------------------------------------------------------------- how each one is read
def _phase_voltage(b: Block, t: int) -> Columns:
    return {(n, "V" + b.letter(n)): b.volts(t, n) for n in b.at(t)}


def _line_voltage(b: Block, t: int) -> Columns:
    at = b.at(t)
    return {(k, f"V{b.letter(m)}{b.letter(n)}"): b.volts(t, m) - b.volts(t, n)
            for k, (m, n) in enumerate(PAIRS, 1) if m in at and n in at}


def _kilo(read):
    return lambda b, t: {k: x / 1000 for k, x in read(b, t).items()}


def _per_unit(read, times: float = 1.0):
    return lambda b, t: {k: x / (b.base[:, t] * times) for k, x in read(b, t).items()}


def _components(b: Block, t: int, what: str) -> tuple[np.ndarray, ...] | None:
    """The symmetrical components (1, 2, 0) of the voltage or the current of the phases A, B and C."""
    if not {1, 2, 3} <= set(b.at(t)):
        return None
    of = b.volts if what == "V" else b.current
    x, y, z = of(t, 1), of(t, 2), of(t, 3)
    return (x + TURN * y + TURN ** 2 * z) / 3, (x + TURN ** 2 * y + TURN * z) / 3, (x + y + z) / 3


def _sequence(what: str):
    def read(b: Block, t: int) -> Columns:
        found = _components(b, t, what)
        return {} if found is None else {(k, f"{what}{n}"): x for k, (n, x) in enumerate(zip("120", found), 1)}

    return read


def _unbalance(what: str):
    def read(b: Block, t: int) -> Columns:
        found = _components(b, t, what)
        if found is None:
            return {}
        one, two, zero = map(np.abs, found)
        one = _only(one > 1e-9, one)
        return {(1, f"{what}2/{what}1"): 100 * two / one, (2, f"{what}0/{what}1"): 100 * zero / one}

    return read


def _drop(per_cent: bool):
    """How much the magnitude of the voltage falls from the terminal 1 to the 2, in each conductor."""
    def read(b: Block, _t: int) -> Columns:
        if b.wound or b.nodes.shape[1] != 2:
            return {}
        drop = np.where(b.nodes[:, 1] > 0, np.abs(b.v[:, 0]) - np.abs(b.v[:, 1]), np.nan)
        if per_cent:
            drop = 100 * drop / b.base[:, :1]
        return {(n, b.letter(n)): _only(np.isfinite(b.losses), b.first(0, n, drop)) for n in b.at(0)}

    return read


def _current(b: Block, t: int) -> Columns:
    out = {(n, "I" + b.letter(n)): b.current(t, n) for n in b.at(t)}
    several = b.several(t)
    # a neutral that goes to the ground (one without any current is the spare conductor of a delta)
    ground = _only(several, b.current(t, 0))
    ground = _only(ground != 0, ground) if b.many else ground if np.any(ground) else ground * np.nan
    if np.isfinite(ground).any():
        neutral, node4 = (NEUTRAL, "IN"), out.get((NEUTRAL, "IN"))
        out[neutral] = ground if node4 is None else np.where(
            np.isnan(node4), ground, node4 + np.where(np.isnan(ground), 0, ground))
    if b.nodes.shape[1] > 1 and not b.wound and several.any():
        out[TOTAL, "I residual"] = _only(several, b.i[:, t].sum(axis=1))
    return out


def _loading(limit: int):
    def read(b: Block, _t: int) -> Columns:
        amps, nodes = b.amps[:, limit], b.at(0)
        out = {}
        if b.many or len(nodes) > 1:
            for n in nodes:
                here = b.nodes[:, 0] == n
                out[n, b.letter(n)] = 100 * _only(here.any(axis=1), np.where(here, np.abs(b.i[:, 0]), 0).max(axis=1)) / amps
        out[TOTAL, "Max"] = 100 * b.largest() / amps
        return out

    return read


def _power(name: str, of=lambda s: s):
    def read(b: Block, t: int) -> Columns:
        s, nodes = b.power(t), b.at(t)
        out = {(n, name + b.letter(n)): of(b.sum(t, n, s)) for n in nodes}
        if b.many or len(nodes) > 1 or b.times > 1:
            out[TOTAL, name + " total"] = of(b.total(t))
        return out

    return read


def _factor(s: np.ndarray) -> np.ndarray:
    """As OpenDSS gives it: negative when P and Q have opposite signs."""
    size = np.abs(s)
    return np.abs(s.real) / _only(size > SMALL_KVA, size) * np.where(s.real * s.imag < 0, -1, 1)


def _losses(b: Block, _t: int) -> Columns:
    """Of each phase, what enters by one end and does not leave by the other.  Not in a transformer, where the
    phases of one side are not those of the other."""
    out, nodes = {}, b.at(0)
    if not b.wound and (b.many or len(nodes) > 1 or b.times > 1):
        s = sum(b.power(t) for t in range(b.nodes.shape[1]))
        out = {(n, b.letter(n)): _only(np.isfinite(b.losses), b.sum(0, n, s)) for n in nodes}
    out[TOTAL, "Total"] = b.losses / 1000
    return out


def _losses_in_per_cent(b: Block, _t: int) -> Columns:
    enters = sum(np.maximum(b.total(t).real, 0) for t in range(b.nodes.shape[1]))
    return {(TOTAL, "Total"): b.losses.real / 10 / _only(enters > SMALL_KVA, enters)}


def _summary(b: Block, _t: int) -> Columns:
    s, most, found = b.total(0), b.largest(), _components(b, 0, "I")
    out = {(1, "P (kW)"): s.real, (2, "Q (kvar)"): s.imag, (3, "Losses (kW)"): b.losses.real / 1000,
           (4, "|I| max (A)"): most, (5, "Loading (%)"): 100 * most / b.amps[:, 0], (6, "I2/I1 (%)"): most * np.nan}
    if found is not None:
        one = np.abs(found[0])
        out[6, "I2/I1 (%)"] = 100 * np.abs(found[1]) / _only(one > 1e-9, one)
    return out


def _taps(b: Block, _t: int) -> Columns:
    return {} if b.taps is None else {(w + 1, f"Winding {w + 1}"): b.taps[:, w, 0] for w in range(b.taps.shape[1])}


def _positions(b: Block, _t: int) -> Columns:
    """Steps from the middle of the range, as the RegControl counts them."""
    if b.taps is None:
        return {}
    tap, low, high, count = np.moveaxis(b.taps, 2, 0)
    at = np.round((tap - (low + high) / 2) / ((high - low) / count))
    return {(w + 1, f"Winding {w + 1}"): at[:, w] for w in range(at.shape[1])}


def _steps(b: Block, _t: int) -> Columns:
    return {} if b.steps is None else {(k + 1, f"Step {k + 1}"): b.steps[:, k] for k in range(b.steps.shape[1])}


# ----------------------------------------------------------------------- the list
@dataclass(frozen=True)
class Quantity:
    title: str
    group: str
    read: Callable[[Block, int], Columns]
    needs: str                               # what an element must have (see Values.has)
    decimals: tuple[int, ...]                # of the columns, or of all of them
    share: str = ""                          # columns with the same letter get more decimals when all are small
    columns: str = ""                        # those of A, B and C, which a table of many elements always has
    part: Callable[[np.ndarray], np.ndarray] | None = None        # what to show of complex values
    angles: bool = False                     # and then their angles
    terminal: bool = False                   # each terminal has its own
    whole: bool = False                      # without decimals when there is nothing after the point


def _many(group: str, *rows) -> list[Quantity]:
    return [Quantity(title, group, read, needs, (decimals,), **more) for title, read, needs, decimals, more in rows]


_EACH = dict(terminal=True)
_POLAR = dict(part=np.abs, angles=True, terminal=True)
_V, _LL, _ABC = dict(columns="VA VB VC", **_POLAR), dict(columns="VAB VBC VCA", **_POLAR), dict(columns="A B C")


def _by_phase(letter: str, share: str = "a", **more) -> dict:
    return dict(columns=" ".join(letter + n for n in "ABC"), share=share) | (more or _EACH)


SUMMARY = Quantity(QT_TRANSLATE_NOOP("Quantities", "Summary"), "", _summary, "current", (1, 1, 3, 1, 1, 2), "aabc--")
QUANTITIES = [SUMMARY, *_many(
    QT_TRANSLATE_NOOP("Quantities", "Voltage"),
    (QT_TRANSLATE_NOOP("Quantities", "Phase Voltage (kV)"), _kilo(_phase_voltage), "voltage", 4, _V),
    (QT_TRANSLATE_NOOP("Quantities", "Phase Voltage (pu)"), _per_unit(_phase_voltage), "voltage", 4, _V),
    (QT_TRANSLATE_NOOP("Quantities", "Line Voltage (kV)"), _kilo(_line_voltage), "pair", 4, _LL),
    (QT_TRANSLATE_NOOP("Quantities", "Line Voltage (pu)"), _per_unit(_line_voltage, 3 ** 0.5), "pair", 4, _LL),
    (QT_TRANSLATE_NOOP("Quantities", "Sequence Voltage (kV)"), _kilo(_sequence("V")), "three", 4, _POLAR),
    (QT_TRANSLATE_NOOP("Quantities", "Voltage Unbalance (%)"), _unbalance("V"), "three", 2, _EACH),
    (QT_TRANSLATE_NOOP("Quantities", "Voltage Drop (V)"), _drop(False), "drop", 1, _ABC | dict(share="a")),
    (QT_TRANSLATE_NOOP("Quantities", "Voltage Drop (%)"), _drop(True), "drop", 2, _ABC),
), *_many(
    QT_TRANSLATE_NOOP("Quantities", "Current"),
    (QT_TRANSLATE_NOOP("Quantities", "Current (A)"), _current, "current", 1, _by_phase("I", **_POLAR)),
    (QT_TRANSLATE_NOOP("Quantities", "Sequence Current (A)"), _sequence("I"), "three current", 1, _POLAR | dict(share="a")),
    (QT_TRANSLATE_NOOP("Quantities", "Current Unbalance (%)"), _unbalance("I"), "three current", 2, _EACH),
    (QT_TRANSLATE_NOOP("Quantities", "Loading (% of normal)"), _loading(0), "normal", 1, _ABC),
    (QT_TRANSLATE_NOOP("Quantities", "Loading (% of emergency)"), _loading(1), "emergency", 1, _ABC),
), *_many(
    QT_TRANSLATE_NOOP("Quantities", "Power"),
    (QT_TRANSLATE_NOOP("Quantities", "Active Power (kW)"), _power("P"), "current", 1, _by_phase("P", part=np.real, terminal=True)),
    (QT_TRANSLATE_NOOP("Quantities", "Reactive Power (kvar)"), _power("Q"), "current", 1, _by_phase("Q", part=np.imag, terminal=True)),
    (QT_TRANSLATE_NOOP("Quantities", "Apparent Power (kVA)"), _power("S"), "current", 1, _by_phase("S", **_POLAR)),
    (QT_TRANSLATE_NOOP("Quantities", "Power Factor"), _power("PF", _factor), "current", 3, _by_phase("PF", "")),
), *_many(
    QT_TRANSLATE_NOOP("Quantities", "Losses"),
    (QT_TRANSLATE_NOOP("Quantities", "Active Losses (kW)"), _losses, "losses", 3, _ABC | dict(share="a", part=np.real)),
    (QT_TRANSLATE_NOOP("Quantities", "Reactive Losses (kvar)"), _losses, "losses", 3, _ABC | dict(share="a", part=np.imag)),
    (QT_TRANSLATE_NOOP("Quantities", "Losses (%)"), _losses_in_per_cent, "losses", 2, {}),
), *_many(
    QT_TRANSLATE_NOOP("Quantities", "Taps"),
    (QT_TRANSLATE_NOOP("Quantities", "Tap (pu)"), _taps, "taps", 5, {}),
    (QT_TRANSLATE_NOOP("Quantities", "Tap Position"), _positions, "taps", 0, {}),
), *_many(
    QT_TRANSLATE_NOOP("Quantities", "Steps"),
    (QT_TRANSLATE_NOOP("Quantities", "Steps"), _steps, "steps", 0, {}),
)]
FOR_A_BUS = next(q for q in QUANTITIES if q.title == "Phase Voltage (kV)")        # shown when the chosen one is not there
VARIABLES = QT_TRANSLATE_NOOP("Quantities", "State variables")


def _state(name: str) -> Quantity:
    """A state variable of a generator, a PV system, a battery..."""
    return Quantity(name, VARIABLES, lambda b, _t: {(1, name): b.variable(name)}, "variables", (2,), "a", whole=True)


# ------------------------------------------------------------------------ the table
@dataclass
class Sheet:
    """A row for each element, or for each instant."""

    titles: list[str]
    data: np.ndarray                         # [row, column]; NaN: nothing to show
    decimals: list[int]
    places: list[int]                        # of each column: 1 to 4 for A, B, C and N, TOTAL, or 0 for others
    angles: int                              # the last columns are angles: how many

    def text(self, r: int, c: int) -> str:
        x = float(self.data[r, c])
        if x != x:
            return ""
        text = f"{x:.{self.decimals[c]}f}"
        return text[1:] if text[0] == "-" and not text.strip("-0.") else text


def _sheet(q: Quantity, blocks: list[tuple[np.ndarray, Block]], rows: int, t: int, many: bool) -> Sheet:
    found: Columns = {}
    empty = lambda: np.full(rows, np.nan, complex if q.part else float)
    with np.errstate(divide="ignore", invalid="ignore"):
        for at, b in blocks:
            for key, x in q.read(b, t).items():
                if key not in found:
                    found[key] = empty()
                found[key][at] = x
    phases = list(enumerate(q.columns.split(), 1))
    if many and any(key in found for key in phases):
        for key in phases:
            found.setdefault(key, empty())
    keys = sorted(found)
    columns = [np.where(np.isfinite(found[k]), found[k].real if q.part is None else q.part(found[k]), np.nan) for k in keys]
    decimals = [q.decimals[min(k, len(q.decimals) - 1)] for k in range(len(keys))]
    share = [q.share[min(k, len(q.share) - 1)] if q.share else "-" for k in range(len(keys))]
    for group in set(share) - {"-"}:
        among = [k for k, g in enumerate(share) if g == group]
        size = [np.abs(found[keys[k]]) for k in among]
        top = max(float(np.max(x[np.isfinite(x)], initial=0)) for x in size)
        for k in among if top > 1e-6 else ():                               # three figures of the largest one, at least
            decimals[k] = min(max(decimals[k], 2 - math.floor(math.log10(top))), 6)
    if q.whole and all(np.all((x == np.round(x)) | np.isnan(x)) for x in columns):
        decimals = [0] * len(decimals)
    titles = [title for _place, title in keys]
    places = [place if place == TOTAL or q.columns else 0 for place, _title in keys]
    if q.angles and keys:
        top = np.fmax.reduce(columns)                        # (what is next to nothing in its row has no angle)
        columns += [np.where(x > 1e-6 * top, np.degrees(np.angle(found[k])), np.nan) for k, x in zip(keys, columns)]
        titles += [title + " (°)" for title in titles]
        decimals += [1] * len(keys)
        places *= 2
    data = np.column_stack(columns) if columns else np.empty((rows, 0))
    return Sheet(titles, data, decimals, places, len(keys) if q.angles else 0)


# -------------------------------------------------------------------- the elements
class Values:
    """What the engine has of every element and bus, in one instant (see ``engine.queries.element_values``)."""

    def __init__(self, raw: dict):
        nodes_of: dict[str, list[int]] = {}
        for name in raw["node_names"]:
            bus, _, node = name.rpartition(".")
            nodes_of.setdefault(bus, []).append(int(node))
        n = len(raw["names"])
        self.names: list[str] = raw["names"] + [f"{BUS}.{b}" for b in nodes_of]
        self.index = {name.lower(): k for k, name in enumerate(self.names)}
        self.buses: list[tuple[str, ...]] = raw["buses"] + [(b,) for b in nodes_of]          # of each terminal
        self.shape = np.concatenate([np.asarray(raw["shape"], int).reshape(-1, 3),
                                     np.array([(1, len(x), len(x)) for x in nodes_of.values()], int).reshape(-1, 3)])
        nt, nc, _phases = self.shape.T
        self.start = np.concatenate(([0], np.cumsum(nt * nc)))
        self.end_start = np.concatenate(([0], np.cumsum(nt)))
        self.nodes = np.concatenate([raw["nodes"], np.array([x for v in nodes_of.values() for x in v], int)]).astype(int)
        bases = {b.lower(): kv * 1000 if kv > 0 else np.nan for b, kv in raw["bases"].items()}
        self.base = np.array([bases.get(b.lower(), np.nan) for ends in self.buses for b in ends])
        self.times = raw["times"]
        self.amps = np.full((len(self.names), 2), np.nan)
        self.amps[:n] = np.where(raw["amps"] > 0, raw["amps"], np.nan)
        self.taps, self.steps, self.variables = raw["taps"], raw["steps"], raw["variables"]       # row -> its own
        self._read(raw)
        # which can be asked together: the same class, terminals, conductors and phases
        classes = [name.partition(".")[0] for name in self.names]
        self.of_class: dict[str, list[int]] = {}
        for k, c in enumerate(classes):
            self.of_class.setdefault(c, []).append(k)
        order = {k: natural(name) for k, name in enumerate(self.names)}
        for rows in self.of_class.values():
            rows.sort(key=order.get)
        self.bus = np.arange(len(self.names)) >= n
        self.every = [k for c in self.classes() if c != BUS for k in self.of_class[c]]
        self.wound = np.array([c.lower() in WOUND for c in classes], bool)
        number = {c: k for k, c in enumerate(self.of_class)}
        kinds = np.column_stack(([number[c] for c in classes], self.shape)) if classes else np.empty((0, 4), int)
        self.kind = np.unique(kinds, axis=0, return_inverse=True)[1].reshape(-1)
        self._look()

    def _read(self, raw: dict) -> None:
        self.v = np.concatenate([raw["v"], raw["node_v"]])
        self.i = np.concatenate([raw["i"], np.zeros(len(raw["node_v"]), complex)])
        self.losses = np.full(len(self.names), complex(np.nan, np.nan))
        self.losses[:len(raw["losses"])] = raw["losses"]

    def at(self, raw: dict) -> Values:
        """The same elements in another instant (what ``engine.recorder`` gives of it)."""
        out = copy.copy(self)
        out._read(raw)
        out.losses[~self.has["losses"]] = np.nan
        out.taps = {r: _with_taps(self.taps[r], x) for r, x in raw["taps"].items()}
        out.steps = raw["steps"]
        out.variables = {r: (self.variables[r][0], x) for r, x in raw["variables"].items()}
        return out

    def _look(self) -> None:
        """What each element has, to know which quantities apply to it, and which terminals can be asked."""
        n = len(self.names)
        self.ends: list[list[int]] = [[] for _ in range(n)]                                    # not only the ground
        self.ends_with = {"pair": np.zeros(self.end_start[-1], bool), "three": np.zeros(self.end_start[-1], bool)}
        for k in range(self.kind.max(initial=-1) + 1):
            rows = np.flatnonzero(self.kind == k)
            nt, nc, _phases = self.shape[rows[0]]
            at = self.start[rows][:, None] + np.arange(nt * nc)
            if self.names[rows[0]].lower().startswith("autotrans."):
                # the far ends of the series winding, listed at the terminal 1, are at the bus of the 2: their
                # current is already in what OpenDSS gives there
                self.nodes[at[:, nc // 2:nc]] = -1
            nodes = self.nodes[at].reshape(-1, nt, nc)
            phases = np.stack([(nodes == p).any(axis=2) for p in (1, 2, 3)]).sum(axis=0)       # [row, terminal]
            ends = self.end_start[rows][:, None] + np.arange(nt)
            self.ends_with["pair"][ends], self.ends_with["three"][ends] = phases >= 2, phases == 3
            live = (nodes > 0).any(axis=2)
            for r, on in zip(rows.tolist(), live.tolist()):
                self.ends[r] = [t for t, x in enumerate(on) if x]
            self.losses[rows[live.sum(axis=1) < 2]] = np.nan               # nothing goes through a shunt
        through = np.isfinite(self.losses)
        lists = [np.isin(np.arange(n), list(x)) for x in (self.taps, self.steps, self.variables)]
        any_end = {what: np.logical_or.reduceat(on, self.end_start[:-1]) if n else on for what, on in self.ends_with.items()}
        self.has = {"voltage": np.ones(n, bool), "pair": any_end["pair"], "three": any_end["three"],
                    "current": ~self.bus, "three current": any_end["three"] & ~self.bus, "losses": through,
                    "drop": through & ~self.wound & (self.shape[:, 0] == 2), "normal": np.isfinite(self.amps[:, 0]),
                    "emergency": np.isfinite(self.amps[:, 1]), "taps": lists[0], "steps": lists[1], "variables": lists[2]}

    # ------------------------------------------------------------ asking
    def classes(self) -> list[str]:
        return sorted(self.of_class, key=str.lower)

    def rows(self, cls: str) -> list[int]:
        """Of a class, or of all of them ("": without the buses), by name."""
        return self.of_class.get(cls, []) if cls else self.every

    def quantities(self, rows: list[int], every: bool = False) -> list[Quantity]:
        """Those that some of these elements have.  ``every``: they are of all the classes."""
        out = [q for q in QUANTITIES if self.has[q.needs][rows].any()]
        names = {} if every else dict.fromkeys(x for r in rows if r in self.variables for x in self.variables[r][0])
        return out + [_state(x) for x in names]

    def terminals(self, row: int, q: Quantity) -> list[int]:
        """The terminals of an element where the quantity can be read; none if there is nothing to choose."""
        if not q.terminal:
            return []
        on = self.ends_with.get(q.needs.partition(" ")[0])
        ends = [t for t in self.ends[row] if on is None or on[self.end_start[row] + t]]
        return ends if len(self.ends[row]) > 1 else []

    def sheet(self, q: Quantity, rows: list[int], t: int = 0, many: bool = False) -> Sheet:
        """One row for each element.  ``many``: a table of different elements, with the same columns for all."""
        rows = np.asarray(rows, int)
        return _sheet(q, self._blocks(rows, many), len(rows), t, many)

    @property
    def recorded(self) -> int:
        """Bytes of an instant in the monitors of ``engine.recorder``: numbers of four, and two of them are the instant."""
        nt, nc, _phases = self.shape[~self.bus].T
        more = 4 * int(self.has["losses"].sum()) + 3 * sum(map(len, self.taps.values()))
        more += sum(2 + len(x) for x in [*self.steps.values(), *(x for _names, x in self.variables.values())])
        return 4 * (int((2 + 4 * nt * nc).sum()) + more)

    def place(self, row: int) -> tuple:
        """What to ask ``engine.recorder`` to have an element, or the nodes of a bus, in time."""
        if not self.bus[row]:
            return "element", row
        first = self.start[np.argmax(self.bus)]
        return "nodes", int(self.start[row] - first), int(self.start[row + 1] - first)

    def in_time(self, q: Quantity, row: int, t: int, raw: dict) -> Sheet:
        """One row for each instant of an element, or of a bus (``raw``: what ``engine.recorder`` gives of it)."""
        nt, nc, phases = self.shape[row].tolist()
        n = len(raw["v"])
        nothing = np.full(1, complex(np.nan, np.nan))
        names = self.variables[row][0] if row in self.variables else ()
        b = Block(
            self.nodes[self.start[row]:self.start[row + 1]].reshape(1, nt, nc), raw["v"].reshape(n, nt, nc),
            raw["i"].reshape(n, nt, nc) if "i" in raw else np.zeros((n, nt, nc), complex),
            self.base[self.end_start[row]:self.end_start[row + 1]][None], self.amps[[row]],
            raw["losses"] if self.has["losses"][row] else nothing, phases, bool(self.wound[row]), many=False, times=self.times,
            taps=_with_taps(self.taps[row], raw["taps"]) if "taps" in raw else None, steps=raw.get("steps"),
            variable=lambda name: raw["variables"][:, names.index(name)])
        b.numbers = bool((b.nodes > NEUTRAL).any())
        return _sheet(q, [(np.arange(n), b)], n, t, many=False)

    def _blocks(self, rows: np.ndarray, many: bool) -> list[tuple[np.ndarray, Block]]:
        out, kinds = [], self.kind[rows]
        for k in np.unique(kinds).tolist():
            at = np.flatnonzero(kinds == k)
            r = rows[at]
            nt, nc, phases = self.shape[r[0]].tolist()
            where = self.start[r][:, None] + np.arange(nt * nc)
            nodes, v, i = (x[where].reshape(-1, nt, nc) for x in (self.nodes, self.v, self.i))
            out.append((at, Block(
                nodes, v, i, self.base[self.end_start[r][:, None] + np.arange(nt)], self.amps[r], self.losses[r], phases,
                bool(self.wound[r[0]]), many, times=self.times, taps=_padded([self.taps.get(x) for x in r.tolist()]),
                steps=_padded([self.steps.get(x) for x in r.tolist()]), variable=self._variable(r.tolist()))))
        numbers = any((b.nodes > NEUTRAL).any() for _at, b in out)
        for _at, b in out:
            b.numbers = numbers
        return out

    def _variable(self, rows: list[int]) -> Callable[[str], np.ndarray]:
        def of(name: str) -> np.ndarray:
            return np.array([dict(zip(*self.variables.get(r, ((), ())))).get(name, np.nan) for r in rows], float)

        return of


def _with_taps(at: np.ndarray, taps: np.ndarray) -> np.ndarray:
    """[winding, (tap, lowest, highest, number of steps)] with other taps: [..., winding]."""
    out = np.broadcast_to(at, (*taps.shape, 4)).copy()
    out[..., 0] = taps
    return out


def _padded(lists: list[np.ndarray | None]) -> np.ndarray | None:
    """One row for each, all as long as the longest."""
    got = [x for x in lists if x is not None]
    if not got:
        return None
    out = np.full((len(lists), max(map(len, got)), *got[0].shape[1:]), np.nan)
    for k, x in enumerate(lists):
        if x is not None:
            out[k, :len(x)] = x
    return out
