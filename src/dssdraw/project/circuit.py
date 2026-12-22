"""What a circuit needs besides its elements: the source, the frequency and the voltage
bases.  The text of a new circuit, and the edits that change an open one."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .planner import ConsoleStmt, SetOption, SetProperty, resolve_name
from .session import ProjectSession, same_value
from .tables import number

BASE_TOLERANCE = 0.05            # a base this far from a level of the circuit is not its base
SOURCE = {"basekv": "basekv", "pu": "pu", "angle": "angle", "phases": "phases", "mvasc3": "MVAsc3", "mvasc1": "MVAsc1"}


@dataclass
class CircuitSettings:
    """Values as text, as OpenDSS writes them."""
    basekv: str = "13.8"
    pu: str = "1"
    angle: str = "0"
    phases: str = "3"
    frequency: str = "60"
    mvasc3: str = "2000"
    mvasc1: str = "2100"
    bases: list[str] = field(default_factory=list)         # line to line, kV


@dataclass
class CircuitInfo:
    """The settings of an open circuit and what its elements say about the voltage bases."""
    settings: CircuitSettings
    levels: list[tuple[str, float]]                        # element that has it, line-to-line kV
    calculated: bool                                       # the script has a CalcVoltageBases
    given: bool                                            # the script has a Set VoltageBases

    @property
    def missing(self) -> list[tuple[str, float]]:
        return missing_bases(self.levels, [float(b) for b in self.settings.bases])


def bases_from_text(text: str) -> list[str] | None:
    """The voltages of a list typed by the user, highest first; None if it is not one.
    "13,8 0,38", "13.8, 0.38" and "[13.8 0.38]" are all two of them."""
    text = text.strip().strip("[](){}\"'")
    parts = re.split(r"[\s;|]+|,(?=\s|$)" if "." not in text else r"[\s;|,]+", text)
    found = [number(p) for p in parts if p.strip(", ")]
    if any(v is None or float(v) <= 0 for v in found):
        return None
    return sorted({"%g" % float(v): "%g" % float(v) for v in found}, key=float, reverse=True)


def missing_bases(levels: list[tuple[str, float]], bases: list[float]) -> list[tuple[str, float]]:
    """The levels of the circuit that no base is near to: OpenDSS would take the nearest one
    all the same, and give a wrong voltage in pu."""
    return [(who, kv) for who, kv in levels if not any(abs(b - kv) <= BASE_TOLERANCE * kv for b in bases)]


def new_circuit_text(name: str, s: CircuitSettings) -> bytes:
    """A script that any OpenDSS runs.  New elements go in after the source, before the bases."""
    lines = ["Clear", f"Set DefaultBaseFrequency={s.frequency}",
             f"New Circuit.{name} " + " ".join(f"{prop}={getattr(s, key)}" for key, prop in SOURCE.items())]
    if s.bases:
        lines += [f"Set VoltageBases=[{' '.join(s.bases)}]", "CalcVoltageBases"]
    return ("\r\n".join([*lines, "Solve"]) + "\r\n").encode("ascii")


def read(session: ProjectSession) -> CircuitInfo:
    """(session thread)"""
    props = session.engine.call("object_properties", "Vsource", "source") or {"names": [], "values": []}
    got = {n.lower(): v for n, v in zip(props["names"], props["values"])}
    values = {key: got[prop.lower()] for key, prop in SOURCE.items() if got.get(prop.lower())}
    values = {k: number(v) or v for k, v in values.items()}
    calculated = given = False
    options = [o.name.lower() for o in session.schema.options]
    bases_option = resolve_name(options, "voltagebases")
    for st in session.doc.statements:
        command = st.command.lower()
        calculated |= command == "calcvoltagebases"
        given |= command == "set" and any(t.name and resolve_name(options, t.name) == bases_option
                                          for t in session.doc.tokens(st)[1:])
    bases = bases_from_text(session.engine.call("command", "Get VoltageBases").result or "") if given or calculated else []
    frequency = number(session.engine.call("command", "Get DefaultBaseFrequency").result or "") or "60"
    return CircuitInfo(CircuitSettings(**values, frequency=frequency, bases=bases or []),
                       session.engine.call("voltage_levels"), calculated, given)


def changes(old: CircuitInfo, new: CircuitSettings) -> list:
    """Intents that take the circuit from ``old`` to ``new``."""
    was, out = old.settings, []
    if not same_value(new.frequency, was.frequency):
        out.append(SetOption("DefaultBaseFrequency", new.frequency))
    out += [SetProperty("Vsource", "source", prop, getattr(new, key)) for key, prop in SOURCE.items()
            if not same_value(getattr(new, key), getattr(was, key))]
    if new.bases and (new.bases != was.bases or not old.given):
        out.append(SetOption("VoltageBases", f"[{' '.join(new.bases)}]"))
    if new.bases and not old.calculated:
        out.append(ConsoleStmt("CalcVoltageBases"))
    return out

