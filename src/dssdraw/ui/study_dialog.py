"""Study dialog: the native solution modes and their time settings."""

from __future__ import annotations

from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLineEdit,
                             QSpinBox)

from ..sim.studies import MODES, StudySpec


class StudyDialog(QDialog):
    def __init__(self, parent=None, spec: StudySpec | None = None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Run study"))
        spec = spec or StudySpec()
        form = QFormLayout(self)
        self.mode = QComboBox()
        self.mode.addItems(MODES)
        self.mode.setCurrentText(spec.mode)
        self.number = QSpinBox(minimum=0, maximum=10_000_000)
        self.number.setSpecialValueText(self.tr("(engine default)"))
        self.number.setValue(spec.number or 0)
        self.stepsize = QLineEdit(spec.stepsize or "", placeholderText="e.g. 1h, 15m, 1s")
        self.hour = QDoubleSpinBox(minimum=-1, maximum=876000, decimals=3)
        self.hour.setSpecialValueText(self.tr("(engine default)"))
        self.hour.setValue(spec.hour if spec.hour is not None else -1)
        self.loadmult = QDoubleSpinBox(minimum=0, maximum=100, decimals=4, singleStep=0.05)
        self.loadmult.setSpecialValueText(self.tr("(engine default)"))
        self.loadmult.setValue(spec.loadmult or 0)
        self.controlmode = QComboBox()
        self.controlmode.addItems(["", "Static", "Event", "Time", "Off"])
        self.controlmode.setCurrentText(spec.controlmode or "")
        form.addRow(self.tr("Mode"), self.mode)
        form.addRow(self.tr("Number of steps"), self.number)
        form.addRow(self.tr("Step size"), self.stepsize)
        form.addRow(self.tr("Start hour"), self.hour)
        form.addRow(self.tr("Load multiplier"), self.loadmult)
        form.addRow(self.tr("Control mode"), self.controlmode)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def spec(self) -> StudySpec:
        return StudySpec(
            mode=self.mode.currentText(),
            number=self.number.value() or None,
            stepsize=self.stepsize.text().strip() or None,
            hour=self.hour.value() if self.hour.value() >= 0 else None,
            loadmult=self.loadmult.value() or None,
            controlmode=self.controlmode.currentText() or None,
        )
