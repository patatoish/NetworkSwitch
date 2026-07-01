"""Resolve app paths for dev runs and PyInstaller builds."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    if is_frozen():
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


def resource_dir() -> Path:
    if is_frozen():
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent


def windivert_dir() -> Path:
    bundled = resource_dir() / "windivert"
    if bundled.is_dir():
        return bundled
    return app_dir() / "windivert"


def config_path() -> Path:
    target = app_dir() / "config.json"
    if not target.exists() and is_frozen():
        bundled = resource_dir() / "config.json"
        if bundled.exists():
            shutil.copy2(bundled, target)
    return target
