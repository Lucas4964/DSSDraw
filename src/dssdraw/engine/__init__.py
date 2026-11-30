"""Communication with the official OpenDSS engine.

The GUI process never loads the DLL: every engine lives in its own worker
process (:class:`EngineProcess`).  Workers are isolated so that a crash, a long
solve or the engine's process-global state (current directory, registry
settings) never affects the application.
"""

from .client import EngineCrashed, EngineProcess, RemoteError
from .locate import EngineBinary, EngineNotFound, locate_engine
from .protocol import Action, Profile, ReplayReport, StateDump, StatementRecord

__all__ = [
    "Action", "EngineBinary", "EngineCrashed", "EngineNotFound", "EngineProcess", "Profile",
    "RemoteError", "ReplayReport", "StateDump", "StatementRecord", "locate_engine",
]
