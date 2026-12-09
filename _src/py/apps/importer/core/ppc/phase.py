"""Which project phase this process works on (added 2026-11-12).

    Phase 2  (default) = ARUP Phase 2-2   -> database PPC_Soleh      (everything as before)
    Phase 1            = Phase 1 / "Phase 2.1" files on Z:\\PPC\\Global\\1-Office\\1-Phase 2.1  -> database PPC_Soleh_P1

The phase is chosen by the environment variable PPC_PHASE ('1' or '2'), set BEFORE ppc.db is imported
(the importer app sets it from its settings at start-up; the command line: `set PPC_PHASE=1` then load.py).
Phase 1 always uses its own database: PPC_DB / conn.json "database" can never point a Phase 1 run at PPC_Soleh.
"""
import os

PHASES = {      # PMS MANAGER: one company, one database
    '2': {'label': 'Soleh Iran', 'database': 'PPC_Soleh', 'root': '', 'folder_mark': '\\0'},
}
DEFAULT = '2'


def current():
    p = DEFAULT      # PMS MANAGER: one project database
    return p if p in PHASES else DEFAULT


PHASE = current()
INFO = PHASES[PHASE]
IS_P1 = PHASE == '1'


def other_phase_file(path):
    """the phase whose share folder holds this path when it is NOT the current phase, else None.
    Stops a Phase 1 file from going into the Phase 2 database and the other way round."""
    p = (path or '').replace('/', '\\').lower()
    for k, v in PHASES.items():
        if k != PHASE and v['folder_mark'] in p:
            return k
    return None
