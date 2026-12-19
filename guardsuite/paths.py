from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor"
STATIC = Path(__file__).resolve().parent / "static"
MIGRATIONS = ROOT / "migrations"


def ensure_engine_paths() -> None:
    for path in (VENDOR / "leakguard", VENDOR / "kycguard", VENDOR / "amlguard"):
        text = str(path)
        if text not in sys.path:
            sys.path.insert(0, text)
