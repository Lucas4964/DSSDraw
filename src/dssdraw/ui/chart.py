"""The charts of the results window."""

from __future__ import annotations

import math
import warnings

import matplotlib
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

from ..results.quantities import TOTAL, Sheet
from . import theme

matplotlib.rcParams.update({                              # the letters and the thin lines of the windows
    "font.family": [theme.FONT, "sans-serif"], "font.size": 8, "lines.linewidth": 1.0, "legend.frameon": False,
    "axes.edgecolor": theme.FIELD, "axes.linewidth": 0.8, "axes.grid": True, "axes.axisbelow": True,
    "grid.color": theme.FACE, "grid.linewidth": 0.8, "xtick.color": theme.FIELD, "ytick.color": theme.FIELD,
    "xtick.labelcolor": theme.TEXT, "ytick.labelcolor": theme.TEXT})
warnings.filterwarnings("ignore", "Tight layout not applied")              # (a window that is almost closed)
INK = "#1a1a1a"                                            # of a total, or of the first of the columns without a phase
OTHERS = (INK, "#0072b2", "#d55e00", "#009e73", "#cc79a7", "#e69f00", "#56b4e9")
STEPS, TURNS = (1, 2, 2.5, 5, 10), (10, 15, 30, 45, 60, 90)                 # of the scales, and of those of wide angles


class Chart(FigureCanvasQTAgg):
    def __init__(self):
        self.fig = Figure(figsize=(5, 3), tight_layout=True)
        super().__init__(self.fig)
        self.ax = self.fig.add_subplot(111)

    def reset(self):
        self.fig.clear()
        self.ax = self.fig.add_subplot(111)
        return self.ax

    def tell(self, text: str) -> None:
        """There is no curve: say why, in the middle of an empty page."""
        self.ax.set_axis_off()
        self.ax.text(0.5, 0.5, text, ha="center", va="center", transform=self.ax.transAxes)


class Curves(Chart):
    """The columns of a table along the instants.  The angles are in a second chart, below, with the same instants:
    two scales in only one would say that a curve is over another when it is not."""

    _what: tuple = ()                                          # shown now

    def show_sheet(self, sheet: Sheet, at: np.ndarray, title: str, angle: str, instants: str, spectrum: bool) -> None:
        """``title``, ``angle``, ``instants``: of the axes.  ``spectrum``: each instant is a frequency."""
        self._what = sheet, at, title, angle, instants, spectrum
        self._room = beside, steps = self._fits()
        self.fig.clear()
        n = len(sheet.titles) - sheet.angles
        if not sheet.angles:
            axes = [self.fig.add_subplot()]
        elif beside:
            axes = self.fig.subplots(1, 2, sharex=True)
        else:
            axes = self.fig.subplots(2, 1, sharex=True, height_ratios=(3, 2))
        self.ax, bar = axes[0], 0.7 * float(np.min(np.diff(at))) / max(n, 1)
        for part, (ax, said) in enumerate(zip(axes, (title, angle))):
            y = sheet.data[:, part * n:(part + 1) * n]
            for k in range(n):
                place = sheet.places[k]
                look = dict(color=INK if place == TOTAL else theme.PHASES.get(place, OTHERS[k % len(OTHERS)]), label=sheet.titles[k])
                if not spectrum:
                    ax.plot(*_whole(at, y[:, k], part == 1), lw=1.1, clip_on=False, zorder=3, **look)      # (also over the frame)
                elif part:
                    ax.plot(at + (k - (n - 1) / 2) * bar, y[:, k], "o", ms=3.5, clip_on=False, zorder=3, **look)
                else:
                    ax.bar(at + (k - (n - 1) / 2) * bar, y[:, k], bar, **look)
            _scale(ax, y, sheet.decimals[part * n], steps[part], part == 1, spectrum and part == 0)
            ax.set_ylabel(said)
        margin = at[0] if spectrum else 0
        axes[-1].set_xlim(at[0] - margin, at[-1] + margin)
        if spectrum and len(at) < 16:
            axes[-1].set_xticks(at)
        else:
            axes[-1].xaxis.set_major_locator(MaxNLocator(8, steps=(1, 2, 4, 5, 10)))
        for ax in axes if beside else axes[-1:]:
            ax.set_xlabel(instants)
        self.ax.legend(loc="lower left", bbox_to_anchor=(0, 1), ncols=min(n, 6), borderaxespad=0.2, handlelength=1.6,
                       columnspacing=1.4, handletextpad=0.5)
        self.draw_idle()

    def _fits(self) -> tuple[bool, tuple[int, int]]:
        """Are the two charts side by side, because the window is too low; and how many steps each scale has room for."""
        w, h, two = self.width(), self.height(), bool(self._what[0].angles)
        beside = two and h < 230 and w > 2 * h
        high = (0.6 * (h - 75), 0.4 * (h - 75)) if two and not beside else (h - 55, h - 55)
        return beside, tuple(min(max(int(x / 14), 1), 5) for x in high)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._what and self._fits() != self._room:
            self.show_sheet(*self._what)


def _whole(at: np.ndarray, y: np.ndarray, angle: bool) -> tuple[np.ndarray, np.ndarray]:
    """A curve.  An angle that goes from 180° to -180° has not crossed all those between them."""
    jumps = np.flatnonzero(np.abs(np.diff(y)) > 180) + 1 if angle else []
    return np.insert(at, jumps, np.nan), np.insert(y, jumps, np.nan)


def _scale(ax, y: np.ndarray, decimals: int, steps: int, angle: bool, from_zero: bool) -> None:
    """From a round number to another, with few lines.  What looks constant in the table, with its decimals, looks
    constant here too: a wide scale would show how the solution was rounded."""
    y = y[np.isfinite(y)]
    low, high = (float(y.min()), float(y.max())) if len(y) else (0.0, 0.0)
    if from_zero:
        low, high = min(low, 0.0), max(high, 0.0)
    least = 10.0 ** (1 - decimals) if decimals else 2.0 if high == low else 1.0             # (whole numbers: 1 is a step)
    if high - low < least:
        low = 0.0 if from_zero else (low + high - least) / 2
        high = low + least
    if angle and high - low > 30:                              # (from -180 to 180, and no more)
        turn = next((x for x in TURNS if math.ceil(high / x) - math.floor(low / x) <= steps), 180)
        ticks = np.arange(math.floor(low / turn), math.ceil(high / turn) + 1) * turn
    else:
        ticks = MaxNLocator(steps, steps=STEPS, integer=not decimals).tick_values(low, high)
    ax.set_yticks(ticks)
    ax.set_ylim(ticks[0], ticks[-1])
    ax.ticklabel_format(style="plain", useOffset=False)
