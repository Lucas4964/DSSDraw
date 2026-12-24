"""The list of names that is searched while one types."""

from __future__ import annotations

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from dssdraw.ui.search_box import SearchBox, matching

K = Qt.Key
NAMES = ["4/0_CA_NEXANS", "336_CA_NEXANS", "336_CAA_NEXANS", "336_CA_PRYSMIAN", "1336_CA_NEXANS", "N"]


def test_pieces_in_any_order():
    assert matching(NAMES, "336 nex") == ["336_CA_NEXANS", "336_CAA_NEXANS", "1336_CA_NEXANS"]
    assert matching(NAMES, " NEX  caa") == ["336_CAA_NEXANS"]
    assert matching(NAMES, "4/0") == ["4/0_CA_NEXANS"]
    assert matching(NAMES, "n") == ["N", *NAMES[:-1]]                       # the one that is the text goes first
    assert matching(NAMES, "") == NAMES and matching(NAMES, "xlpe") == []


@pytest.fixture
def box(qtbot):
    w = QWidget()
    lay = QVBoxLayout(w)
    b = SearchBox()
    b.addItems(NAMES)
    b.set_text("4/0_CA_NEXANS")
    lay.addWidget(b)
    lay.addWidget(QLineEdit())
    qtbot.addWidget(w)
    w.resize(260, 120)
    w.show()
    qtbot.waitActive(w)
    b.setFocus()
    b.got = []
    b.chosen.connect(b.got.append)
    yield b                                                                # (and the window lives until then)


def _listed(b: SearchBox) -> list[str]:
    m = b.list.model()
    return [m.index(r, 0).data() for r in range(m.rowCount())] if b.list.isVisible() else []


def _type(b: SearchBox, text: str) -> None:
    b.lineEdit().selectAll()
    QTest.keyClicks(QApplication.activePopupWidget() or b, text)


def _key(b: SearchBox, key) -> None:
    QTest.keyClick(QApplication.activePopupWidget() or b, key)


def test_type_and_enter(box):
    _type(box, "336 nex")
    assert _listed(box) == ["336_CA_NEXANS", "336_CAA_NEXANS", "1336_CA_NEXANS"]
    assert box.currentText() == "336 nex" and box.list.currentIndex().data() == "336_CA_NEXANS"
    _key(box, K.Key_Down)
    assert box.list.currentIndex().data() == "336_CAA_NEXANS" and box.currentText() == "336 nex"      # it is not taken yet
    _key(box, K.Key_Return)
    assert box.currentText() == "336_CAA_NEXANS" and box.got == ["336_CAA_NEXANS"] and not box.list.isVisible()


def test_the_letters_go_on_in_the_field(box):
    _type(box, "336")
    assert len(_listed(box)) == 4
    _key(box, K.Key_Backspace)
    QTest.keyClicks(QApplication.activePopupWidget(), "6 pry")
    assert box.currentText() == "336 pry" and _listed(box) == ["336_CA_PRYSMIAN"]


def test_escape_keeps_what_was_typed(box):
    _type(box, "336")
    _key(box, K.Key_Escape)
    assert not box.list.isVisible() and box.currentText() == "336" and box.got == []


def test_tab_takes_it_and_goes_on(box):
    _type(box, "pry")
    _key(box, K.Key_Tab)
    assert box.currentText() == "336_CA_PRYSMIAN" and not box.list.isVisible()
    assert isinstance(QApplication.focusWidget(), QLineEdit) and not box.hasFocus()


def test_nothing_matches(box):
    _type(box, "xlpe")
    assert not box.list.isVisible() and box.currentText() == "xlpe"
    _key(box, K.Key_Return)
    assert box.currentText() == "xlpe" and box.got == []


def test_the_arrow_shows_all_of_them(qtbot, box):
    QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(box.width() - 6, box.height() // 2))
    assert _listed(box) == NAMES and box.list.currentIndex().data() == "4/0_CA_NEXANS"
    assert box.list.width() >= box.width() and box.list.sizeHintForColumn(0) < box.list.viewport().width()
    at = box.list.visualRect(box.list.model().index(3, 0)).center()
    QTest.mouseClick(box.list.viewport(), Qt.MouseButton.LeftButton, pos=at)
    assert box.got == ["336_CA_PRYSMIAN"] and box.currentText() == "336_CA_PRYSMIAN" and not box.list.isVisible()


def test_the_keys_of_the_list_and_the_wheel(box):
    """Qt would change the name without showing the list."""
    _key(box, K.Key_Down)
    assert _listed(box) == NAMES and box.currentText() == "4/0_CA_NEXANS" and box.got == []
    _key(box, K.Key_Escape)
    at = QPointF(20, 10)
    QApplication.sendEvent(box, QWheelEvent(at, box.mapToGlobal(at), QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
                                            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    assert box.currentText() == "4/0_CA_NEXANS"


def test_other_names(box):
    box.set_names(["A", "b"])
    assert box.currentText() == "4/0_CA_NEXANS" and box.names() == ["A", "b"]        # what is written stays
    box.set_text("B")
    assert box.currentText() == "b" and box.currentIndex() == 1


def test_free_text(qtbot, box):
    """A name of one's own: Enter does not take one from the list, unless the arrows went to it."""
    box.free = True
    box.lineEdit().selectAll()
    for ch in "336":
        QTest.keyClicks(QApplication.activePopupWidget() or box, ch)
    assert _listed(box)[0] == "336_CA_NEXANS" and box.list.currentIndex().data() is None
    QTest.keyClick(QApplication.activePopupWidget(), K.Key_Return)
    assert box.currentText() == "336" and box.got == [] and not box.list.isVisible()
    QTest.keyClicks(box, "_")
    QTest.keyClick(QApplication.activePopupWidget(), K.Key_Down)
    QTest.keyClick(QApplication.activePopupWidget(), K.Key_Return)
    assert box.got == ["336_CA_NEXANS"]


def test_the_list_goes_with_its_box(qtbot, box):
    """It is a window of its own, and a table makes a box each time a cell is edited."""
    one = SearchBox(box.parentWidget())
    popup = one.list
    one.deleteLater()
    qtbot.waitUntil(lambda: sip.isdeleted(one) and sip.isdeleted(popup), timeout=5000)
