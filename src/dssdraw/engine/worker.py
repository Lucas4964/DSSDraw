"""Engine worker process entry point.  No Qt here, ever.

Protocol over a ``multiprocessing`` duplex connection:
  request  = (request_id, method, args, kwargs)   or None to quit
  response = (request_id, True, result)           or
             (request_id, False, (exc_type, message, traceback_text))
"""

from __future__ import annotations

import multiprocessing
import threading
import traceback


def _exit_when_parent_dies() -> None:
    """Never outlive the GUI process (even if it is killed hard)."""
    parent = multiprocessing.parent_process()
    if parent is None:
        return

    def watch() -> None:
        from .watchdog import hard_exit

        multiprocessing.connection.wait([parent.sentinel])
        hard_exit(3)

    threading.Thread(target=watch, name="parent-watchdog", daemon=True).start()


def worker_main(conn, config) -> None:
    import multiprocessing.connection  # noqa: F401  (used by the watchdog)

    _exit_when_parent_dies()
    from . import registry
    from .session import RPC_METHODS, EngineSession
    from .watchdog import CommandWatchdog

    snap = config.registry_snapshot

    def undo_registry_side_effects() -> None:
        if snap is not None:
            try:
                registry.restore(snap)
            except OSError:
                pass

    send_lock = threading.Lock()

    def send(msg) -> None:
        with send_lock:
            conn.send(msg)

    watchdog = CommandWatchdog(lambda text: send((-1, False, ("EngineHang", text, ""))),
                               config.statement_timeout)
    try:
        session = EngineSession(config, watchdog=watchdog)
        undo_registry_side_effects()
    except BaseException as e:  # report startup failure, then exit
        send((0, False, (type(e).__name__, str(e), traceback.format_exc())))
        conn.close()
        from .watchdog import hard_exit

        hard_exit(2)
    send((0, True, session.info()))
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            break
        if msg is None:
            break
        rid, method, args, kwargs = msg
        if method not in RPC_METHODS:
            send((rid, False, ("AttributeError", f"unknown engine method {method!r}", "")))
            continue
        try:
            result = getattr(session, method)(*args, **kwargs)
            undo_registry_side_effects()
            send((rid, True, result))
        except BaseException as e:
            undo_registry_side_effects()
            send((rid, False, (type(e).__name__, str(e), traceback.format_exc())))
    conn.close()
    # Skip DLL finalization: it would write the engine settings to the registry.
    from .watchdog import hard_exit

    hard_exit(0)
