"""Load bundled WinDivert DLL for pydivert."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from app_paths import is_frozen, windivert_dir

_configured = False


def setup_windivert() -> Path:
    global _configured

    folder = windivert_dir()
    dll = folder / "WinDivert.dll"
    sys_file = folder / "WinDivert64.sys"

    if not dll.is_file():
        raise FileNotFoundError(
            f"WinDivert.dll not found in {folder}. "
            "Re-run build.bat or copy the windivert folder next to the exe."
        )

    if sys_file.is_file() and is_frozen():
        # Driver must sit beside the DLL for WinDivert to load it from the bundle.
        runtime = Path(sys.executable).parent / "windivert"
        runtime.mkdir(exist_ok=True)
        for name in ("WinDivert.dll", "WinDivert64.sys"):
            src = folder / name
            dst = runtime / name
            if src.is_file() and (not dst.exists() or src.stat().st_mtime > dst.stat().st_mtime):
                import shutil

                shutil.copy2(src, dst)
        folder = runtime
        dll = folder / "WinDivert.dll"

    os.add_dll_directory(str(folder))
    os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")

    _configured = True
    return dll
