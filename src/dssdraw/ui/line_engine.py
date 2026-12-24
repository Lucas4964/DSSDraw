"""The OpenDSS that calculates the matrices of an arrangement of cables while it is being typed.

It never sees the circuit.  A calculation takes about a millisecond, and the ones that something newer replaced are not
made.  The engine starts with the first one, and ends with the window.
"""

from __future__ import annotations

from ..engine.client import EngineCrashed
from ..project.arrangement import Matrices, matrices


class LineEngine:
    def __init__(self, ctl):
        self.ctl, self.engine, self.closed = ctl, None, False
        self._waiting: list[tuple] = []                    # cases, then, newest
        self._busy = False
        ctl.line_engine = self

    def ask(self, cases: list[list[str]], then, newest: bool = False) -> None:
        """``then(answers)``: for each case (see ``arrangement.commands``) its matrices, or a text that says why there
        are none.  ``newest``: it replaces the others of this kind that still wait."""
        self._waiting = [w for w in self._waiting if not (newest and w[2])] + [(cases, then, newest)]
        self._go_on()

    def _go_on(self) -> None:
        if self._busy or self.closed or not self._waiting:
            return
        self._busy = True
        cases, then, _newest = self._waiting.pop(0)

        def answer(got: list) -> None:
            if not self.closed:
                then(got)

        def failed(error: Exception) -> bool:
            if not self.closed:
                then([self.ctl.tr("OpenDSS did not calculate them: %s") % error] * len(cases))
            return True

        def end() -> None:
            self._busy = False
            self._go_on()

        self.ctl._run(self.ctl.line_exec, "", lambda: self._calculate(cases), answer, quiet=True, on_end=end, on_error=failed)

    def _calculate(self, cases: list[list[str]], again: bool = True) -> list[Matrices | str]:
        """(On a thread of its own.)"""
        if self.engine is None or not self.engine.alive:
            self.engine = self.ctl.engines.acquire("lines")
        if self.closed:                                    # meanwhile, and there was no engine to stop
            self.engine.close()
            raise RuntimeError("closed")
        out = []
        try:
            for lines in cases:
                try:
                    out.append(matrices(self.engine.call("commands", lines, True)))
                except ValueError as e:
                    out.append(str(e))
        except EngineCrashed:                              # once more with another one: it may be these cables, or not
            if self.closed or not again:
                raise
            return self._calculate(cases, again=False)
        return out

    def close(self) -> None:
        self.closed = True
        self._waiting.clear()
        if self.engine is not None:
            self.engine.kill()
            self.engine.close()
