"""Every instant of a calculation.

OpenDSS keeps only the last instant of a solution; what records the others is its own Monitor.  On an engine that is
used for nothing else, the same circuit gets a Monitor on every element, and the same commands are run again.  The
circuit of the user, and the engine that gives the results on the screen, never have these monitors.
"""

from __future__ import annotations

import numpy as np

from .ddll import DirectDLL
from .queries import element_values, has_variables

NAME = "dssdraw_"                                    # of the monitors, and a number
HEADER = 272                                         # bytes of a ByteStream before its records
AT_ONE_END, TAP, VARIABLES, STEPS, LOSSES, ALL_ENDS = 0, 2, 3, 6, 9, 11             # modes of a Monitor


class Recorder:
    """``start`` when the circuit is built, ``again`` before the last command and ``read`` after it.  Then ``element``,
    ``nodes`` and ``instant`` give what was recorded, in the order of ``queries.element_values``."""

    def __init__(self, dll: DirectDLL, pd_prefixes: tuple[str, ...], prefixes: tuple[str, ...]):
        self.d = dll
        self.asked = pd_prefixes, prefixes
        self.names: list[str] = []                   # the elements that are on
        self.made: list[tuple[int, int, int]] = []   # monitor -> (row of its element, mode, terminal)

    # ----------------------------------------------------------- recording
    def start(self) -> None:
        d, delivery, others = self.d, *({p.rstrip(".").lower() for p in which} for which in self.asked)
        built = not d.I("SystemY", 0)
        for full in d.V("Circuit", 6):
            cls = full.partition(".")[0].lower()
            if cls not in delivery and cls not in others:
                continue
            d.S("Circuit", 3, full)
            if not d.I("CktElement", 12):
                continue
            ends = d.I("CktElement", 0)
            # (not the mode of all the ends on an element of one: on a load it changes what the energy meters add)
            what = [(ALL_ENDS if ends > 1 else AT_ONE_END, 1)]
            if ends > 1 and cls in delivery:
                what.append((LOSSES, 1))
            if cls in ("transformer", "autotrans"):
                what += [(TAP, w) for w in range(1, ends + 1)]
            elif cls == "capacitor":
                what.append((STEPS, 1))
            elif cls in others and has_variables(d, cls):
                what.append((VARIABLES, 1))
            for mode, end in what:
                self._command(f"new monitor.{NAME}{len(self.made)} element={_quoted(full)} terminal={end} mode={mode}")
                self.made.append((len(self.names), mode, end))
            self.names.append(full)
        # a circuit with new elements has its nodes numbered again by the next solution: too late for a harmonic one
        self._command("makebuslist")
        # The script may have solved it already.  Then the matrix of the system has the loads as they were there, and the
        # next solution goes on with it; for the new elements it would be built again, with the loads as they are in the
        # first instant, and every result would change a little.  A monitor is not in the matrix: it is still good.
        if built:
            d.I("SystemY", 1, 0)

    def _command(self, line: str) -> None:
        r = self.d.command(line)
        if r.error_code:
            raise RuntimeError(f"{line}: {r.error_text.strip()}")

    def again(self) -> None:
        """Forget what was recorded so far."""
        for _k in self._each():
            pass

    def _each(self):
        """The number of each of our monitors while it is the active one; then it is emptied."""
        d = self.d
        i = d.I("Monitors", 0)
        while i:
            name = d.S("Monitors", 1).lower()
            if name.startswith(NAME):
                yield int(name[len(NAME):])
                d.I("Monitors", 2)
            i = d.I("Monitors", 1)

    def read(self) -> dict:
        """Take the records out of OpenDSS.  ``at``: [instant, (hour, second)], in a harmonic solution (frequency,
        harmonic); ``last``: what ``queries.element_values`` gives now."""
        d = self.d
        d.I("Monitors", 11)                                               # save what they still have to save
        records: list[np.ndarray] = [np.empty((0, 2), np.float32)] * len(self.made)
        for k in self._each():
            wide = 2 + d.I("Monitors", 17)
            records[k] = d.V("Monitors", 1)[HEADER:].view(np.float32).reshape(-1, wide)
        self.last = element_values(d, *self.asked)
        self.number = len(records[0]) if records else 0                   # of instants
        if self.last["names"] != self.names or any(len(x) != self.number for x in records):
            raise RuntimeError("the monitors do not have the same elements or instants")
        self._place(records)
        # what was read now has all its digits, and is of the last instant, unless an error ended the solution after it
        self.exact = False
        if self.number:
            got = self.instant(-1)
            self.exact = all(np.max(np.abs(got[x] - self.last[x]), initial=0) <= 1e-5 * np.max(np.abs(self.last[x]), initial=0)
                             for x in ("v", "i"))
        return {"at": records[0][:, :2].astype(float) if records else np.empty((0, 2)), "last": self.last}

    def _place(self, records: list[np.ndarray]) -> None:
        """Where each value is."""
        last, rows = self.last, len(self.names)
        self.main: list[np.ndarray] = [np.empty(0)] * rows                # row -> its voltages and currents
        self.rest: dict[int, list[tuple[int, int, np.ndarray]]] = {}      # row -> [(mode, terminal, record)]
        for (row, mode, end), x in zip(self.made, records, strict=True):
            if mode in (ALL_ENDS, AT_ONE_END):
                self.main[row] = x
            else:
                self.rest.setdefault(row, []).append((mode, end, x))
        # In a row of all of them, one after the other: where the size of each voltage and of each current is
        count = last["shape"][:, 0] * last["shape"][:, 1]
        self.first = np.concatenate(([0], np.cumsum(count)))              # row -> its first conductor
        self.row = np.repeat(np.arange(rows), count)                      # of each conductor
        self.conductor = np.arange(len(self.row)) - self.first[self.row]
        self.volts = (np.cumsum(2 + 4 * count) - 4 * count)[self.row] + 2 * self.conductor
        self.amps = self.volts + 2 * count[self.row]
        # The voltage of a node is that of a conductor that is there
        ends = [bus for buses, (_nt, nc, _phases) in zip(last["buses"], last["shape"].tolist()) for bus in buses for _c in range(nc)]
        at: dict[str, int] = {}
        for k, (bus, node) in enumerate(zip(ends, last["nodes"].tolist(), strict=True)):
            if node > 0:
                at.setdefault(f"{bus}.{node}".lower(), k)
        self.of_node = np.array([at.get(name.lower(), -1) for name in last["node_names"]], int)

    # ------------------------------------------------------------- giving
    def element(self, row: int) -> dict:
        """An element in all the instants: each array is [instant, ...]."""
        x, mine = self.main[row], slice(self.first[row], self.first[row + 1])
        half = 2 + (x.shape[1] - 2) // 2
        out = {"v": _complex(x[:, 2:half:2], x[:, 3:half:2]), "i": _complex(x[:, half::2], x[:, half + 1::2])}
        for mode, end, y in self.rest.get(row, ()):
            _add(out, mode, end, y[:, 2:].astype(float))
        if self.exact:
            out["v"][-1], out["i"][-1] = self.last["v"][mine], self.last["i"][mine]
            if "losses" in out:
                out["losses"][-1] = self.last["losses"][row]
        return out

    def nodes(self, first: int, after: int) -> dict:
        """The voltages of some nodes, one after the other in the list of all of them, in all the instants."""
        v = np.full((self.number, after - first), complex(np.nan, np.nan))
        for c, k in enumerate(self.of_node[first:after].tolist()):
            if k >= 0:
                at = 2 + 2 * self.conductor[k]
                x = self.main[self.row[k]]
                v[:, c] = _complex(x[:, at], x[:, at + 1])
        if self.exact:
            v[-1] = self.last["node_v"][first:after]
        return {"v": v}

    def instant(self, k: int) -> dict:
        """What changes, of all that ``queries.element_values`` gives, from an instant to another: in one of them."""
        x = np.concatenate([record[k] for record in self.main])
        v = _complex(x[self.volts], x[self.volts + 1])
        out = {"v": v, "i": _complex(x[self.amps], x[self.amps + 1]), "node_v": np.where(self.of_node >= 0, v[self.of_node], np.nan),
               "losses": np.full(len(self.names), complex(np.nan, np.nan)), "taps": {}, "steps": {}, "variables": {}}
        for row, more in self.rest.items():
            own: dict = {}
            for mode, end, y in more:
                _add(own, mode, end, y[k, 2:].astype(float))
            for what, value in own.items():
                out[what][row] = value
        # (Not the state variables: those that a battery has now are already the ones of the next instant)
        if self.exact and k % self.number == self.number - 1:
            out |= {what: self.last[what] for what in ("v", "i", "node_v", "losses")}
        return out


def _add(out: dict, mode: int, end: int, x: np.ndarray) -> None:
    """What a monitor besides the one of voltages and currents recorded: [..., value]."""
    if mode == LOSSES:
        out["losses"] = x[..., 0] + 1j * x[..., 1]
    elif mode == TAP:                                                      # one monitor for each winding, in order
        out["taps"] = x if end == 1 else np.concatenate([out["taps"], x], axis=-1)
    else:
        out["steps" if mode == STEPS else "variables"] = x


def _complex(size: np.ndarray, degrees: np.ndarray) -> np.ndarray:
    return size * np.exp(1j * np.radians(degrees.astype(float)))


def _quoted(name: str) -> str:
    return next(a + name + b for a, b in ('""', "''", "()", "[]", "{}") if a not in name and b not in name)
