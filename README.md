# dssdraw (working name)

A drawing window for OpenDSS, made to be used the way ATPDraw is used with ATP: the circuit is drawn, each component has a window with its data, and one key runs the calculation. The **official EPRI OpenDSS engine (11.x) is the single source of truth**: it reads the `.dss` files, knows every class and property, and does all the calculations.

## Open the program
```
dssdraw
dssdraw examples\ieee13\IEEE13Nodeckt.dss
```
Without a file, it opens empty. Each window of the program has one circuit; two windows can be open at the same time. If the command does not exist yet, install the program once, in this folder: `python -m pip install -e .`

## First steps, with the IEEE 13 example
1. Open `examples\ieee13\IEEE13Nodeckt.dss` (**File > Open**, or the second command above).
2. Press **F2**. OpenDSS solves the circuit and the colours show the voltages.
3. Double click the load **671** (the black arrow below bus 671). Its window opens: change **kW** to `1500` and press **OK**.
4. Press **F5**. The circuit changed, so it is solved again, and the tables of results open.
5. Choose the **Elements** tab and click a line on the drawing: the table has its values. **Quantity** chooses what to see, such as **Current (A)**.
6. Press **Ctrl+Z**: the load has its old value back.

## Draw a circuit from nothing
1. **File > New** (Ctrl+N) asks for the voltage and the short-circuit power of the source, the frequency and the **voltage bases**: one voltage between lines for each level, such as `13.8 0.38`. Then it asks for the file. The drawing opens with the source.
2. **Right click an empty place** and choose **Transformers > Transformer**. The component follows the pointer in a green frame. **Ctrl+R** turns it, a click puts it there, **Esc** gives up. A terminal that comes near a bus is connected to it.
3. Press **L**, or the blue button of the line, and click from bus to bus. A click on an empty place makes a new bus, and the next line starts there. **Right click** ends the sequence, **Esc** leaves the tool.
4. Put the loads: right click, **Loads > Load**, and a click near the bus.
5. **Double click** each component and fill in its white cells. **OK** takes all of them to the circuit. A line needs its `length` and `units`, and its impedance: choose [a **Geometry** and a **Cable**](#a-line-from-a-geometry-and-a-cable), or type a **LineCode**, or `r1`, `x1`... for each one of those units.
6. Press **F2** to solve, **F5** for the results, and **Ctrl+S** to save.

The letters **A B C N** at the end of the toolbar choose the phases of the next elements. A line gets one conductor for each letter. For the others, one phase goes to the ground, two are between the two phases, and **N** connects to the neutral conductor instead of the ground.

### Voltage bases
OpenDSS gives the voltage of a bus in pu of the nearest voltage base. If a transformer of 13.8/0.38 kV goes to a circuit that only has the base of 13.8, its low side shows 0.0275 pu instead of 1. If a bus has no base at all, its voltage in pu is unknown (grey). A line above the drawing says so, and its button opens **OpenDSS > Voltage bases...**:

1. **Add missing** adds the voltages of the source and of the transformers that are not there. **Add** makes a row to type one (`0,38` is fine), and **Delete**, or the key Del, takes one away.
2. Click the square to choose the **colour** of a base. It is the same in every circuit that you open on this computer. A base without a colour of its own has the one of its level (**View > Options**, tab **Voltage colors**).
3. **OK** puts the bases in the circuit, in one step of Undo. Press **F2** to solve it again.

The colours are on the drawing with **View > Color > Voltage level**, which the window turns on when you choose one. They stay there after F2; the results are the other choices of **Color**.

## Where things are
| Place | What it has |
|---|---|
| Toolbar | New, Open, Save, Export, Undo, Redo, Cut, Copy, Paste, Duplicate, Select all, Rotate, Flip, Fit, Lock, Line, Solve, Plot, Results, Script, phases. Hold the pointer over an icon to read its name and its key |
| **Selection** | Every class of OpenDSS, in groups. Double click one to put it in the circuit. **Name** and **New bus** are for the next component; empty, they are automatic. A click on **Lines** shows what is for all the next lines: **Geometry** and **Cable**, or a **Line code**. It counts until you choose another one, and the closed row says its name |
| **Simulation** | What **F2** calculates: the mode (`As in the script`, Snapshot, Daily, Yearly, FaultStudy, Harmonic...), the number of steps, the step size, the first hour, the load multiplier and the control mode. Below: **Color** and **Labels** of the drawing |
| **Project** | All the objects of the circuit. A click shows one on the drawing, a double click opens it. The data (LineCode, LoadShape...) is only here |
| Status line | What is being done, what the pointer is over, the zoom, and the size of the nodes |
| Windows | **Script** (F4), **Results** (F5), **Messages**, **Console** and **Map** (Ctrl+M) stay closed until they are asked for. **Window > Docked** keeps them inside the main window |

## Mouse and keys
**Help > Keys and mouse** (F1) has the whole list.

| To | Do |
|---|---|
| Select | Click. Shift + click adds or takes away. Click again at the same point for the next thing under it |
| Select a group | Drag a rectangle from an empty place, or double click an empty place and click the corners of a polygon (right click closes it) |
| Move | Drag what is selected; the wires follow. Shift + drag a bus takes its loads along. Things stop at the points of the grid (**View > Snap to the grid**) |
| Rotate, flip | Ctrl+R, Ctrl+L, Ctrl+F, or Shift + right click |
| Open | Double click an element, a bus or a selected group |
| Copy a part of the circuit | Select it and press Ctrl+D, or Ctrl+C and Ctrl+V. The copies get new names, and the controls act on the copies of their elements |
| Connect to another bus | Select the element and drag the small square of one of its terminals to the bus |
| Phases, wye or delta | Right click the element, **Connection...**. The LineCode of a line [changes with its phases](#a-line-from-a-geometry-and-a-cable) |
| Draw with one key | **L** line, **T** transformer, **O** load, **G** generator, **C** capacitor, **R** reactor |
| Move the view | Drag with the right or the middle button, or use the scroll bars |
| Zoom | The wheel, at the pointer. **F** shows the whole circuit |

## The window of a component
It is laid out like the one of ATPDraw. The data is on the left; the terminals, with their phases and buses, and the help of the property are on the right.

- **Attributes** has the main properties of the class and the ones the script sets. **All properties** has every one, with its default. Classes with curves or matrices also have **Characteristic**, with their graph.
- What you type is blue and waits for **OK**, which puts everything in the circuit as one step of Undo. **Cancel**, Esc or the X give it up. If OpenDSS refuses a value, nothing changes, and the window says why.
- Going to another element, solving or saving also takes what was typed, so nothing is lost.
- A cell that you leave empty takes the property out of the script, and OpenDSS goes on with its default.
- A line also has the boxes **Geometry**, **Cable** and **Neutral**, which [make its LineCode](#a-line-from-a-geometry-and-a-cable).
- After a solution, a **SOLVED** column appears if a value is not as defined: a regulator moved its tap, for instance.
- The window follows the selection. The small button at its right corner keeps it at the side of the main window.
- Hold the pointer over **Name** to see the file and the line where the element is defined.

**A bus** has its own window, with the voltage of each node after a solution and the elements connected to it.

**A group** shows what its elements of one class have in common. What is typed goes to all of them.

**Name** gives another name to an element, to an object of data or to a bus. It changes in every place of the script that has it: the definition, the later edits, and what refers to it, such as the `element=` of a monitor. A name that is in use is refused. The circuit is compared before and after, and if anything else would change, the new name is undone and the window says why. `Show`, `Export` and `Plot` commands stay as they are and are listed in **Messages**. To connect one element to another bus, change its **BUS** instead.

**Edit values...** (curves and matrices) opens a table that works like a spreadsheet: Ctrl+C and Ctrl+V to and from Excel, **Import CSV...**, and the graph at the side. A decimal comma is fine.

## The same cables in any circuit
Keep your cables in a CSV file, and take them to each circuit with **File > Import cables...**. There are two to start from:

- `examples\cables_distribution.csv`: 155 cables: the common ones of the Brazilian distribution, from the catalogues, and the table of Kersting's book. See [where its values come from](#where-the-values-of-cables_distributioncsv-come-from).
- `examples\cables.csv`: North American cables, from the IEEE 8500-node case.

```
name;type;Rac;Runits;GMRac;GMRunits;diam;radunits;normamps
CabA;CAA;0,20;km;0,60;cm;1,60;cm;400
CabB;CA;0,60;km;;;1,00;cm;200
```

1. The first line names the columns, in any order: `name`, and the properties of **WireData**. A column that OpenDSS does not have, such as `type`, is only shown.
2. Each cable needs `name`, `Rac` with `Runits`, and `diam` with `radunits`. Without `GMRac`, OpenDSS takes the one of a solid wire, which is only near for a stranded one. Without `emergamps`, it takes 1.5 times `normamps`.
3. The columns are separated by `;`, `,` or tabs, and a decimal comma is fine. The names go to the circuit in capitals, with `_` in the place of the spaces: `Cab B` becomes `CAB_B`.
4. The window shows the cables of the file. Tick the ones you want and press **Import**: it is one step of Undo. The next time, it opens with the same file.
5. A cable with a problem is in red, with the reason, and is left out. OpenDSS itself would say nothing: it reads `0,2` as 0, and a unit that it does not know as none.
6. A cable that is already in the circuit stays as it is, unless you tick it. Then the one of the file takes its place, and the lines that use it change.

The circuit has a copy of its own: it opens in another computer without the CSV file, and changing the file does not change it.

For the lines to use them, [choose a geometry and a cable](#a-line-from-a-geometry-and-a-cable) in each one, or [make a LineCode](#a-linecode-from-the-cables-of-a-line) with another cable in each place. Both read the same file, so the cables do not have to be imported first.

### Where the values of cables_distribution.csv come from
The name has the gauge, the type and the source, such as `4/0_CAA_NEXANS`. The same gauge can be there twice, once for each source, and no cable of a manufacturer mixes the values of another. The column `source` says it in full.

| Names | What they are | Resistance | Current (`normamps`) |
|---|---|---|---|
| `_CA_NEXANS`, `_CAA_NEXANS` | Bare aluminium, and aluminium with a steel core (26/7 from 266 MCM up) | 60 Hz, 75 °C | Conductor at 75 °C, air at 25 °C, wind of 1 m/s, sun |
| `_CAL_NEXANS` | Bare alloy 6201 | 60 Hz, 75 °C | The page does not give the conditions |
| `_ACSR_PRYSMIAN` | Aluminium with a steel core, from the United States | 60 Hz, 75 °C | Conductor at 75 °C, air at 25 °C, wind of 0.61 m/s, sun |
| `_XLPE_NBR`, `_XLPE_CEMIG` | Covered, 15 kV, for compact networks (35 to 240 mm²) | 60 Hz, 90 °C | Conductor at 90 °C, air at 30 °C, wind of 0.61 m/s, sun |
| `_KERSTING` | The 99 of Appendix A of *Distribution System Modeling and Analysis*: bare aluminium (`AA`), `ACSR`, copper (`CU`) and one of steel | The table does not say; it is near the one at 50 °C | The table does not say |

- **The currents have different conditions.** Compare cables of the same row, and check them against the standard of your utility.
- **Geometric mean radius of the cables with one layer of aluminium over steel** (6 to 4/0 AWG): Nexans gives the one of the geometry alone (5.5 mm for 4/0), and Prysmian counts the effect of the steel (3.1 mm). Kersting counts it too, with other values (2.5 mm). With the conductors 1 m apart, the reactance with the values of Nexans is 10% (4/0) to 17% (6 AWG) smaller.
- **Kersting:** the table is in ohm/mile, feet and inches, and here it is in km and mm. A gauge has more than one cable there, so the name has the wires too: `4/0_CU_7_KERSTING` and `4/0_CU_19_KERSTING`, `336_ACSR_26/7_KERSTING` and `336_ACSR_30/7_KERSTING`. Three things to know:
  - Its resistances are some 2 to 8% below those of Nexans and Prysmian for the same aluminium cable, which are at 75 °C.
  - `750_CU_37_KERSTING` is printed as aluminium in the book, but its resistance and its current are those of copper.
  - The geometric mean radius of `3/8_STEEL_KERSTING` (0.003 mm) is not a size: it is how the table gives the high reactance of steel.

  With these cables, lines 601 and 602 of the IEEE 13-node case have the impedances that the case publishes.
- **Covered cables:** Nexans gives only their dimensions. `diam` is the one of the conductor, from Nexans; the resistance and the current are those of NBR 11873, as [Corfio](https://www.corfio.com.br/pt/produto/cabo-coberto) publishes them. For 240 mm², the resistance is from [CMR](https://cmr.ind.br/pdf/especificacao-cabo-coberto.pdf), and the current from [Cemig ND-3.1](https://www.cemig.com.br/wp-content/uploads/2025/10/ND_3_1_2025.pdf): 625 A with the air at 40 °C, times the 1.10 that it gives for 30 °C. The covering changes the capacitance of the line, and WireData has no place for it.
- **`Rdc` is not in the file on purpose.** The catalogues give it at 20 °C, and the default earth model of OpenDSS (Deri) makes the line with `Rdc`, not with `Rac`: a line of 4/0 CAA would have 0.268 ohm/km instead of 0.380. Without `Rdc`, OpenDSS takes `Rac`/1.02, and the line has 0.373. With `Set EarthModel=Carson` it has the 0.380 of the catalogue.
- The other sources are the pages of each cable at [Nexans Brasil](https://www.nexans.com.br/pt/products/Transmission.and.Distribution.html), whose number is in `source`, and the [TransPowr ACSR](https://na.prysmian.com/sites/na.prysmian.com/files/media/documents/TransPowr%C2%AE%20ACSR%20Bare%20Overhead%20Conductor%20%28US%29.pdf) sheet of Prysmian. They were read in December 2026.

## A line from a geometry and a cable
Write once where the conductors are on the pole. Then each line only chooses this geometry and a cable, and its phases choose the places: a line with B and C has the impedance of two cables at the places of B and C.

1. **Tools > Line geometries...** has the geometries of the circuit. **Add** makes one, with a row for each phase and for the neutral. **X** and **Y** are in metres: X from the middle of the pole, Y from the ground. A row without a place does not count.
2. **In the window of a line**, choose **Geometry** and **Cable**. Some pieces of the name are enough: `336 nex` finds `336_CA_NEXANS`. The name of the LineCode waits in blue, and **OK** puts it in the line. With several lines selected, each one gets the LineCode of its own phases.
3. **In the side bar**, tab **Selection**, click **Lines**: the same boxes are there for the next lines. Each line that you draw gets the LineCode of the letters A B C N that are on.

| Phases of the line | Its LineCode | What it is made of |
|---|---|---|
| A B C | `N1-336_CA_NEXANS-ABC` | The places of A, B and C, with the neutral reduced |
| B C | `N1-336_CA_NEXANS-BC` | The places of B and C, with the neutral reduced |
| A | `N1-336_CA_NEXANS-A` | The place of A, with the neutral reduced |
| A B C N | `N1-336_CA_NEXANS-ABCN` | The same as the first, and the neutral is the last conductor |

- **Neutral** is for another cable in the neutral, which counts: on the pole 601 of the IEEE 13, the cable of the phases there puts the matrices up to 24% away. The name says it: `N1-336_CA_NEXANS+1/0_CA_NEXANS-BC`.
- **The impedance that the line had of its own** (`r1`, `x1`, matrices...) goes out of the script, because OpenDSS would go on with it. Its current goes too, if the cable has one.
- **If the phases of the line change**, in **Connection...** or in its window, the LineCode changes with them. A LineCode that was not made like this is for one number of conductors: **Connection...** asks for one that serves, and the list of `linecode` only has those.
- **If a geometry changes**, its LineCodes are made again and the lines change with them. **If a cable changes**, they are not: open the LineCode in **Tools > Line code from cables...** and press **OK**.
- **What stays as it was:** a switch, a line with a node that is not 1 to 4, and one with a phase that the geometry does not have. A message says which line and why.
- **Another soil** than 100 ohm-metres: open the LineCode in **Tools > Line code from cables...** and change it there. Every line that has it changes.
- **Another cable in each phase:** make the LineCode in that window, with a name of its own.

**For the other circuits**, **Export...** saves all the geometries in one CSV file, and **Import...** brings them. The five of the IEEE 13 are in `examples\line_geometries.csv`:

```
name;phase;x;y
IEEE_601;A;0,762;8,8392
IEEE_601;B;0;8,8392
IEEE_601;C;2,1336;8,8392
IEEE_601;N;1,2192;7,62
```

OpenDSS keeps the order of the phases of a geometry, and not their letters. So one with a single phase, or with two, is for any line with as many, in the order A, B, C: the one for the lines with C can be used on A too.

## A LineCode from the cables of a line
If the phases have the same cable, [a geometry and a cable](#a-line-from-a-geometry-and-a-cable) are quicker. This window is for the other cases, and to see the matrices.

**Tools > Line code from cables...** is for OpenDSS what the LCC window of ATPDraw is for ATP: you say which cables a line has and where each one is, and it calculates the R, X and C.

1. Each row of the table is a cable. Type some pieces of its name and press Enter: `336 nex` finds `336_CA_NEXANS`. The list has the cables of the circuit and those of the CSV file. With several rows selected, the cable goes to all of them.
2. **Phase** is A, B or C, once each, or N for a neutral, a messenger or a shield wire. The order of the rows does not matter.
3. **X** and **Y** are in metres: X from the middle of the pole, Y from the ground (the mean height, if the cable sags). The drawing and the matrices follow what you type.
4. Give it a **Name** and press **OK**. The circuit gets, in one step of Undo, the cables that it does not have, a **LineGeometry** and a **LineCode** with this name.
5. The next lines have this LineCode: it is in the side bar, tab **Selection**, beside **Lines**. A click there shows **Line code**, which has the ones with as many conductors as the letters A B C N that are on. In the window of an existing line, it is the property `linecode`.

To see or to change one of the circuit, choose it in **Name**, or click the **...** of **Line code** in the side bar. The lines that have it change with it.

**For the other circuits**, **Export...** saves the cables and their places in a CSV file, and **Import...** fills in the window with it. The five overhead lines of the IEEE 13-node case are in `examples\arrangements`:

```
name;cable;phase;x;y
IEEE_601;556_ACSR_26/7_KERSTING;A;0,762;8,8392
IEEE_601;556_ACSR_26/7_KERSTING;B;0;8,8392
IEEE_601;556_ACSR_26/7_KERSTING;C;2,1336;8,8392
IEEE_601;4/0_ACSR_6/1_KERSTING;N;1,2192;7,62
```

**About the numbers**

- **Neutral:** it counts in the calculation, and the LineCode has only the phases. Without **Reduce the neutral**, it is the last conductor of the LineCode, for the lines drawn with A B C and N.
- **Earth model:** Carson is the formula of the books, for 50 and 60 Hz: with it, the five examples have the impedances that the IEEE case publishes. Alone, OpenDSS makes the line of a geometry with Deri, which gives 1% to 2% less resistance in them, because it takes `Rdc` of the cable.
- **Current:** the smallest one of the phases. If a cable does not say its current, the LineCode has 0, which is unknown for OpenDSS, and not the 400 A that it supposes.
- **Harmonics:** a LineCode is exact at the frequency of the circuit. At the others, OpenDSS has only an approximation, and the voltages were 2% to 6% apart in the cases that were tried. For these studies, give the lines the **LineGeometry** instead: in **All properties**, `geometry`. To have Carson there too, write `Set EarthModel=Carson` in the script.
- **Phases A and C:** OpenDSS keeps only their order. When you open such an arrangement again, they are A and B.

## The results of an element
**F5** opens the window of the results. Its **Elements** tab has the values of any element or bus, and the circuit does not need a Monitor for that.

1. Choose the class (**Line**, **Load**, **Transformer**, **Bus**...) and the element in the list, or click it on the drawing.
2. Choose the **Quantity**: voltages, currents, powers, power factor, losses, loading, taps... The columns are the phases, first the magnitudes and then the angles.
3. An element with more than one end also has **Terminal**.
4. If the calculation has several instants, such as the 24 hours of the mode **Daily** (tab **Simulation**), each one is a row, and **Graph** draws the columns.
5. **(all)** has a row for each element of the class, and then **Hour** chooses the instant.
6. Ctrl+C copies the selected cells to Excel. The right button also copies them with their titles.

To see a day of the IEEE 13: open the load 671, type `default` in **daily** (a curve that every circuit of OpenDSS has) and press **OK**. Choose **Daily** in the tab **Simulation**, and press **F2** and **F5**. A load without a curve has the same power in every hour.

OpenDSS keeps only the last instant of a calculation. For the others, dssdraw repeats it in another OpenDSS, with a Monitor on every element, and uses it only if both end with the same results. The circuit and its files never get these monitors. The Monte Carlo modes, and calculations that would take more than 500 MB, have only the last instant, and a line below the table says why.

## Reading the drawing
- A line has one thin stroke for each phase. The letters after a name are its phases, when it does not use the three: `646 (BC)`.
- Bus names are dark red, element names are navy blue, values are green, and what is selected has a green frame.
- **Color** and **Labels** are in the **Simulation** tab and in the **View** menu. From black, F2 goes to the colours of the voltages; **Voltage level** stays, with [the colour of each base](#voltage-bases). With results, the colours can show the voltage, the loading, the power flow, the losses or the unbalance. **Values** writes the voltages, powers and loadings.
- Texts that do not fit are left out. Zoom in to see them.
- **View > Options** has the choices of the drawing: black or a colour for each voltage level, thin strokes or a single thick one, the grid, the tip beside the pointer, what the wheel does, and the colours.

Moving things never changes the `.dss` files: the positions are stored in `<master>.dssdraw.json`.

If a value in the script is a variable (`@kw`) or an expression, dssdraw asks before putting a plain value in its place.

## Your work is safe
- **Closing, opening another circuit or starting a new one** waits for the edits under way and then asks whether to save. If saving fails, the circuit stays open and the reason is shown.
- **A file changed by another program** (a text editor, a sync folder) is noticed when you come back to the window and when you save. **Reload** takes the file as it is now; **Keep mine** goes on with the version of the window.
- **If the program or the computer stops**, the unsaved changes are offered the next time the circuit is opened. **Restore** brings them back as one step, which Ctrl+Z undoes.
- **Unexpected errors** are shown and written to `%LOCALAPPDATA%\dssdraw\logs\dssdraw.log`; the circuit stays open.

## Status
| Milestone | Status |
|---|---|
| **M0 Engine base** | Done |
| **M1 DSL / import** | Done |
| **M2 Dynamic schema** | Done |
| **M3 Read-only vertical slice** | Done |
| **M4 Transactions / undo** | Done |
| **M5 Editing UI** | Done |
| **M6 Graphical editing** | Done |
| **M7 Studies and results** | Done |
| **M8 Incremental fast path** | Done |
| **M9 Scale and distribution** | Done, with the gaps listed below |

- **M0 (engine base)**
  - The engine runs in isolated worker processes, with a warm pool and a hang watchdog.
  - The OpenDSS registry settings are isolated from our workers.
  - Our replay clones `DoRedirect`, so native `Compile` and our replay give identical states on the whole corpus.
- **M1 (DSL / import)**
  - Lossless source files: written back byte for byte.
  - The tokenizer gives the same results as the native parser.
  - Every statement's target object is resolved and cross-checked against the engine (provenance).
- **M2 (dynamic schema)**
  - Classes, properties, help, commands and options all come from the engine.
  - Defaults are classified as static, name-derived or context-dependent.
  - Types come from DSS C-API hints, a curated layer and inference, each labelled with its source.
  - Cached per DLL hash.
  - A typed guard stops invalid numeric arrays from reaching the engine.
- **M3 (read-only vertical slice)**
  - PyQt6 UI with the tree of objects, a generic property panel (defined and operating values), canvas, console, messages and results.
  - Measured on the 8500-node feeder: opens in 1.7 s, renders a frame in 2.3 ms, picks in 0.1 ms.

- **M4 (transactions)**
  - Intents (SetProperty, Create, Delete, SetOption, RawText) become reversible byte edits of the .dss files: the last writer token is edited in place, new properties are appended, and overrides are inserted after BatchEdit/Disable.
  - Planning also covers per-winding properties, insert-before order rules, continuation lines, read-only external files, and `@var`/RPN protection.
  - Every transaction rebuilds the engine from the in-memory document (overlay), rolls back on engine errors and verifies the resulting value.
  - Undo/redo replay exact bytes.
  - Tested on random edits: the saved files reproduce the Model engine state and run identically in a native Compile, and undoing everything restores bytes and state.
- **M5 (editing UI)**
  - **Property panel:** editable generic panel with editors chosen by type (enum, Yes/No, references to objects, text for buses, arrays and numbers). Edits rejected by the engine are rolled back.
  - **Script window:** syntax highlighting and per-line engine diagnostics. Edits commit as transactions after 1 s idle, on focus-out or with Ctrl+Enter. Untouched lines keep their exact bytes and line endings.
  - **Console:** commands that change the circuit are journaled into the master before the first tail command (undoable). Queries run on the study engine.
  - **Actions:** Undo/Redo/Save with dirty title and close prompt. Only new errors and abort changes are reported.

- **M6 (graphical editing)**
  - **Canvas tools:**
    - Place elements with clicks on buses or empty space (new buses named automatically or typed); controls/meters attach to an element; definition objects are created directly.
    - Move buses (live preview, grid and snap), rubber-band selection, align, copy/paste (the object's own tokens with buses remapped, then repaired from engine values), split line, delete with cascade confirmation.
  - **Layout:** stored in the `<master>.dssdraw.json` sidecar, undoable and never touching the .dss files.
  - **Tests:** the IEEE 4-bus case drawn with canvas clicks and the IEEE 13 rebuilt object by object both equal the reference scripts for the engine.

- **M7 (studies and results)**
  - **Studies:** native solution modes (snapshot, daily, yearly, duty, faultstudy, harmonic, dynamic, …) run on a fresh study engine built from the current document, including unsaved edits. Cancel kills only that engine.
  - **Results:** tables and charts for buses (VUF derived), elements (P, Q, losses, loading, I2/I1 derived), meters, monitors (time series), voltage profile and fault currents.
  - **Diagram overlays:** voltage, loading, power flow (thickness and arrows), losses and unbalance.
  - **Verified against official OpenDSS:** for edited IEEE 13/34/123 projects, the exported voltages from dssdraw's study engine are byte-identical to the official `OpenDSScmd.exe` run on the saved files.

- **M8 (incremental path)**
  - **Qualification:** `tools/qualify_fastpath.py` compares, per engine binary, the full engine state of "edit in place + rebuild" against "engine Edit at the end". In engine 11.0.0.1, 145 (class, property) pairs qualify; Load kW/kvar/pf, Line length/impedances and classes copied at assignment always rebuild.
  - **Result:** qualified edits apply as an engine Edit, with undo and redo. On the 8500-node feeder a median edit takes 21 ms, against about 2 s for a rebuild. Equivalence is checked after every random edit.

- **M9 (scale and distribution)**
  - **100k-element synthetic feeder** (`tools/make_synthetic.py`, 13 copies of IEEE 8500, 79k elements): full-view frame 21 ms, picking 1.4 ms, open 8.6 s (budget 10 s; the native `Compile` alone takes 1.9 s).
  - **How open got from 41 s to 8.6 s:**
    - The lexer is about 3x faster, and tokens are cached per line.
    - The replay reads a line's first word without the engine's parser, unless the line holds an `@variable`.
    - The replay array guard tokenizes only lines with a group that could be an invalid numeric array.
    - Topology takes all node numbers from one `AllNodeNames` call.
    - Provenance and property writers are derived in the background after the diagram is on screen.
  - **Rendering during background work:** the app lowers Python's GIL switch interval below 1 ms. On Windows a longer wait is rounded up to the ~15 ms timer tick, which made frames 60-130 ms while the session thread ran.
  - **Export:** "Export (OpenDSS Save Circuit)", the engine's own normalized export.
  - **Engine record:** the sidecar records the engine binary. A warning appears when the engine changes, and incremental edits are disabled for an engine binary that has not been qualified.
  - **Packaging:** `packaging/dssdraw.spec` and `packaging/build.ps1` (PyInstaller one-folder build bundling the official OpenDSSDirect.dll).

- **After M9: diagram that is easier to use**
  - **Navigation:** there is free area around the circuit, so panning works even when everything fits on the screen. Zoom always keeps the point under the cursor.
  - **Nothing jumps while drawing:** when an edit changes the topology, the computed positions on the screen are stored in the same undo entry, and the view does not move.
  - **Elements are objects of their own:** every element that is not a line has a symbol with its own position, wired to its buses, and can be selected, moved, aligned and stored on its own. Lines stay straight between buses.
  - **Symbols in IEC 60617 style** (`viz/symbols.py`): transformers with 2 and 3 windings, autotransformer, regulator, switch (in its actual state), fuse, breaker/recloser, sources, machines, PV, storage, wind, converter, load, capacitor, reactor, fault, meters and controls. Any other class gets a box with its name. They follow common usage and were not checked against the paid standard.
  - **Fluid drawing** (`ui/place_tool.py`, `viz/ghost.py`): preview, a 14 px magnet, lines in sequence, and provisional elements while the engine confirms. New bus names are resolved on the session thread, so a line can start at a bus that is still being created. If OpenDSS refuses an element, it disappears, with a message, and so do the ones that started from its new bus.
  - **Drawing times:** a click takes about 3 ms to answer; OpenDSS confirms a line in 0.07-0.56 s on IEEE 13 and IEEE 123, and in 0.9-1.5 s on IEEE 8500.
  - **Component window** (`ui/property_panel.py`): floating by default, or docked by choice. The same grids, driven by the schema, serve every class; the short lists of **Attributes** are the only hand-written part (`[[essentials]]` in `schema/curated/properties.toml`, checked against the engine by a test). The values of each winding are read by moving the `wdg` selector of the Model engine and putting it back. Copy, Delete and Split act on what was clicked, even while the engine is still answering. Preferences are kept in `QSettings` (`ui/settings.py`; `DSSDRAW_SETTINGS` names an .ini file to use instead).
  - **Nothing is lost** (`project/session.py`, `ui/recovery.py`, `ui/errors.py`): the document is what is in memory, and a file that another program changed goes to the engine from there until the user decides. If the engine stops during an edit, an undo or a redo, the text and the history go back together and another engine is built. The recovery copy is written 1.5 s after a change (less often on large circuits), in `%LOCALAPPDATA%\dssdraw\recovery`; a lock keeps two windows with the same circuit from sharing it. `DSSDRAW_DATA` names another folder for the log and the copies.
  - **New circuit and Circuit settings** (`project/circuit.py`, `ui/circuit_dialog.py`): the file is a plain script (`Set DefaultBaseFrequency`, `New Circuit`, `Set VoltageBases`, `CalcVoltageBases`, `Solve`), and new elements go in before the bases. In an open circuit, the frequency is written before `New Circuit` and `CalcVoltageBases` before the final `Solve`. An existing file is never replaced.
  - **Voltage bases** (`ui/bases_dialog.py`): the same edit as the one of Circuit settings, in a table. The colours are not in the circuit: they are a preference of the user (`view/base_colors`), by kV, and a bus takes the one of the base within 1% of its own (`kv_rgba` in `viz/network.py`).
  - **Connections** (`project/connection.py`, `ui/connection_dialog.py`, `viz/handles.py`): a connection is only a bus specification (`bus.1.2.3`), and what its nodes mean depends on the class: conductors of a line, conductors with the return in the same terminal (loads, windings, capacitors in delta), or a second terminal for the return (sources, faults, capacitors in wye). Nodes are written only when they differ from what OpenDSS does by itself, and a kV that was from phase to phase becomes phase to ground, or the opposite, when the connection changes so. The rules were checked against the node order of the engine for each choice of phases.
  - **Signs and letters** (`viz/symbols.py`, `viz/labels.py`): wye, delta and ground come from the engine with the topology. A capacitor or a reactor shows the ground only if it is connected to it. For loads, wye or delta is in the properties, not on the diagram.
  - **Labels** (`viz/labels.py`): each text takes the first free place around what it names, not over a symbol, a bus or another text, and over a line only if there is no other place. The places are chosen for the view and a margin around it, and kept while panning and dragging. On IEEE 8500, choosing them takes up to about 40 ms, at a zoom step or when the view leaves that margin.
  - **Voltages in pu:** OpenDSS gives volts where a bus has no base; those buses are now unknown (grey), not an overvoltage. The levels of the circuit (sources and transformer windings, line to line) are compared with the bases after each solution, with a tolerance of 5%.
  - **Decimal comma:** the number cells of the properties take `0,38`. OpenDSS itself would read 38.
  - **Fit stays fitted:** after **Fit**, the whole circuit stays in view when the diagram changes size, until a pan or a zoom.
  - **Speed:** the renderer hands numpy memory to Qt without conversion. At any zoom, a frame takes up to 25 ms and a drag step up to 33 ms on the 100k-element feeder; on IEEE 8500, up to 10 ms and 13 ms. (Earlier figures for zoomed-in views were too low: that measurement left the symbols and bus markers out.)
  - **Repainting parts:** what is left out when there is too much to draw is decided for the whole view, so the part Qt repaints under the pointer or while panning looks like the rest. The wire of a load stays visible when its symbol is out of view.
  - **Results stay after a move:** layout-only edits no longer discard the results, the colours or the study engine.

- **Interface in the style of ATPDraw** (the approved preview is `docs/previa-interface.html`)
  - **Look** (`ui/theme.py`, `ui/icons.py`): one flat light theme with the measures and colours of ATPDraw, Tahoma 8, rows of 21 px, 16 px icons. The icons are our own: those of ATPDraw are protected.
  - **Frame** (`ui/actions.py`, `ui/side_bar.py`, `ui/selection.py`, `ui/windows.py`): the menus, one row of icons and a side bar with three tabs. The groups of classes are written once, for the tab, the Library menu and the right button. What only the lines use in the tab is behind an arrow, which remembers how it was left. Script, Results, Messages, Console and Map are windows that remember their place.
  - **Drawing** (`viz/`): black on white by default, one thin stroke for each phase, round nodes, a green frame for the selection. The symbols did not change.
  - **Gestures** (`ui/place_tool.py`, `ui/editing.py`): a component goes with the pointer, whole, until a click; groups are copied with their controls; rotate and flip. The direction of a turned transformer is the third number of its position in the layout file.
  - **New names** (`project/renaming.py`): the index of the writers gives every token that names a bus or an object, also inside lists, `like=` and options such as `Set KeepList`. The whole state of the engine is compared before and after, so a `BatchEdit` that chooses elements by name, or a name kept in a variable, undoes the change instead of altering the circuit. The file of coordinates is not rewritten: the renamed bus gets its place in the layout file.

- **Results of each element** (the approved preview is `docs/previa-resultados.html`; the angles were joined to the magnitudes afterwards)
  - **Quantities** (`results/quantities.py`): one list says the columns, the unit and the decimals of each quantity. They come from the voltage and the current of every conductor, and are compared with the reports of OpenDSS (`Export Voltages`, `Currents`, `P_ByPhase`, `Losses`, `SeqCurrents`...) on IEEE 13, 34, 123 and on a circuit with what those do not have.
  - **Instants** (`engine/recorder.py`, `ui/recording.py`): the commands that made the calculation are repeated on an engine of its own, with a Monitor on every element. Its results have to be the same bit by bit, or they are not used. On IEEE 8500, the 24 hours take 2 s, and another hour of all the elements 0.1 s.
  - **Panel** (`ui/element_values.py`, `ui/chart.py`): with curves, the angles have a chart of their own, with the same instants.

- **Import cables** (`project/cables.py`, `ui/cables_dialog.py`): each row is checked before OpenDSS sees it. A cable that is replaced is defined again in the line of the script where it was, so what comes after it still finds it; its other statements go away.

- **Line code from cables** (`project/arrangement.py`, `ui/line_code_dialog.py`, `ui/line_engine.py`, `ui/search_box.py`)
  - **Calculation:** another OpenDSS, which never sees the circuit, makes a line of 1 km with the cables, and its matrices are those of the LineCode. It takes 1 ms, at each change. What stops the engine (two cables in the same place, a cable without a size) is refused before.
  - **Checks:** the five examples give the published impedances of the IEEE 13-node case, and each one of the 51 geometries of the EPRI circuit 24 gives a LineCode equal to the line of that geometry, within two parts in a million.
  - **Opening one again:** the arrangement is the LineGeometry itself, in any unit, and `rho` is kept in the LineCode. The earth model is not in the circuit: it is the one of the three that gives the matrices of the LineCode. If none does, the window says that the LineCode is not what these cables give.
  - **Number of conductors:** with a LineCode of another number, OpenDSS changes the phases of the line and says nothing. So the side bar keeps one LineCode for each number, and the window does not replace one that has another.

- **Geometry and cable of a line** (`project/line_geometry.py`, `ui/line_geometry_dialog.py`, `ui/line_boxes.py`)
  - **In the circuit:** a geometry is a LineSpacing. The LineCode says in its name what it was made of, and the LineGeometry with the same name has the places and the cables. Nothing else is kept, so the `.dss` is the same for any OpenDSS.
  - **Each set of phases is calculated by itself:** cut from the matrix of A, B and C, R and X would be right, but C would be 11% away with two phases, and 21% to 31% with one.
  - **Phases and LineCode:** what is typed for a line, in its window or in **Connection...**, goes by `line_geometry.edits`, which keeps the two in agreement or refuses it with the reason. A LineCode that `r1`, `x1`, `r0` and `x0` give is for any number of phases, if `phases` comes after it in the script: it is written there.
  - **Checks:** with their cables, the five geometries give the R and X that the IEEE 13-node case publishes, within 0.02%. With its nine overhead lines made like this, the case has the same voltages, within 0.00001 pu.
  - **Speed:** with a thousand lines selected, the boxes answer in 0.1 s, and OK takes 2.3 s.

## Known gaps and next steps
- **Left for later by choice:** joining another file to the open circuit, several circuits in one window, Save As, recent files, printing and pictures, free texts on the drawing. In the results of an element: the terminal when **(all)** is chosen, the currents inside the windings, sequence powers, zoom in the chart and CSV files. In a LineCode from cables: bundles, the sag, insulated cables (CNData, TSData), two circuits on a pole, and a LineCode typed from its R1 and X1 (it is in the window of the component). The LineCodes that no line uses any more stay in the circuit.
- **The packaged build was not produced or tested here** (PyInstaller is not installed in this environment), so "runs on a clean machine" is still unverified.
- **Geographic edits** (moving a bus rewriting its BusCoords row) are not implemented: moves go to the sidecar layout only.
- **Flattened single-file export** is not implemented; the engine's Save Circuit export is available.
- **Iterator properties** such as LineGeometry `cond=` are not editable per conductor in the panel; `wdg=` is handled. The window **Line code from cables** edits the geometries with one cable for each phase. For the others, use the script window or the console.
- **`New ESPVLControl` crashes OpenDSS 11.0.0.1** (engine bug). The class is shown as unsupported.

## Tests
```
python -m pytest tests                 # everything (up to 25 min; the windows of the tests open on the screen)
python -m pytest tests/compat          # native Compile vs replay, parser parity, provenance
python -m pytest tests -m perf -s      # performance budgets
python tools/capi_hints.py             # regenerate the DSS C-API type hints
```

## Engine facts measured on OpenDSS 11.0.0.1 (not in the 2017 source tree)
- **Errors that abort a script:** errors reported through `DoErrorMsg` (for example 303 bad value, 906 second circuit) abort the rest of the script. `DoSimpleMsg` errors do not.
- **Bad numeric arrays:** a non-numeric element in a numeric array or matrix is undefined behaviour. The native run sometimes aborts silently and sometimes hangs. dssdraw never sends such a value to the engine.
- **How lines are read:** only LF ends a line, and a lone CR does not. Ctrl+Z at the start of a line ends the file. A UTF-8 BOM is not stripped.
- **Empty values:** the engine stops reading a statement at a value that is empty, and says nothing. In `New Load.x daily="" kV=13.8 kW=100`, the load has the kV and the kW of the defaults.
- **Engine crashes:** `New ESPVLControl.x` always crashes the engine. `NodeOrder` of a disabled element is an access violation.
- **WireData:** a unit that does not exist counts as none, and `Rac=0,2` as 0, without an error. A `Rac` without `Runits` is in ohms per metre. A line whose wire has no resistance or no size stops `Solve` with an access violation (error 482). `GMRunits` and `radunits` take the value of each other when one is missing. An `Edit` of a wire does not change the impedance of the lines already defined with it.
- **LineGeometry:** the phases have to be the first `nphases` conductors. If a neutral is among them, it counts as a phase, without an error. A geometry is calculated once for each frequency, with the `rho` and the earth model of the first line that asks: the other lines with it have the same matrices, whatever they say. Two conductors in the same place, or one that is not above the ground, give the error 482.
- **LineCode:** `rho` changes nothing at the frequency of the LineCode. A line without `units` has its length in those of its LineCode. Without `normamps`, it is 400 A.
- **A line and its LineCode:** if the line has `r1`, `x1`... of its own, it goes on with them, and the LineCode is only a name. With `phases=2` and then a LineCode of three conductors, the line has three phases. With `phases=2` after it, the line has two if `r1`, `x1`, `r0` and `x0` give the LineCode, and it is an error if matrices do.
- **One-phase capacitor on two phases:** `bus1=b.1.2 phases=1` connects phase 1 to the ground and ignores node 2, unless `conn=delta` is there. A load on the same nodes does go between the two.
- **Monitors:** a new one makes the engine build the system matrix again in the next solution, with the loads as they are then. A circuit that its script had already solved ends with other last digits, unless the engine is told that the matrix is still good (`SystemYChanged`). A monitor of mode 11 on a load changes what the energy meters add. The mode Time leaves the records in the memory of the monitors until they are saved (`MonitorsI`, 11).
- **Registry:** the engine writes `HKCU\Software\OpenDSS\MainSect` during `Compile` and at unload. Workers restore it after every call and exit without DLL finalization.

`OpenDSS-master/` and `dss_capi-master/` are read-only references and are not part of the project.
