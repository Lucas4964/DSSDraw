"""Entry point: ``python -m dssdraw [master.dss]``."""

from __future__ import annotations

import argparse
import multiprocessing
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()
    ap = argparse.ArgumentParser(prog="dssdraw", description="Graphical editor and visualizer for OpenDSS")
    ap.add_argument("master", nargs="?", help="OpenDSS master file to open")
    args = ap.parse_args(argv)

    from PyQt6.QtCore import QLibraryInfo, QLocale, QTranslator
    from PyQt6.QtWidgets import QApplication

    from .ui import errors, theme
    from .ui.main_window import MainWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("dssdraw")
    app.setOrganizationName("dssdraw")
    errors.install()
    theme.apply(app)
    # i18n: the UI is written in English; translations are loaded if present.
    translators = []
    for folder, name in ((QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath), "qtbase"),
                         (str(Path(__file__).parent / "i18n"), "dssdraw")):
        t = QTranslator()
        if t.load(QLocale(), name, "_", folder):
            app.installTranslator(t)
            translators.append(t)
    win = MainWindow()
    win.show()
    win.ctl.start()
    if args.master:
        win.ctl.open(args.master)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
