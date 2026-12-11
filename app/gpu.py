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
    if getattr(sys, "frozen", False):
        # exe 배포본: GPU 추가 파일을 풀면 실행 파일 옆 cuda\ 폴더에 DLL이 들어온다
        exe_cuda = Path(sys.executable).parent / "cuda"
        if exe_cuda.is_dir():
            _add(exe_cuda)
        roots.append(Path(getattr(sys, "_MEIPASS", "")) / "nvidia")
    for p in sys.path:
        cand = Path(p) / "nvidia"
        if cand.is_dir():
            roots.append(cand)
    for root in roots:
        for bin_dir in root.glob("*/bin"):
            _add(bin_dir)


def _add(d: Path) -> None:
    try:
        os.add_dll_directory(str(d))
        os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
    except OSError:
        pass
