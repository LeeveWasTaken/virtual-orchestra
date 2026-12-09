"""Finds instruments. Each folder music/instruments/<folder>/instrument.py defines

    INSTRUMENTS = {"violins": lambda **kw: Violins(**kw), ...}

and `create("violins")` returns a ready instrument. Each folder's instrument.py gets a unique module name.
Helper modules next to it are importable by plain name (the folder is put on sys.path), so they MUST carry
the folder name as a prefix (`choir_voice.py`, not `voice.py`) or two folders would shadow each other.
"""
from __future__ import annotations

import importlib.util
import sys
from functools import lru_cache

from .paths import INSTRUMENTS as INST_DIR


@lru_cache(maxsize=None)
def _load_folder(folder: str):
    path = INST_DIR / folder / "instrument.py"
    modname = f"music_instruments_{folder}"
    if str(INST_DIR / folder) not in sys.path:
        sys.path.insert(0, str(INST_DIR / folder))
    spec = importlib.util.spec_from_file_location(modname, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[modname] = mod
    spec.loader.exec_module(mod)
    return mod


def available() -> dict[str, str]:
    """instrument id -> folder, for every folder that defines INSTRUMENTS."""
    out = {}
    for d in sorted(INST_DIR.iterdir()):
        if (d / "instrument.py").exists():
            try:
                mod = _load_folder(d.name)
            except Exception as ex:  # a broken folder must not hide the others
                print(f"[registry] {d.name}: {ex}", file=sys.stderr)
                continue
            for k in getattr(mod, "INSTRUMENTS", {}):
                out[k] = d.name
    return out


def create(inst_id: str, **options):
    folder = available().get(inst_id)
    if folder is None:
        raise KeyError(f"no instrument '{inst_id}' (have {sorted(available())})")
    return _load_folder(folder).INSTRUMENTS[inst_id](**options)
