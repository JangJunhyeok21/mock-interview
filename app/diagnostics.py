"""로그·예외·멈춤 진단. pythonw(콘솔 없음)에서도 app.log에 남긴다."""
from __future__ import annotations

import faulthandler
import logging
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("app")


def setup_logging(log_dir: Path) -> Path:
    path = log_dir / "app.log"
    # 너무 커지면 새로 시작
    try:
        if path.exists() and path.stat().st_size > 2_000_000:
            path.replace(log_dir / "app.old.log")
    except OSError:
        pass
    handlers: list[logging.Handler] = [logging.FileHandler(path, encoding="utf-8")]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    # 다른 라이브러리가 먼저 루트 로거를 만들었어도 덮어쓴다
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers, force=True)

    def excepthook(t, v, tb):
        log.critical("처리되지 않은 예외", exc_info=(t, v, tb))

    def thread_hook(args):
        log.critical("스레드 예외 (%s)", args.thread.name if args.thread else "?",
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = excepthook
    threading.excepthook = thread_hook
    return path


class HangWatchdog:
    """GUI 스레드가 stall초 이상 응답하지 않으면 모든 스레드의 호출 스택을 hang.log에 남긴다."""

    def __init__(self, log_dir: Path, stall: float = 4.0):
        self.path = log_dir / "hang.log"
        self.stall = stall
        self.beat = time.monotonic()
        self._dumped = False
        self._fh = None

    def heartbeat(self):
        self.beat = time.monotonic()
        self._dumped = False

    def start(self, app):
        from PySide6.QtCore import QTimer

        self._timer = QTimer(app)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self.heartbeat)
        self._timer.start()
        threading.Thread(target=self._watch, name="hang-watchdog", daemon=True).start()

    def _watch(self):
        while True:
            time.sleep(1.0)
            late = time.monotonic() - self.beat
            if late > self.stall and not self._dumped:
                self._dumped = True
                try:
                    with open(self.path, "a", encoding="utf-8") as f:
                        f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} 화면이 {late:.1f}초째 응답 없음 =====\n")
                        f.flush()
                        faulthandler.dump_traceback(file=f, all_threads=True)
                    log.error("화면 응답 없음 %.1f초 — 호출 스택을 %s에 저장", late, self.path)
                except Exception:  # noqa: BLE001
                    pass
