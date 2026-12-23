"""Entry point: ``python -m dssdraw [master.dss]``."""

from __future__ import annotations

import argparse
import multiprocessing
import sys
from pathlib import Path


def translate(app, folder: Path) -> None:
    """The windows are written in English; ``folder`` may have them in the language of this computer.  Only then are
    the buttons of Qt translated too: alone, they would be "Cancelar" and "Ajuda" in windows in English."""
    from PyQt6.QtCore import QLibraryInfo, QLocale, QTranslator

    of_qt = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
    for name, where in (("dssdraw", folder), ("qtbase", of_qt)):
        t = QTranslator(app)
        if not t.load(QLocale(), name, "_", str(where)):
            break
        app.installTranslator(t)


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()
    ap = argparse.ArgumentParser(prog="dssdraw", description="Graphical editor and visualizer for OpenDSS")
    ap.add_argument("master", nargs="?", help="OpenDSS master file to open")
    args = ap.parse_args(argv)

    from PyQt6.QtWidgets import QApplication

    from .ui import errors, theme
    from .ui.main_window import MainWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("dssdraw")
    app.setOrganizationName("dssdraw")
    errors.install()
    theme.apply(app)
    translate(app, Path(__file__).parent / "i18n")
    win = MainWindow()
    win.show()
    win.ctl.start()
    if args.master:
        win.ctl.open(args.master)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
