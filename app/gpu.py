"""CUDA DLL 경로 등록. ctranslate2(faster-whisper)를 import하기 전에 호출한다."""
from __future__ import annotations

import os
import sys
from pathlib import Path

_done = False


def register_cuda_dlls() -> None:
    global _done
    if _done or sys.platform != "win32":
        return
    _done = True
    roots: list[Path] = []
    base = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False) else None
    if base:
        roots.append(base / "nvidia")
    for p in sys.path:
        cand = Path(p) / "nvidia"
        if cand.is_dir():
            roots.append(cand)
    for root in roots:
        for bin_dir in root.glob("*/bin"):
            try:
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
            except OSError:
                pass
