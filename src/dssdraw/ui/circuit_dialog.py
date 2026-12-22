"""The window of a new circuit, and the same one for the circuit that is open: the source,
the frequency and the voltage bases."""

from __future__ import annotations

import re

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QVBoxLayout, QWidget)

from ..project.circuit import CircuitInfo, CircuitSettings, bases_from_text, missing_bases
from ..project.tables import number

_NAME = re.compile(r"[A-Za-z0-9_-]+")


class CircuitDialog(QDialog):
    """``submitted`` when the button is clicked and the values make sense; whoever takes
    them calls :meth:`finish`.  ``info`` is None for a new circuit."""

    submitted = pyqtSignal()

    def __init__(self, info: CircuitInfo | None = None, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(self.tr("New circuit") if info is None else self.tr("Circuit settings"))
        self.info, self.new = info, info is None
        s = info.settings if info else CircuitSettings()
        form = QFormLayout()
        self.name = QLineEdit("circuit1")
        if self.new:
            form.addRow(self.tr("Name"), self.name)
        self.basekv, self.pu, self.angle = QLineEdit(s.basekv), QLineEdit(s.pu), QLineEdit(s.angle)
        self.mvasc3, self.mvasc1 = QLineEdit(s.mvasc3), QLineEdit(s.mvasc1)
        self.phases, self.frequency = QComboBox(), QComboBox(editable=True)
        self.phases.addItems(list(dict.fromkeys(["3", "1", s.phases])))
        self.phases.setCurrentText(s.phases)
        self.frequency.addItems(["60", "50"])
        self.frequency.setCurrentText(s.frequency)
        self.voltage_label = QLabel()
        form.addRow(self.tr("Phases of the source"), self.phases)
        form.addRow(self.voltage_label, self.basekv)
        form.addRow(self.tr("Voltage (pu)"), self.pu)
        form.addRow(self.tr("Angle (degrees)"), self.angle)
        form.addRow(self.tr("Three-phase short circuit (MVA)"), self.mvasc3)
        form.addRow(self.tr("Single-phase short circuit (MVA)"), self.mvasc1)
        form.addRow(self.tr("Frequency (Hz)"), self.frequency)

        self.bases = QLineEdit(" ".join(s.bases))
        self.suggest = QPushButton(self.tr("Suggest"))
        self.suggest.setAutoDefault(False)
        self.suggest.setToolTip(self.tr("Adds the voltages of the source and of the transformers that are missing"))
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.bases, 1)
        lay.addWidget(self.suggest)
        form.addRow(self.tr("Voltage bases (kV)"), row)
        self.note = QLabel(wordWrap=True)
        self.note.setMinimumWidth(380)
        self.error = QLabel(wordWrap=True)
        self.error.setStyleSheet("color: #d62828")
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        if self.new:
            self.ok.setText(self.tr("Create..."))
        self.buttons.accepted.connect(self._submit)
        self.buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.note)
        lay.addWidget(self.error)
        lay.addStretch(1)
        lay.addWidget(self.buttons)

        self._own_bases = bool(s.bases)                    # the user, or the script, gave them
        self.suggest.clicked.connect(self._suggest)
        self.bases.textEdited.connect(self._on_bases)
        for w in (self.name, self.basekv, self.pu, self.angle, self.mvasc3, self.mvasc1):
            w.textChanged.connect(self._check)
        for c in (self.phases, self.frequency):
            c.currentTextChanged.connect(self._check)
        self._check()

    # ------------------------------------------------------------- values
    def _levels(self) -> list[tuple[str, float]]:
        """The voltage levels of the circuit, with the source as it is in the window."""
        kv = number(self.basekv.text())
        source = float(kv) * (3 ** 0.5 if self.phases.currentText() == "1" else 1.0) if kv else 0.0
        rest = [x for x in self.info.levels if x[0].lower() != "vsource.source"] if self.info else []
        return ([(self.tr("the source"), float("%.4g" % source))] if source > 0 else []) + rest

    def values(self) -> CircuitSettings | None:
        """What is in the window; None (and the reason in ``error``) if it makes no sense."""
        out, wrong = {}, ""
        for key, w, label in (("basekv", self.basekv, self.voltage_label.text()), ("pu", self.pu, self.tr("Voltage (pu)")),
                              ("angle", self.angle, self.tr("Angle (degrees)")),
                              ("mvasc3", self.mvasc3, self.tr("Three-phase short circuit (MVA)")),
                              ("mvasc1", self.mvasc1, self.tr("Single-phase short circuit (MVA)")),
                              ("frequency", self.frequency, self.tr("Frequency (Hz)"))):
            v = number(w.currentText() if isinstance(w, QComboBox) else w.text())
            if v is None or (key != "angle" and float(v) <= 0):
                wrong = wrong or (self.tr("%s: type a number") if v is None else self.tr("%s: it must be above zero")) % label
            out[key] = v
        bases = bases_from_text(self.bases.text())
        if bases is None:
            wrong = wrong or self.tr("Voltage bases (kV): type numbers separated by spaces, such as 13.8 0.38")
        if self.new and not _NAME.fullmatch(self.name.text().strip()):
            wrong = wrong or self.tr("Name: letters, digits, _ and - only")
        self.error.setText(wrong)
        self.error.setVisible(bool(wrong))
        return None if wrong else CircuitSettings(**out, phases=self.phases.currentText(), bases=bases)

    # ------------------------------------------------------------ actions
    def _on_bases(self, _text: str) -> None:
        self._own_bases = True
        self._check()

    def _suggest(self) -> None:
        bases = bases_from_text(self.bases.text()) or []
        self._own_bases = True
        self._set_bases(bases + ["%g" % kv for _who, kv in missing_bases(self._levels(), [float(b) for b in bases])])
        self._check()

    def _set_bases(self, bases: list[str]) -> None:
        self.bases.setText(" ".join(sorted(bases, key=float, reverse=True)))

    def _check(self, *_a) -> None:
        self.voltage_label.setText(self.tr("Voltage (kV, phase to ground)") if self.phases.currentText() == "1" else
                                   self.tr("Voltage (kV, line to line)"))
        levels = self._levels()
        if not self._own_bases:                            # they follow the voltages of the circuit
            self._set_bases(["%g" % kv for _who, kv in levels])
        bases = bases_from_text(self.bases.text())
        missing = missing_bases(levels, [float(b) for b in bases or []])
        self.suggest.setEnabled(bool(missing) and bases is not None)
        text = self.tr("One line-to-line voltage for each level of the circuit. OpenDSS needs them to give voltages in pu.")
        if bases:
            text += self.tr(" Now: %s kV.") % ", ".join(bases)
        if missing and bases is not None:
            text += "\n" + self.tr("Missing: %s.") % ", ".join(f"{kv:g} kV ({who})" for who, kv in missing[:6])
        self.note.setText(text)
        self.ok.setEnabled(self.values() is not None)

    def _submit(self) -> None:
        if self.values() is not None:
            self.submitted.emit()

    def finish(self, taken: bool, error: str = "") -> None:
        """The answer to ``submitted``: close, or stay with the reason."""
        if taken:
            self.accept()
        else:
            self.error.setText(error)
            self.error.setVisible(True)
