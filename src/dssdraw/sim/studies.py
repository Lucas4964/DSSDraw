"""Study specifications -> native OpenDSS commands.

A study is only a sequence of the engine's own commands (``Set mode=...``,
``Solve``), run on a fresh Study engine built from the current document.
Nothing is computed here.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Solution modes: the word "Set mode=" takes -> (number of solutions, seconds of each step) that
# the engine puts in place with it (tests/compat/test_studies.py asks the engine); None: the mode
# does not use it.  "MonteCarlo2" would not do: the engine reads it as M1.
MODES: dict[str, tuple[int | None, float | None]] = {
    "Snapshot": (None, None), "Daily": (24, 3600), "Yearly": (8760, 3600), "PeakDay": (24, 3600),
    "DutyCycle": (100, 1), "Time": (1, 3600), "Dynamic": (100, 0.001), "FaultStudy": (None, None),
    "Harmonic": (None, None), "HarmonicT": (1, 3600), "Direct": (None, None), "M1": (100, None), "M2": (100, 3600),
    "M3": (100, None), "MF": (100, None), "LD1": (None, 3600), "LD2": (None, None)}
MONTE_CARLO = ("M1", "M2", "M3", "MF")
KEEP_NUMBER = ("DutyCycle", "Dynamic", *MONTE_CARLO)                # these go on with the number of before


def mode_word(said: str) -> str:
    """'DUtycycle' -> 'DutyCycle': the mode as "Get mode" tells it, in our spelling."""
    return next((w for w in MODES if said and w.lower().startswith(said.lower())), said)


def defaults(word: str, number: str = "") -> tuple[int | None, float | None]:
    """Number and step of a mode when nobody says them.  ``number``: what the script leaves set."""
    n, step = MODES.get(word, (None, None))
    if word in KEEP_NUMBER and number.isdigit() and int(number) > 1:
        n = int(number)
    return n, step


def how_many(word: str, number: int) -> int:
    """Instants of a solution in a mode; about, where they do not go by its number."""
    return {"Snapshot": 1, "Direct": 1, "FaultStudy": 1, "PeakDay": 24, "Harmonic": 30, "LD1": 24 * 24, "LD2": 24}.get(word, number)


# Modes the engine only enters from a solved power flow (Solution.OK_for_Dynamics /
# OK_for_Harmonics): a snapshot solve is run first, as one would in a script.
NEEDS_PRIOR_SNAPSHOT = {"dynamic", "harmonic", "harmonict", "faultstudy"}


@dataclass
class StudySpec:
    mode: str = "snapshot"
    number: int | None = None          # time steps (daily/yearly/duty/dynamic/MonteCarlo)
    stepsize: str | None = None        # e.g. "1h", "15m", "0.001s"
    hour: float | None = None
    loadmult: float | None = None
    controlmode: str | None = None     # Static | Event | Time | Off
    extra: list[str] = field(default_factory=list)   # further native commands, run before Solve

    def commands(self) -> list[str]:
        cmds: list[str] = []
        if self.mode.lower() in NEEDS_PRIOR_SNAPSHOT:
            cmds += ["set mode=snapshot", "solve"]
        opts = [f"mode={self.mode}"]
        if self.controlmode:
            opts.append(f"controlmode={self.controlmode}")
        if self.loadmult is not None:
            opts.append(f"loadmult={self.loadmult:g}")
        if self.hour is not None:
            opts.append(f"hour={self.hour:g}")
        if self.number is not None:
            opts.append(f"number={self.number}")
        if self.stepsize:
            opts.append(f"stepsize={self.stepsize}")
        cmds.append("set " + " ".join(opts))
        cmds += list(self.extra)
        cmds.append("solve")
        return cmds

    @property
    def label(self) -> str:
        steps = " x ".join(str(v) for v in (self.number, self.stepsize) if v)
        return f"{self.mode}, {steps}" if steps else self.mode
