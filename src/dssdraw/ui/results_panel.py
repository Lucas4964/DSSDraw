"""The results window: tables and charts of what OpenDSS calculated (no calculation here
beyond re-arranging and labelled ratios such as I2/I1)."""

from __future__ import annotations

import re

import matplotlib
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QDialogButtonBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                             QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from . import help, theme

matplotlib.rcParams.update({                              # the letters and the thin lines of the windows
    "font.family": [theme.FONT, "sans-serif"], "font.size": 8, "lines.linewidth": 1.0, "legend.frameon": False,
    "axes.edgecolor": theme.FIELD, "axes.linewidth": 0.8, "axes.grid": True, "grid.color": theme.FACE, "grid.linewidth": 0.8,
    "xtick.color": theme.FIELD, "ytick.color": theme.FIELD, "xtick.labelcolor": theme.TEXT, "ytick.labelcolor": theme.TEXT})


def _table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(theme.ROW)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.horizontalHeader().setHighlightSections(False)
    t.horizontalHeader().setStretchLastSection(True)
    t.sortByColumn(0, Qt.SortOrder.AscendingOrder)         # (Qt would begin from the last name)
    t.setSortingEnabled(True)
    return t


class _Name(QTableWidgetItem):
    """Text cell that sorts bus_2 before bus_10."""

    def __init__(self, text: str):
        super().__init__(text)
        self.key = [(0, int(x), "") if x.isdecimal() else (1, 0, x) for x in re.split(r"(\d+)", text.lower()) if x]

    def __lt__(self, other):
        return self.key < getattr(other, "key", [])


class _Num(QTableWidgetItem):
    """Numeric cell that sorts by value."""

    def __init__(self, value: float, fmt: str = "{:.4g}"):
        super().__init__("" if value is None or (isinstance(value, float) and np.isnan(value)) else fmt.format(value))
        self.v = -np.inf if value is None or (isinstance(value, float) and np.isnan(value)) else float(value)
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other):
        return self.v < getattr(other, "v", -np.inf)


def _fill(t: QTableWidget, rows: list[list]) -> None:
    t.setSortingEnabled(False)
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            t.setItem(r, c, v if isinstance(v, QTableWidgetItem) else _Name(str(v)))
    t.setSortingEnabled(True)
    t.resizeColumnsToContents()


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


class ResultsPanel(QWidget):
    close_requested = pyqtSignal()                            # its OK

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tabs = QTabWidget()
        kinds = QDialogButtonBox.StandardButton
        self.buttons = QDialogButtonBox(kinds.Ok | kinds.Help)
        self.buttons.accepted.connect(self.close_requested)
        self.buttons.helpRequested.connect(lambda: help.show_topic("results", self))
        out = QVBoxLayout(self)
        out.setSpacing(8)
        out.addWidget(self.tabs, 1)
        out.addWidget(self.buttons)
        self.set_floating(True)
        # Summary
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 4, 4)
        self.summary = QLabel(self.tr("No results. Solve the circuit (F2)."))
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.table = _table([self.tr("Bus"), self.tr("Min V (pu)"), self.tr("Max V (pu)"), self.tr("VUF % (derived)")])
        lay.addWidget(self.summary)
        lay.addWidget(self.table, 1)
        self.tabs.addTab(w, self.tr("Summary"))
        # Elements
        self.elements = _table([self.tr("Element"), "P (kW)", "Q (kvar)", self.tr("Losses (kW)"), "|I| max (A)",
                                self.tr("Loading (%)"), "I2/I1 % (derived)"])
        self.tabs.addTab(self.elements, self.tr("Elements"))
        # Meters
        self.meters = _table([self.tr("Register")])
        self.tabs.addTab(self.meters, self.tr("Meters"))
        # Monitors
        w = self.monitor_page = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(4, 4, 4, 4)
        left = QVBoxLayout()
        left.setSpacing(4)
        self.monitor = QComboBox()
        self.channels = QListWidget()
        left.addWidget(self.monitor)
        left.addWidget(self.channels, 1)
        self.monitor_chart = Chart()
        lay.addLayout(left, 1)
        lay.addWidget(self.monitor_chart, 3)
        self.monitor.currentTextChanged.connect(self._fill_channels)
        self.channels.itemChanged.connect(lambda _i: self._plot_monitor())
        self.tabs.addTab(w, self.tr("Monitors"))
        # Profile
        self.profile_chart = Chart()
        self.tabs.addTab(self.profile_chart, self.tr("Profile"))
        # Faults
        self.faults = _table([self.tr("Bus"), self.tr("Max Isc (A)"), self.tr("Node currents (A)")])
        self.tabs.addTab(self.faults, self.tr("Faults"))
        self._monitors: dict = {}

    def set_floating(self, floating: bool) -> None:
        """Docked, it has no buttons of its own."""
        self.buttons.setVisible(floating)
        self.layout().setContentsMargins(*((8, 5, 8, 8) if floating else (0, 2, 0, 0)))

    def turn_to(self, plot: bool) -> None:
        """The curves (of the monitors, or else the voltage profile), or the tables."""
        curves = [self.monitor_page, self.profile_chart]
        if plot:
            self.tabs.setCurrentWidget(curves[0 if any(len(m["hours"]) for m in self._monitors.values()) else 1])
        elif self.tabs.currentWidget() in curves:
            self.tabs.setCurrentIndex(0)

    # ---------------------------------------------------------------- fill
    def show_results(self, res: dict, model, vmin: np.ndarray, vmax: np.ndarray, vuf: np.ndarray | None = None) -> None:
        p, q = (res["total_power"].tolist() + [0, 0])[:2]
        lw, lq = (res["losses"].tolist() + [0, 0])[:2]
        lim = res["limits"]
        title = res["study"].label if res.get("study") else res["mode"]
        self.summary.setText(
            f"{title}: {'converged' if res['converged'] else 'NOT converged'} ({res['iterations']} iterations) | "
            f"Source power {-p:,.1f} kW, {-q:,.1f} kvar | Losses {lw / 1000:,.1f} kW, {lq / 1000:,.1f} kvar | "
            f"engine limits {lim['norm_min']:.3f}-{lim['norm_max']:.3f} pu (emergency "
            f"{lim['emerg_min']:.3f}-{lim['emerg_max']:.3f})")
        if res.get("no_base"):
            self.summary.setText(self.summary.text() + "\n" + self.tr("%d buses have no voltage base: their voltage "
                                                                      "in pu is unknown") % len(res["no_base"]))
        unknown = {b.lower() for b in res.get("no_base", ())}
        order = np.argsort(np.where(np.isnan(vmin), np.inf, vmin))[:1000]
        _fill(self.table, [[model.bus_names[j], _Num(vmin[j], "{:.5f}"), _Num(vmax[j], "{:.5f}"),
                            _Num(vuf[j] if vuf is not None else np.nan, "{:.3f}")] for j in order.tolist()])
        el = res.get("elements")
        if el and "names" in el:
            with np.errstate(divide="ignore", invalid="ignore"):
                loading = np.where(el["normamps"] > 0, 100.0 * el["imax"] / el["normamps"], np.nan)
                i21 = 100.0 * el["i2"] / el["i1"]
            _fill(self.elements, [[n, _Num(el["p1"][k]), _Num(el["q1"][k]), _Num(el["loss_kw"][k]),
                                   _Num(el["imax"][k]), _Num(loading[k], "{:.1f}"), _Num(i21[k], "{:.2f}")]
                                  for k, n in enumerate(el["names"])])
        mt = res.get("meters")
        if mt and mt.get("meters"):
            names = list(mt["meters"])
            self.meters.setColumnCount(1 + len(names))
            self.meters.setHorizontalHeaderLabels([self.tr("Register")] + names)
            _fill(self.meters, [[reg] + [_Num(mt["meters"][m][k]) for m in names]
                                for k, reg in enumerate(mt["register_names"])])
        self._monitors = res.get("monitors") or {}
        self.monitor.blockSignals(True)
        self.monitor.clear()
        self.monitor.addItems(sorted(self._monitors))
        self.monitor.blockSignals(False)
        self._fill_channels(self.monitor.currentText())
        self._plot_profile(res.get("profile"), lim, unknown)
        flt = res.get("faults")
        if flt and "names" in flt:
            _fill(self.faults, [[b, _Num(max(i) if i else np.nan, "{:,.0f}"), ", ".join(f"{x:,.0f}" for x in i)]
                                for b, i in zip(flt["names"], flt["isc"])])

    def _fill_channels(self, name: str) -> None:
        self.channels.blockSignals(True)
        self.channels.clear()
        mon = self._monitors.get(name)
        if mon:
            for k, h in enumerate(mon["header"][:len(mon["channels"])]):
                it = QListWidgetItem(h.strip())
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if k == 0 else Qt.CheckState.Unchecked)
                self.channels.addItem(it)
        self.channels.blockSignals(False)
        self._plot_monitor()

    def _plot_monitor(self) -> None:
        ax = self.monitor_chart.reset()
        mon = self._monitors.get(self.monitor.currentText())
        if mon and len(mon["hours"]):
            for k in range(self.channels.count()):
                if self.channels.item(k).checkState() == Qt.CheckState.Checked and k < len(mon["channels"]):
                    ax.plot(mon["hours"], mon["channels"][k], label=self.channels.item(k).text())
            ax.set_xlabel(self.tr("hour"))
            if ax.lines:
                ax.legend()
        else:
            self.monitor_chart.tell(self.tr("No curves: they need a Monitor in the circuit,\n"
                                            "and a mode with steps in time, such as Daily"))
        self.monitor_chart.draw_idle()

    def _plot_profile(self, prof: dict | None, lim: dict, unknown: set[str] = frozenset()) -> None:
        ax = self.profile_chart.reset()
        if prof and "error" not in prof:
            any_data = False
            for ph, d in prof.items():
                dist, v = np.asarray(d["dist"]), np.asarray(d["vpu"])
                if unknown and len(v) == len(d["names"]):              # these are in volts
                    v = np.where([n.rpartition(".")[0].lower() in unknown for n in d["names"]], np.nan, v)
                if len(dist) and len(v) == len(dist) and np.any(dist > 0):
                    ax.plot(dist, v, ".", ms=3, color=theme.PHASES.get(ph), label=self.tr("phase %s") % "ABC"[ph - 1])
                    any_data = True
            if any_data:
                for y in (lim["norm_min"], lim["norm_max"]):
                    ax.axhline(y, ls="--", lw=0.8, color=theme.FIELD)
                ax.set_xlabel(self.tr("distance from the EnergyMeter"))
                ax.set_ylabel("V (pu)")
                ax.legend()
        if not ax.lines:
            self.profile_chart.tell(self.tr("The voltage profile needs an EnergyMeter: the distances are measured from it"))
        self.profile_chart.draw_idle()
