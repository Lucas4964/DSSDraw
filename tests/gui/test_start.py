"""What the command ``dssdraw`` prepares before its window opens."""

from __future__ import annotations

from PyQt6.QtCore import QLocale, QTranslator
from PyQt6.QtWidgets import QDialogButtonBox

from dssdraw.__main__ import translate


def test_the_buttons_are_in_the_language_of_the_windows(qapp, tmp_path):
    kinds, before = QDialogButtonBox.StandardButton, QLocale()

    def texts() -> list[str]:
        box = QDialogButtonBox(kinds.Cancel | kinds.Help)
        return sorted(b.text().replace("&", "") for b in box.buttons())

    QLocale.setDefault(QLocale(QLocale.Language.Portuguese, QLocale.Country.Brazil))
    try:
        translate(qapp, tmp_path)                                         # the windows are only in English
        assert texts() == ["Cancel", "Help"]
        (tmp_path / "dssdraw_pt.qm").write_bytes(bytes.fromhex("3cb86418caef9c95cd211cbf60a1bddd"))       # (with no text yet)
        translate(qapp, tmp_path)
        assert texts() == ["Ajuda", "Cancelar"]
    finally:
        for t in qapp.findChildren(QTranslator):
            qapp.removeTranslator(t)
            t.deleteLater()
        QLocale.setDefault(before)
