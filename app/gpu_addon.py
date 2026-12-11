"""GPU 가속 추가 파일(CUDA 라이브러리 + 큰 음성 인식 모델)을 앱 안에서 받아 설치한다.

exe 배포본에만 해당한다. 받을 파일 목록과 SHA-256은 빌드 때 실행 파일 옆 gpu_addons.json에 기록되며,
같은 버전의 GitHub 릴리스에서 받는다. 사용자 정보는 보내지 않는다(단순 파일 다운로드).
"""
from __future__ import annotations

import hashlib
import json
import logging
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .paths import app_root, models_dir
from .version import REPO, VERSION

log = logging.getLogger(__name__)
CREATE_NO_WINDOW = 0x08000000
ZIP_ROOT = "MockInterview/"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def manifest() -> dict | None:
    p = app_root() / "gpu_addons.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def installed() -> bool:
    return (app_root() / "cuda" / "cublasLt64_12.dll").exists() and \
        (models_dir() / "whisper-large-v3-turbo" / "model.bin").exists()


def has_nvidia() -> bool:
    """NVIDIA 드라이버가 깔려 있고 그래픽카드가 보이면 True. (nvidia-smi는 드라이버와 함께 설치된다)"""
    try:
        r = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=8,
                           creationflags=CREATE_NO_WINDOW)
        return r.returncode == 0 and "GPU" in r.stdout
    except (OSError, subprocess.SubprocessError):
        return False


def offer_available() -> bool:
    """첫 화면에 'GPU 가속 받기'를 보여 줄지."""
    return is_frozen() and manifest() is not None and not installed() and has_nvidia()


def total_size(m: dict) -> int:
    return sum(int(f["size"]) for f in m["files"])


class AddonInstaller(QThread):
    progress = Signal(int, str)  # 0~1000, 메시지
    done = Signal()
    failed = Signal(str)

    def __init__(self, m: dict):
        super().__init__()
        self.m = m
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def run(self):
        tmp = app_root() / "_download"
        try:
            tmp.mkdir(exist_ok=True)
            total = total_size(self.m)
            got = 0
            ver = self.m.get("version", VERSION)
            for f in self.m["files"]:
                name, size, sha = f["name"], int(f["size"]), f["sha256"]
                url = f"https://github.com/{REPO}/releases/download/v{ver}/{name}"
                dst = tmp / name
                log.info("GPU 추가 파일 받기: %s", url)
                base = got
                self._download(url, dst, size, lambda n: self.progress.emit(
                    int(900 * (base + n) / max(1, total)),
                    f"받는 중  {(base + n) / 1024**3:.2f} / {total / 1024**3:.2f} GB"))
                got += size
                h = hashlib.sha256()
                with open(dst, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                if dst.stat().st_size != size or h.hexdigest() != sha:
                    raise RuntimeError(f"{name} 파일이 손상되었습니다. 다시 시도해 주세요.")
            for i, f in enumerate(self.m["files"]):
                self.progress.emit(900 + int(100 * i / len(self.m["files"])), f"설치 중  {f['name']}")
                self._extract(tmp / f["name"])
            self.progress.emit(1000, "설치를 마쳤습니다")
            self.done.emit()
        except PermissionError:
            log.exception("GPU addon install failed")
            self.failed.emit(f"{app_root()} 폴더에 쓸 수 없습니다. 앱 폴더를 문서나 바탕화면처럼 쓰기 가능한 곳으로 옮겨 주세요.")
        except Exception as e:  # noqa: BLE001
            log.exception("GPU addon install failed")
            self.failed.emit(str(e) or e.__class__.__name__)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _download(self, url: str, dst: Path, size: int, on_bytes) -> None:
        """끊기면 받은 데까지 이어서(Range) 다시 요청한다. 연속 실패 8번이면 포기."""
        fails = 0
        dst.write_bytes(b"")
        while True:
            have = dst.stat().st_size
            if have >= size:
                return
            if self.cancelled:
                raise RuntimeError("취소했습니다")
            req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
            try:
                with urllib.request.urlopen(req, timeout=60) as r, open(dst, "ab") as out:
                    if have and r.status != 206:  # 이어받기를 지원하지 않으면 처음부터
                        out.truncate(0)
                        have = 0
                    while True:
                        if self.cancelled:
                            raise RuntimeError("취소했습니다")
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        out.write(chunk)
                        have += len(chunk)
                        fails = 0
                        on_bytes(have)
            except RuntimeError:
                raise
            except Exception as e:  # noqa: BLE001  연결 끊김·시간 초과
                fails += 1
                log.warning("다운로드 끊김 (%d/8) at %d/%d: %s", fails, dst.stat().st_size, size, e)
                if fails >= 8:
                    raise RuntimeError("인터넷 연결이 계속 끊겨 받지 못했습니다. 잠시 뒤 다시 시도해 주세요.") from e
                time.sleep(min(30, 2 ** fails))
                continue
            if dst.stat().st_size < size:
                fails += 1
                log.warning("다운로드가 일찍 끝남 (%d/8) at %d/%d", fails, dst.stat().st_size, size)
                if fails >= 8:
                    raise RuntimeError("인터넷 연결이 계속 끊겨 받지 못했습니다. 잠시 뒤 다시 시도해 주세요.")
                time.sleep(min(30, 2 ** fails))

    @staticmethod
    def _extract(zpath: Path):
        root = app_root().resolve()
        with zipfile.ZipFile(zpath) as z:
            for info in z.infolist():
                name = info.filename
                if not name.startswith(ZIP_ROOT) or info.is_dir():
                    continue
                target = (root / name[len(ZIP_ROOT):]).resolve()
                if root not in target.parents:  # zip 경로 조작 방지
                    raise RuntimeError(f"잘못된 경로: {name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
