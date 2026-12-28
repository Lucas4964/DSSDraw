"""Help > Keys and mouse, and the Help button of the windows."""

from __future__ import annotations

from PyQt6.QtCore import QCoreApplication, Qt
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QHeaderView, QTableWidget, QTableWidgetItem, QTextBrowser,
                             QVBoxLayout, QWidget)

from ..schema.model import ClassInfo
from . import theme


def _topic(name: str) -> tuple[str, list[str]]:
    """The title and the paragraphs of the help of a window."""
    def tr(text: str) -> str:
        return QCoreApplication.translate("Help", text)

    return {
        "component": (tr("Component"), [
            tr("This window shows what is selected: click an element or a bus on the drawing, and it follows."),
            tr("The white cells take values. Enter goes to the next one. A cell that is left empty takes the property out of the "
               "script, and OpenDSS goes on with its default."),
            tr("OK puts them all in the circuit, in one step of Undo. Cancel, Esc or the X give them up."),
            tr("Name takes another name for the element. Every place of the script that has the old one changes with it. "
               "The circuit has to stay the same: if it would not, nothing changes and the window says why."),
            tr("Attributes has the main properties of the class, and those the script sets. All properties has every "
               "one that OpenDSS knows, with its default."),
            tr("With several elements selected, the window shows what those of a class have in common. "
               "What you type goes to all of them."),
        ]),
        "line": (tr("Line"), [
            tr("Geometry and Cable make the LineCode of the line. Its phases choose the places of the geometry, and all of them "
               "have the same cable. Neutral is for another cable in the neutral. The name of the LineCode waits in blue, and OK "
               "puts it in the circuit."),
            tr("It takes the place of the impedance that the line has of its own, and of its current, if the cable has one: "
               "OpenDSS would go on with them. If you choose another linecode in the list of the properties, that one counts."),
            tr("With several lines selected, each one gets the LineCode of its own phases. Where they are not alike, the box says "
               "(several): leave it, and each line keeps the one that it has. A click on Lines in the side bar, tab Selection, "
               "shows the same boxes, for the next lines that you draw."),
            tr("If the phases of the line change, the LineCode changes with them. The list of linecode only has the ones for as many "
               "conductors as the line, and those of r1, x1, r0 and x0, which are for any number."),
            tr("The geometries are in Tools > Line geometries. For another cable in each phase, or another soil, use "
               "Tools > Line code from cables."),
        ]),
        "node": (tr("Node"), [
            tr("A bus, the voltage of each of its nodes, and what is connected to it."),
            tr("Name takes another name for the bus, in every place of the script that has the old one. To connect "
               "one element to another bus, change BUS in the window of that element."),
            tr("Nodes 1, 2 and 3 are the phases A, B and C, and 4 is usually the neutral. Node 0 is the ground."),
            tr("The voltages come from the last calculation (F2). Those in pu need the voltage bases of the circuit: "
               "OpenDSS > Voltage bases."),
            tr("A double click on an element opens it."),
        ]),
        "connection": (tr("Connection"), [
            tr("The bus of each terminal, and which of its phases are used: A, B and C are the nodes 1, 2 and 3, "
               "and N, the neutral conductor, is the node 4."),
            tr("Nodes has the same choice as OpenDSS writes it. It also takes what the boxes cannot say, such as "
               "another order (2.3.1) or the ground (0)."),
            tr("The number of phases follows the boxes, and can also be typed."),
            tr("A line made of a geometry and a cable gets their LineCode on its new phases. Another LineCode is for a number of "
               "conductors, unless r1, x1, r0 and x0 give it: if the line has another number now, choose one that serves in Line "
               "code. With none, the line has the impedance that OpenDSS gives to any line."),
            tr("kV is the one of OpenDSS: between lines with two or three phases, and from phase to ground with one, "
               "unless it is connected in delta."),
        ]),
        "circuit": (tr("Circuit settings"), [
            tr("The source is the equivalent of the network that feeds the circuit: its voltage and its short-circuit powers."),
            tr("The voltage bases are the nominal voltages between lines, one for each level of the circuit. OpenDSS needs "
               "them to give voltages in pu. Suggest adds those of the source and of the transformers."),
            tr("OpenDSS > Voltage bases has the same ones in a table, with the color of each one."),
        ]),
        "bases": (tr("Voltage bases"), [
            tr("The voltage bases are the nominal voltages between lines, one for each level of the circuit, such as 13.8 and "
               "0.38. OpenDSS divides the voltage of a bus by the nearest one to give it in pu. If the right one is not "
               "there, the voltage in pu is wrong, and the one in kV is still right."),
            tr("Add makes a new row: type the voltage and press Enter. A decimal comma is fine. Delete, or the key Del, takes "
               "the row away. Add missing adds the voltages of the source and of the transformers that are not there."),
            tr("Click the square to choose the color of a base. It is the same in every circuit that you open, and stays also "
               "if the base is deleted. A base without a color of its own has the one of its level: View > Options, "
               "Voltage colors."),
            tr("The drawing shows these colors with View > Color > Voltage level."),
            tr("OK puts the bases in the circuit, in one step of Undo. Then solve it again (F2)."),
        ]),
        "cables": (tr("Import cables"), [
            tr("The cables of a CSV file, which any circuit can use. Excel saves one with Save As, CSV. The program "
               "remembers the file."),
            tr("The first line names the columns: name, and the properties of WireData, such as Rac, Runits, GMRac, "
               "GMRunits, diam, radunits and normamps. A column that OpenDSS does not have, such as type, is only shown."),
            tr("A cable needs a name, Rac with Runits, and diam with radunits. Without GMRac, OpenDSS takes the one of a "
               "solid wire. A decimal comma is fine. The names go in capitals, with _ in the place of "
               "the spaces."),
            tr("The ticked cables go to the circuit, in one step of Undo. The circuit has a copy of its own: to change the "
               "file later does not change it."),
            tr("A cable that is already in the circuit stays as it is, unless you tick it: then the one of the file takes "
               "its place, and the lines that use it change."),
            tr("For a line to use them, choose its geometry and its cable in the window Component. Tools > Line geometries has "
               "the places. Tools > Line code from cables makes a LineCode with another cable in each place."),
        ]),
        "line_geometries": (tr("Line geometries"), [
            tr("A geometry tells where the phases and the neutral of a line are, without saying which cables. Write it once, "
               "and each line only chooses a geometry and a cable."),
            tr("X is the distance to the middle of the pole, or to any other vertical line, and Y is the height above the "
               "ground: the mean one, if the cable sags. Both in metres. A decimal comma is fine."),
            tr("A row without X and Y does not count: without the neutral, for example, leave its row empty. The empty row at "
               "the end takes one more neutral, or a shield wire."),
            tr("The phases of the line choose the places: a line with the phases B and C takes the places of B and C, and one "
               "with only A takes the place of A. The neutral always counts."),
            tr("OpenDSS keeps the order of the phases, and not which ones they are. A geometry with one phase, or two, is for "
               "any line with as many, in the order A, B, C, and comes back with A, or with A and B."),
            tr("OK puts the geometries in the circuit, in one step of Undo. The LineCodes made with one that changed are "
               "made again, and the lines that have them change. With another name, its LineCodes get it too."),
            tr("Delete does not take the LineCodes away: the lines stay as they are."),
            tr("Export saves all the geometries in a CSV file, for any other circuit, and Import brings the ones of a file. One "
               "with the same name takes the place of the one that is here. The columns are name, phase, x and y."),
        ]),
        "line_codes": (tr("Line code from cables"), [
            tr("A LineCode has the R, X and C of a kind of line. This window makes one from the cables of the line and "
               "the place of each one. The matrices follow what you type."),
            tr("Each row is a cable. Type some pieces of its name, or click the arrow: 336 nex finds 336_CA_NEXANS. The list "
               "has the cables of the circuit and those of the file. With several rows selected, the cable goes to all "
               "of them."),
            tr("Phase is A, B or C, once each, or N for a neutral, a messenger or a shield wire. The order of the rows does "
               "not matter."),
            tr("X is the distance to the middle of the pole, or to any other vertical line, and Y is the height above the "
               "ground: the mean one, if the cable sags. Both in metres."),
            tr("Reduce the neutral: it counts in the calculation, and the LineCode has only the phases. Without it, the "
               "neutral is the last conductor, for the lines with A, B, C and N."),
            tr("Earth model: Carson is the short formula of the books, for 50 and 60 Hz. FullCarson has the whole series, "
               "and Deri comes near it. In a line with a geometry, OpenDSS uses Deri unless the script says another one."),
            tr("OK puts in the circuit, in one step of Undo, the cables that it does not have, and a LineGeometry and a "
               "LineCode with this name. If the circuit has them already, it replaces them, and the lines that have them "
               "change. The next lines take the new LineCode: it is in the side bar, tab Selection, beside Lines."),
            tr("Name also lists the ones of the circuit: choose one to see its cables or to change them. A line with the "
               "phases A and C comes back as A and B, because OpenDSS keeps only the order."),
            tr("Export saves the cables and their places in a CSV file, for any other circuit, and Import fills in the window "
               "with them. Excel opens the file. Its columns are name, cable, phase, x and y."),
            tr("A LineCode is exact at the frequency of the circuit. For harmonics, give the lines the LineGeometry: in "
               "All properties, geometry."),
        ]),
        "results": (tr("Results"), [
            tr("What OpenDSS calculated in the last solution. A click on the title of a column sorts the table."),
            tr("Elements: choose a class, an element and a quantity. A click on the drawing chooses the element, or the "
               "bus. (all) has a row for each element, at its terminal 1."),
            tr("If the solution has several instants, such as the 24 hours of Daily, an element has a row for each one, "
               "and Graph draws the columns. With (all), Hour chooses the instant."),
            tr("OpenDSS keeps only the last instant. For the others, the program repeats the calculation in another "
               "OpenDSS, with a Monitor on every element. Your circuit does not get these monitors."),
            tr("Power is positive when it goes into the element. The power factor is negative when P and Q have opposite "
               "signs. The losses of one phase can be negative, because the phases are coupled."),
            tr("Ctrl+C copies the selected cells, for Excel. The right button also copies them with their titles."),
            tr("Meters and Profile need an EnergyMeter in the circuit. Monitors needs a Monitor, and a mode with steps in "
               "time, such as Daily. Faults needs the mode FaultStudy."),
            tr("VUF is the negative sequence voltage over the positive one: a ratio made from the values of OpenDSS."),
        ]),
        "values": (tr("Edit values"), [
            tr("Type over a cell, or double click it. Enter goes to the next row."),
            tr("Ctrl+C and Ctrl+V copy and paste cells, also from Excel. Ctrl+Z undoes, Delete clears the cells."),
            tr("The empty row at the end takes new values."),
            tr("Interval (h) is the time between two rows. With 0, each row has its own hour."),
            tr("The matrices are symmetric: a value also goes to the cell that mirrors it."),
            tr("Nothing changes in the circuit before OK, which makes one step of Undo."),
        ]),
    }[name]


def show_topic(name: str, parent: QWidget) -> QDialog:
    """The help of a window."""
    return _show(*_topic(name), parent)


def show_class(ci: ClassInfo, parent: QWidget) -> QDialog:
    """What the window has for this class, and every property of it, as OpenDSS describes it."""
    more = _topic("line")[1] if ci.name.lower() == "line" else []
    return _show(ci.name, more + [f"{p.name}: {p.help}" for p in ci.properties], parent)


def _show(title: str, paragraphs: list[str], parent: QWidget) -> QDialog:
    d = QDialog(parent)
    theme.plain(d)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    d.setWindowTitle(QCoreApplication.translate("Help", "Help: %s") % title)
    text = QTextBrowser()
    text.setPlainText("\n\n".join(paragraphs))
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
    buttons.accepted.connect(d.accept)
    lay = QVBoxLayout(d)
    lay.setContentsMargins(8, 8, 8, 8)
    lay.addWidget(text)
    lay.addWidget(buttons)
    d.resize(400, 260)
    d.show()
    return d


class KeysDialog(QDialog):
    """What the mouse does on the drawing, and the shortcuts (read from the actions)."""

    def __init__(self, win):
        super().__init__(win)
        theme.plain(self)
        self.setWindowTitle(self.tr("Keys and mouse"))
        rows = [
            (self.tr("Mouse on the drawing"), ""),
            (self.tr("Click"), self.tr("Select. Again at the same point: the next thing under it")),
            (self.tr("Shift + click"), self.tr("Add to the selection, or take from it")),
            (self.tr("Drag on an empty place"), self.tr("Select what is inside the rectangle (Shift adds it)")),
            (self.tr("Double click on an empty place"), self.tr("Select inside a polygon: click the corners, right click closes it")),
            (self.tr("Double click"), self.tr("Open the element or the bus")),
            (self.tr("Right click"), self.tr("Menu of what is selected")),
            (self.tr("Right click on an empty place"), self.tr("Choose a component to put there")),
            (self.tr("Shift + right click"), self.tr("Turn it to the right")),
            (self.tr("Drag an element or a bus"), self.tr("Move it. With Shift, a bus takes its loads along")),
            (self.tr("Drag a square of the selected element"), self.tr("Connect that end to another bus")),
            (self.tr("Drag with the right button"), self.tr("Move the view (also the middle button, or Space + drag)")),
            (self.tr("Wheel"), self.tr("Zoom at the pointer")),
            (self.tr("Placing a component"), ""),
            (self.tr("Click"), self.tr("Put it there. A terminal near a bus is connected to it. With Shift, place another one")),
            (self.tr("Right click"), self.tr("Rotate, flip or cancel")),
            (self.tr("Drawing with a letter, or with the button of the line"), ""),
            (self.tr("Click, click"), self.tr("From bus to bus; an empty place makes a new bus")),
            (self.tr("Right click or Enter"), self.tr("End the sequence of lines")),
            (self.tr("Esc"), self.tr("Give up what is being done, or leave the tool")),
            (self.tr("Keys"), ""),
        ]
        seen = set()
        for a in win.findChildren(QAction):
            key = a.shortcut().toString(a.shortcut().SequenceFormat.NativeText)
            if key and key not in seen:
                seen.add(key)
                rows.append((key, a.toolTip().removesuffix(f" ({a.shortcut().toString()})")))
        t = QTableWidget(len(rows), 2)
        t.horizontalHeader().hide()
        t.verticalHeader().hide()
        t.verticalHeader().setDefaultSectionSize(theme.ROW)
        t.setEditTriggers(t.EditTrigger.NoEditTriggers)
        t.setSelectionMode(t.SelectionMode.NoSelection)
        for r, (key, what) in enumerate(rows):
            for c, text in enumerate((key, what)):
                it = QTableWidgetItem(text)
                if c == 0 or not what:
                    it.setBackground(theme.brush(theme.FACE))
                t.setItem(r, c, it)
            if not what:
                t.setSpan(r, 0, 1, 2)
        t.resizeColumnToContents(0)
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(t)
        lay.addWidget(buttons)
        self.table = t
        self.resize(560, 560)
