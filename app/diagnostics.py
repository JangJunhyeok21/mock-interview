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


def run_selftest(out: Path) -> int:
    """배포본 점검: 창을 띄우지 않고 핵심 모듈·모델·장치 목록을 확인해 out에 결과를 쓴다. 실패 수를 돌려준다."""
    import os
    import traceback

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    lines: list[str] = []
    fails = 0

    def check(name, fn):
        nonlocal fails
        t = time.perf_counter()
        try:
            r = fn()
            lines.append(f"[OK]   {name} ({time.perf_counter() - t:.1f}s) {r or ''}")
        except Exception:  # noqa: BLE001
            fails += 1
            lines.append(f"[FAIL] {name}\n{traceback.format_exc()}")

    def models():
        from .paths import models_dir

        d = models_dir()
        need = ["face_landmarker.task", "pose_landmarker_lite.task"]
        missing = [n for n in need if not (d / n).exists()]
        if missing:
            raise FileNotFoundError(f"{d}: {missing}")
        return ", ".join(sorted(p.name for p in d.iterdir()))

    def face():
        import numpy as np

        from .analysis.face import FrameAnalyzer

        fa = FrameAnalyzer(use_pose=True)
        f = fa.process(np.zeros((360, 640, 3), dtype=np.uint8), 0.0)
        fa.close()
        return f"face={f.face}"

    def stt():
        import numpy as np

        from .analysis.stt import SpeechRecognizer
        from .gpu import register_cuda_dlls

        register_cuda_dlls()
        r = SpeechRecognizer(prefer_gpu=True)
        m = r.load()
        list(m.transcribe(np.zeros(16000, dtype=np.float32), language="ko")[0])
        return r.device

    def voice():
        import numpy as np
        import parselmouth

        snd = parselmouth.Sound(np.sin(np.linspace(0, 2 * np.pi * 150, 16000)), 16000)
        return f"pitch frames={snd.to_pitch().n_frames}"

    def ffmpeg():
        import subprocess

        from .capture.muxer import CREATE_NO_WINDOW, ffmpeg_exe

        r = subprocess.run([ffmpeg_exe(), "-version"], capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
        return r.stdout.splitlines()[0] if r.returncode == 0 else f"exit {r.returncode}"

    def parsing():
        from .parsing.rules import parse_file
        from .paths import app_root

        qs = parse_file(app_root() / "examples" / "question_template.md")
        return f"{len(qs)} questions"

    def resources():
        from .report.build import build_report  # noqa: F401  템플릿 경로 확인용
        from .paths import resource_root
        from .scoring.rules import load_thresholds

        th = load_thresholds()
        tpl = resource_root() / "report" / "template.html.j2"
        if not tpl.exists():
            raise FileNotFoundError(tpl)
        return f"thresholds groups={len(th)}"

    def ui():
        from PySide6.QtTextToSpeech import QTextToSpeech
        from PySide6.QtWidgets import QApplication

        from .ui.main_window import MainWindow
        from .ui.style import apply_theme, fonts

        app = QApplication.instance() or QApplication([])
        apply_theme(app)
        w = MainWindow()
        w.close()
        return f"tts={QTextToSpeech.availableEngines()} fonts={fonts()}"

    for name, fn in (("모델 파일", models), ("얼굴·자세 분석(MediaPipe)", face), ("음성 인식(faster-whisper)", stt),
                     ("음성 분석(Praat)", voice), ("ffmpeg", ffmpeg), ("질문 파일 읽기", parsing),
                     ("리포트 템플릿·기준값", resources), ("화면(Qt)·음성 합성", ui)):
        check(name, fn)
    lines.append(f"\n결과: {'통과' if not fails else f'실패 {fails}개'}")
    out.write_text("\n".join(lines), encoding="utf-8")
    return fails
