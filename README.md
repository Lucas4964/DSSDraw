# dssdraw (working name)

Graphical editor and visualizer for OpenDSS, where the **official EPRI OpenDSS engine (11.x) is the single source of truth**.
The approved plan describes the architecture and the roadmap (M0 to M9).

## Run
```
python -m dssdraw [path\to\Master.dss]
```
The app opens the master, draws the circuit, and inspects every engine property of any object, showing the file and line where it was defined. It then solves on a separate study engine and colours the diagram by voltage or loading. It also has a native OpenDSS console.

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
| M9 Scale and distribution | Next |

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
  - **Property panel:** editable generic panel with editors chosen by type (enum, Yes/No, references to objects, text for buses, arrays and numbers) and a winding selector for per-winding properties. Edits rejected by the engine are rolled back.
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

## Tests
```
python -m pytest tests                 # everything (~1.5 min)
python -m pytest tests/compat          # native Compile vs replay, parser parity, provenance
python -m pytest tests -m perf -s      # performance budgets
python tools/capi_hints.py             # regenerate the DSS C-API type hints
```

## Engine facts measured on OpenDSS 11.0.0.1 (not in the 2017 source tree)
- **Errors that abort a script:** errors reported through `DoErrorMsg` (for example 303 bad value, 906 second circuit) abort the rest of the script. `DoSimpleMsg` errors do not.
- **Bad numeric arrays:** a non-numeric element in a numeric array or matrix is undefined behaviour. The native run sometimes aborts silently and sometimes hangs. dssdraw never sends such a value to the engine.
- **How lines are read:** only LF ends a line, and a lone CR does not. Ctrl+Z at the start of a line ends the file. A UTF-8 BOM is not stripped.
- **Engine crashes:** `New ESPVLControl.x` always crashes the engine. `NodeOrder` of a disabled element is an access violation.
- **Registry:** the engine writes `HKCU\Software\OpenDSS\MainSect` during `Compile` and at unload. Workers restore it after every call and exit without DLL finalization.

`OpenDSS-master/` and `dss_capi-master/` are read-only references and are not part of the project.
