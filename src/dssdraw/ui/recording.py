"""The instants of a calculation, for the tab of the elements.

The Study engine has only the last one.  The first time that the others are looked at, the calculation is made again
on an engine of its own, which records them (:mod:`~dssdraw.engine.recorder`) and stays there to give what is asked.
If that other calculation does not end exactly as the first one, it is not used.
"""

from __future__ import annotations

import numpy as np

from ..results.quantities import Values
from ..sim.studies import MONTE_CARLO, how_many, mode_word

NEW, RUNNING, READY, OVER = range(4)
LIMIT = 500e6                                             # bytes of what is recorded


class Recording:
    """When it is READY, ``texts`` and ``at`` (numbers) are the instants, ``title`` what they are and ``values`` those
    of the last one.  When it is OVER there is only the last one, and ``why`` tells it to who looks for the others."""

    def __init__(self, ctl, res: dict, overlay: dict[str, bytes], commands: list[tuple[str, int]]):
        self.ctl, self.res, self.master = ctl, res, ctl.project.master
        self.overlay, self.commands = overlay, commands    # with what the Study engine was built, and all it was told
        self.state, self.why, self.engine = NEW, "", None
        self.mode = mode_word(res["mode"])
        self.number = how_many(self.mode, res["number"])
        self.spectrum, seconds = self.mode.startswith("Harmonic"), self.mode in ("DutyCycle", "Dynamic")
        self.title = ctl.tr("Frequency (Hz)") if self.spectrum else ctl.tr("Time (s)") if seconds else ctl.tr("Hour")
        self._scale = (1, 0) if self.spectrum else (3600, 1) if seconds else (1, 1 / 3600)       # of (hour, second)
        self._then = lambda: None
        if self.number < 2:
            self.state = OVER
        elif self.mode in MONTE_CARLO:
            self._over(ctl.tr("a Monte Carlo solution draws other values each time that it is calculated."))
        elif any(ctl.console_category(line) == "include" for line, _error in commands):          # it may do anything
            self._over(ctl.tr("a file that the Console ran is not run again."))

    def _over(self, why: str = "") -> None:
        self.state = OVER
        self.why = self.ctl.tr("Only the last instant: %s") % why if why else ""

    # ----------------------------------------------------------- recording
    def start(self, values: Values, then) -> None:
        """Record them, if that was not done yet and nothing else is being calculated; ``then()`` when it ends."""
        c = self.ctl
        if self.state != NEW or c.study_running:
            return
        size = self.number * values.recorded
        if size > LIMIT:
            self._over(c.tr("the %s of this calculation would take %s MB. A Monitor on the element records it.")
                       % (f"{self.number:,}", f"{size / 1e6:,.0f}"))
            then()
            return
        self.state, self._then = RUNNING, then
        c.study_running = True
        c.study_started.emit("")
        c._run(c.record_exec, c.tr("Recording the instants"), self._record, self._recorded, on_error=self._failed)

    def _record(self) -> tuple[np.ndarray, Values] | None:
        """(On a thread of its own.)  None: it did not end as the first calculation."""
        c = self.ctl
        e = self.engine = c.engines.acquire("recorder")
        if self.state != RUNNING:                          # stopped before there was an engine to stop
            e.close()
            raise RuntimeError("stopped")
        c.load(e, self.master, self.overlay)
        e.call("record", "start", *c.asked())
        for k, (line, error) in enumerate(self.commands):
            if k == len(self.commands) - 1:
                e.call("record", "again")
            if e.call("command", line).error_code != error:
                return None
        for what, x in e.call("solution_results", c.pd_prefixes()).items():
            y = self.res[what]
            if x.tobytes() != y.tobytes() if isinstance(x, np.ndarray) else x != y:
                return None
        got = e.call("record", "read")
        n = len(got["at"])
        return got["at"], Values(got["last"]).at(e.call("record", "instant", n - 1)) if n > 1 else None

    def _recorded(self, got: tuple[np.ndarray, Values] | None) -> None:
        if self.state != RUNNING:
            return
        if got is None:
            self.stop(self.ctl.tr("calculated again, the circuit did not give the same results."))
        elif len(got[0]) < 2:
            self.stop()
        else:
            self.at, self.values = got[0] @ self._scale, got[1]
            self.texts = _texts(self.at)
            self._end(READY)

    def _failed(self, error: Exception) -> bool:
        if self.state == RUNNING:
            self.ctl.message.emit("debug", f"{type(error).__name__}: {error}")
            self.stop(self.ctl.tr("the others could not be recorded."))
        return True

    def stop(self, why: str = "") -> None:
        """Whatever it is doing; its engine is not needed any more."""
        was = self.state
        self._over(why)
        if self.engine is not None:
            self.engine.kill()
            self.engine.close()
        if was == RUNNING and not self.ctl.closed:
            self._end(OVER)

    def _end(self, state: int) -> None:
        self.state = state
        self.ctl.study_running = False
        self.ctl.study_finished.emit(state == READY)
        self._then()

    # ------------------------------------------------------------- giving
    def ask(self, what: str, args: tuple, on_result) -> None:
        """An ``element`` or some ``nodes`` in time, or an ``instant`` of everything; None if it is not there any more."""
        def failed(_error: Exception) -> bool:
            if self.state == READY:
                self.stop(self.ctl.tr("the others were lost. Solve again to have them."))
            on_result(None)
            return True

        self.ctl._run(self.ctl.record_exec, "", lambda: self.engine.call("record", what, *args), on_result, quiet=True,
                      on_error=failed)


def _texts(at: np.ndarray) -> list[str]:
    """With the decimals that tell each instant from the others."""
    steps = np.abs(np.diff(at))
    near = np.maximum(np.min(steps[steps > 1e-9], initial=1.0) / 100, 2e-7 * np.abs(at))       # (the monitors have 7 figures)
    digits = next((d for d in range(7) if np.all(np.abs(np.round(at, d) - at) <= near)), 7)
    return [f"{x:.{digits}f}" for x in at.tolist()]
