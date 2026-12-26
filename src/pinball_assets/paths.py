"""Locate bundled resources and writable working directories, frozen or from source.

A PyInstaller build unpacks read-only resources under ``sys._MEIPASS`` and expects
writes beside the executable; a source checkout keeps everything beside ``src/``.
"""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    """True when running from a bundled executable (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def bundle_root() -> Path:
    """Read-only root that holds bundled resources such as ``data/`` and ``schemas/``."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)).resolve()
    return Path(__file__).resolve().parents[2]


def working_root() -> Path:
    """Writable root for ``output/`` and ``cache/`` (the executable's folder when frozen)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return bundle_root()


def resource_dir(name: str) -> Path:
    """Directory for a bundled resource folder by name."""
    return bundle_root() / name
