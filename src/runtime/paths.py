from __future__ import annotations

import os
import sys
from pathlib import Path


def resolve_app_root(module_file: str | Path | None = None) -> Path:
    """Return the writable runtime root for source and PyInstaller runs."""
    home = os.getenv("ARE_HOME", "").strip()
    if home:
        return Path(home).expanduser().resolve()

    if getattr(sys, "frozen", False):
        program = Path(sys.executable).resolve().parent
        marker = program / "are-data.path"
        try:
            location = marker.read_text(encoding="utf-8-sig").strip()
        except FileNotFoundError:
            return program  # Portable ZIP, no installation marker.
        if not Path(location).is_absolute() or "\n" in location:
            raise RuntimeError("Ungültiger Datenordner in are-data.path. Setup erneut ausführen.")
        return Path(location).resolve()

    if module_file is not None:
        return Path(module_file).resolve().parent

    return Path.cwd().resolve()
