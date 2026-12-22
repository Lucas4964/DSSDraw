# dssdraw (working name)

Graphical editor and visualizer for OpenDSS, where the **official EPRI OpenDSS engine (11.x) is the single source of truth**.
The approved plan describes the architecture and the roadmap (M0 to M9).

## Run
```
python -m dssdraw [path\to\Master.dss]
```
The app opens the master, draws the circuit, and inspects every engine property of any object, showing the file and line where it was defined. It then solves on a separate study engine and colours the diagram by voltage or loading. It also has a native OpenDSS console.

## From nothing to a result
1. **New...** (Ctrl+N) asks for the source voltage, the frequency, the short-circuit power and the **voltage bases** (one line-to-line voltage for each level, such as `13.8 0.38`), and then for the file.
2. Draw transformers (**T**), lines (**L**) and loads (**O**), with the phases of the **A B C N** buttons. A new element starts with the kV of its bus.
3. Double click an element to fill in its data; **OK** takes it to the circuit.
4. **F5** solves, and the colours of the diagram show the voltages. With **Labels** on **Values**, it also writes the voltages, powers and loadings.

If a bus has no voltage base, or a transformer has a voltage that is not among the bases, a yellow line above the diagram says so: OpenDSS cannot give the right voltage in pu there. **Circuit settings...** opens the window that solves it: **Suggest** adds the missing voltages, and OK is one step to undo. The same window changes the source and the frequency of any circuit.

## Using the diagram
| Action | How |
|---|---|
| Pan | Drag with the right or middle button, hold Space and drag, or use the **Pan** button or the arrow keys |
| Zoom | Mouse wheel, at the cursor |
| See everything | **F** or the **Fit** button |
| Read the diagram | **Labels** in the toolbar: **Names**; **Values** (after **Solve**, F5: voltage in pu, power and loading); **Phases**; **None** |
| Find an element | Choose it in the **Explorer**: the diagram goes to it, and comes nearer if it is too small to be seen |
| Select | Click a symbol, a bus or a line; the pointer highlights what a click takes. Click again at the same point for the next thing under it |
| See and edit properties | Double click a symbol, a line or a bus, or right click it and choose **Properties**. Objects that are not on the diagram (LineCode, LoadShape...) open the same way from the Explorer |
| Move | Drag a symbol or a bus: the wires follow. Shift + drag a bus carries its loads and sources along |
| Move a group | Drag a rectangle from an empty place, then drag any of the selected symbols |
| Draw lines | **L** or the **Line** button, then click bus after bus (or empty space, for a new bus): each line starts at the end of the last one. Right click or Enter ends the sequence, Esc leaves the tool. Dragging from bus to bus also works |
| Draw a transformer | **T**, then click two buses, or drag from one to the other |
| Draw a load, generator, capacitor or reactor | **O**, **G**, **C** or **R**, then click a bus. Press on the bus and drag to choose where the symbol goes |
| Choose the phases | **A**, **B**, **C** and **N** in the toolbar, before drawing. A line gets one conductor for each letter. For the other elements, one phase goes to the ground, two are one phase between them (such as B-C), and N connects to the neutral conductor instead of the ground |
| Change a connection | Right click the element and choose **Connection...**: bus, phases, wye or delta and kV of each terminal or winding. OK is one step to undo |
| Reconnect | Select an element and drag the small square at one of its terminals to another bus. It keeps its phases |
| Any other class | Double click it in the **Library**, with a circuit open. Data (WireData, LineCode, LoadShape...) is not on the diagram: it is created at once and its properties open, to be filled in |
| Change values | In the properties, click a white cell and type; Enter goes to the next one. **OK** puts everything in the circuit as one step to undo, **Cancel** (or Esc) drops it |
| Fill in a curve or a matrix | Open its properties and click **Edit values...** (LoadShape, PriceShape, TShape, XYcurve, TCC_Curve, Spectrum and LineCode) |
| Undo / redo | Ctrl+Z / Ctrl+Y |

The properties are one floating window, laid out like the component dialog of ATPDraw: the data on the left, the connections (terminal or winding, phases, bus) on the right, with one value column per winding for transformers. **Essentials** shows the main properties of the class and those the script sets; **All** shows every property and its default. After a solve, an **Operating** column appears if some value is not the one defined (a regulator moved a tap, for example). Hover the title to see the file and line where the object is defined.

Typed values wait in the window, in blue, until **OK**. Going to another element, solving, saving or closing the circuit takes them first, so they are not lost; Ctrl+Z takes back the last one. If OpenDSS refuses them, nothing changes and the window says why, with the values still there.

The window follows the selection and opens again where it was left. **Dock on the right** keeps it at the side of the main window instead, and **Float** undoes that; the choice is remembered. The right-click menu also has Copy, Delete and, for lines, Split line.

**Edit values...** opens a grid that works like a spreadsheet: type, Enter goes down, Ctrl+C / Ctrl+V to and from Excel (a decimal comma is fine), Ctrl+Z. **Import CSV...** takes a column of values, or the hour and the values. The curve is drawn beside it, and only **OK** changes the circuit, as a single step to undo. For a LoadShape, the interval is the time between rows; with 0, each row has its own hour.

While drawing, the nearest bus attracts the pointer and a label tells whether a click uses it or creates a new one. Dashed orange elements are waiting for OpenDSS; drawing can go on meanwhile. The one-letter shortcuts work while the diagram has the focus (**S** selects, **H** pans).

The diagram shows how things are connected: the letters beside a line or a symbol are the phases it uses (three phases have no letters), thicker lines have more phases, and transformer windings with two or more phases carry the wye or delta sign, with the ground when the neutral goes to it. `A/AB` is a transformer with phase A on one side and A-B on the other. With **Names**, the phases come after the name: `646 (BC)`.

With **Values**, a bus shows its voltage, or the lowest and the highest phase if they differ (`0.965–1.040 pu`). A line or a transformer shows the power that enters it and how loaded it is, a load what it takes, a source or a generator what it gives, and a capacitor its kvar. An edit takes the values away until the next solution. Texts and signs that do not fit are left out; zoom in to see them.

If a value in the script is a variable (`@kw`) or an expression, dssdraw asks before putting a plain value in its place.

Moving things never changes the `.dss` files: positions are stored in `<master>.dssdraw.json`.

### Your work is safe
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
  - PyQt6 UI with library, explorer, generic property panel (Defined vs Operating values), canvas, console, messages and results.
  - Measured on the 8500-node feeder: opens in 1.7 s, renders a frame in 2.3 ms, picks in 0.1 ms.

- **M4 (transactions)**
  - Intents (SetProperty, Create, Delete, SetOption, RawText) become reversible byte edits of the .dss files: the last writer token is edited in place, new properties are appended, and overrides are inserted after BatchEdit/Disable.
  - Planning also covers per-winding properties, insert-before order rules, continuation lines, read-only external files, and `@var`/RPN protection.
  - Every transaction rebuilds the engine from the in-memory document (overlay), rolls back on engine errors and verifies the resulting value.
  - Undo/redo replay exact bytes.
  - Tested on random edits: the saved files reproduce the Model engine state and run identically in a native Compile, and undoing everything restores bytes and state.
- **M5 (editing UI)**
  - **Property panel:** editable generic panel with editors chosen by type (enum, Yes/No, references to objects, text for buses, arrays and numbers). Edits rejected by the engine are rolled back.
  - **Script tab:** syntax highlighting and per-line engine diagnostics. Edits commit as transactions after 1 s idle, on focus-out or with Ctrl+Enter. Untouched lines keep their exact bytes and line endings.
  - **Console:** commands that change the circuit are journaled into the master before the first tail command (undoable). Queries run on the study engine.
  - **Actions:** Undo/Redo/Save with dirty title and close prompt. Only new errors and abort changes are reported.

- **M6 (graphical editing)**
  - **Canvas tools:**
    - Place elements from the Library with clicks on buses or empty space (new buses named automatically or typed); controls/meters attach to an element; definition objects are created directly.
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
  - **Properties window** (`ui/property_panel.py`): floating by default, or docked by choice. Two tables driven by the schema serve every class; the short lists of **Essentials** are the only hand-written part (`[[essentials]]` in `schema/curated/properties.toml`, checked against the engine by a test). The values of each winding are read by moving the `wdg` selector of the Model engine and putting it back. Copy, Delete and Split act on what was clicked, even while the engine is still answering. The Default column is drawn in the theme's secondary colour, in italics when the default is not a fixed value. Preferences are kept in `QSettings` (`ui/settings.py`; `DSSDRAW_SETTINGS` names an .ini file to use instead).
  - **Nothing is lost** (`project/session.py`, `ui/recovery.py`, `ui/errors.py`): the document is what is in memory, and a file that another program changed goes to the engine from there until the user decides. If the engine stops during an edit, an undo or a redo, the text and the history go back together and another engine is built. The recovery copy is written 1.5 s after a change (less often on large circuits), in `%LOCALAPPDATA%\dssdraw\recovery`; a lock keeps two windows with the same circuit from sharing it. `DSSDRAW_DATA` names another folder for the log and the copies.
  - **New circuit and Circuit settings** (`project/circuit.py`, `ui/circuit_dialog.py`): the file is a plain script (`Set DefaultBaseFrequency`, `New Circuit`, `Set VoltageBases`, `CalcVoltageBases`, `Solve`), and new elements go in before the bases. In an open circuit, the frequency is written before `New Circuit` and `CalcVoltageBases` before the final `Solve`. An existing file is never replaced.
  - **Connections** (`project/connection.py`, `ui/connection_dialog.py`, `viz/handles.py`): a connection is only a bus specification (`bus.1.2.3`), and what its nodes mean depends on the class: conductors of a line, conductors with the return in the same terminal (loads, windings, capacitors in delta), or a second terminal for the return (sources, faults, capacitors in wye). Nodes are written only when they differ from what OpenDSS does by itself, and a kV that was from phase to phase becomes phase to ground, or the opposite, when the connection changes so. The rules were checked against the node order of the engine for each choice of phases.
  - **Signs and letters** (`viz/symbols.py`, `viz/labels.py`): wye, delta and ground come from the engine with the topology. A capacitor or a reactor shows the ground only if it is connected to it. For loads, wye or delta is in the properties, not on the diagram.
  - **Labels** (`viz/labels.py`): each text takes the first free place around what it names, not over a symbol, a bus or another text, and over a line only if there is no other place. The places are chosen for the view and a margin around it, and kept while panning and dragging. On IEEE 8500, choosing them takes up to about 40 ms, at a zoom step or when the view leaves that margin.
  - **Voltages in pu:** OpenDSS gives volts where a bus has no base; those buses are now unknown (grey), not an overvoltage. The levels of the circuit (sources and transformer windings, line to line) are compared with the bases after each solution, with a tolerance of 5%.
  - **Decimal comma:** the number cells of the properties take `0,38`. OpenDSS itself would read 38.
  - **Fit stays fitted:** after **Fit**, the whole circuit stays in view when the diagram changes size, until a pan or a zoom.
  - **Speed:** the renderer hands numpy memory to Qt without conversion. At any zoom, a frame takes up to 25 ms and a drag step up to 33 ms on the 100k-element feeder; on IEEE 8500, up to 7 ms and 9 ms. (Earlier figures for zoomed-in views were too low: that measurement left the symbols and bus markers out.)
  - **Repainting parts:** what is left out when there is too much to draw is decided for the whole view, so the part Qt repaints under the pointer or while panning looks like the rest. The wire of a load stays visible when its symbol is out of view.
  - **Results stay after a move:** layout-only edits no longer discard the results, the colours or the study engine.

## Known gaps and next steps
- **The packaged build was not produced or tested here** (PyInstaller is not installed in this environment), so "runs on a clean machine" is still unverified.
- **Geographic edits** (moving a bus rewriting its BusCoords row) are not implemented: moves go to the sidecar layout only.
- **Flattened single-file export** is not implemented; the engine's Save Circuit export is available.
- **Iterator properties** such as LineGeometry `cond=` are not editable per conductor in the panel. Use the script editor or the console; `wdg=` is handled.
- **`New ESPVLControl` crashes OpenDSS 11.0.0.1** (engine bug). The class is shown as unsupported.

## Tests
```
python -m pytest tests                 # everything (~4 min)
python -m pytest tests/compat          # native Compile vs replay, parser parity, provenance
python -m pytest tests -m perf -s      # performance budgets
python tools/capi_hints.py             # regenerate the DSS C-API type hints
```

## Engine facts measured on OpenDSS 11.0.0.1 (not in the 2017 source tree)
- **Errors that abort a script:** errors reported through `DoErrorMsg` (for example 303 bad value, 906 second circuit) abort the rest of the script. `DoSimpleMsg` errors do not.
- **Bad numeric arrays:** a non-numeric element in a numeric array or matrix is undefined behaviour. The native run sometimes aborts silently and sometimes hangs. dssdraw never sends such a value to the engine.
- **How lines are read:** only LF ends a line, and a lone CR does not. Ctrl+Z at the start of a line ends the file. A UTF-8 BOM is not stripped.
- **Engine crashes:** `New ESPVLControl.x` always crashes the engine. `NodeOrder` of a disabled element is an access violation.
- **One-phase capacitor on two phases:** `bus1=b.1.2 phases=1` connects phase 1 to the ground and ignores node 2, unless `conn=delta` is there. A load on the same nodes does go between the two.
- **Registry:** the engine writes `HKCU\Software\OpenDSS\MainSect` during `Compile` and at unload. Workers restore it after every call and exit without DLL finalization.

`OpenDSS-master/` and `dss_capi-master/` are read-only references and are not part of the project.
