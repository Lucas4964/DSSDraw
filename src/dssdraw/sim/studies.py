"""Study specifications -> native OpenDSS commands.

A study is only a sequence of the engine's own commands (``Set mode=...``,
``Solve``), run on a fresh Study engine built from the current document.
Nothing is computed here.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Solution modes accepted by "Set mode=" (OpenDSS keywords).
MODES = ["snapshot", "daily", "yearly", "dutycycle", "direct", "peakday", "monteCarlo1", "monteCarlo2",
         "monteCarlo3", "LD1", "LD2", "faultstudy", "dynamic", "harmonic", "harmonicT", "time"]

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
        n = f", {self.number} x {self.stepsize}" if self.number else ""
        return f"{self.mode}{n}"
