"""카메라·마이크 없이 면접 화면을 돌리며 키 입력을 시뮬레이션한다. 멈춤(hang) 재현용."""
import faulthandler
import sys
import threading
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import app.ui.interview_page as ip
from app.capture.camera import FrameAnalysisThread
from app.parsing.base import Question


class FakeCam(QThread):
    frame_ready = Signal(QImage)
    error = Signal(str)
    opened = Signal(int, int, float)

    def __init__(self, index=0, **kw):
        super().__init__()
        self.analyzer = FrameAnalysisThread(enabled=False)
        self.analyzer.start()
        self._run = True
        self._rec = None
        self.mirror_preview = True
        self.preview_size = (960, 540)
        self.preview_free = threading.Event()
        self.preview_free.set()

    def run(self):
        img = QImage(640, 360, QImage.Format.Format_RGB888)
        img.fill(Qt.GlobalColor.darkGray)
        while self._run:
            self.frame_ready.emit(img)
            time.sleep(1 / 30)

    def begin_record(self, path, t0, bucket):
        self._rec = Path(path)
        self._rec.write_bytes(b"")

    def end_record(self):
        return 0

    def stop(self):
        self._run = False
        self.wait(2000)


class FakeAudio:
    def __init__(self, device=None):
        self.level = 0.3

    def start(self):
        pass

    def stop(self):
        pass

    def begin(self, t0):
        self.t0 = t0

    def end(self, path, t1):
        import soundfile as sf
        sf.write(str(path), np.zeros(int((t1 - self.t0) * 16000) + 1, np.float32), 16000)
        return t1 - self.t0


if "--real" not in sys.argv: ip.CameraThread = FakeCam
if "--real" not in sys.argv: ip.AudioRecorder = FakeAudio
if "--real" not in sys.argv: ip.mux = lambda v, a, o: True
_Orig = ip.Speaker


class MutedSpeaker(_Orig):
    def __init__(self, rate=0.0):
        super().__init__(rate)
        for e in (self._ko, self._en):
            if e:
                e.setVolume(0.0)


if "--real" not in sys.argv: ip.Speaker = MutedSpeaker

faulthandler.dump_traceback_later(int(sys.argv[2]) if len(sys.argv) > 2 else 60, exit=True)
app = QApplication([])
from PySide6.QtWidgets import QMainWindow, QStackedWidget
win = QMainWindow(); stack = QStackedWidget(); win.setCentralWidget(stack)
from app.ui.prepare_page import PreparePage
stack.addWidget(PreparePage())
page = ip.InterviewPage()
stack.addWidget(page); stack.setCurrentWidget(page)
win.resize(1280, 820)
win.show()
t0 = time.time()


_lag = {"last": time.perf_counter(), "max": 0.0}


def _lag_tick():
    now = time.perf_counter()
    _lag["max"] = max(_lag["max"], now - _lag["last"] - 0.1)
    _lag["last"] = now


def _lag_report():
    print(f"           [GUI 최대 지연 {_lag['max'] * 1000:.0f}ms]", flush=True)
    _lag["max"] = 0.0


def log(m):
    print(f"{time.time() - t0:6.2f} [{page.state:6}] {m}", flush=True)


orig_set = ip.InterviewPage.__setattr__


def trace(self, k, v):
    if k == "state" and getattr(self, "state", None) != v:
        print(f"{time.time() - t0:6.2f}   state {getattr(self, 'state', None)} -> {v}", flush=True)
    orig_set(self, k, v)


ip.InterviewPage.__setattr__ = trace
page.finished.connect(lambda d: (log(f"FINISHED {d}"), app.quit()))
page.aborted.connect(lambda: (log("ABORTED"), app.quit()))

qs = [Question(text="첫 번째 본질문입니다. 지원 동기를 말씀해 주세요?", followups=["꼬리질문 하나?"]),
      Question(text="두 번째 질문, 협업 경험은?"),
      Question(text="세 번째 질문, 입사 후 포부는?")]
settings = {"answer_sec": 8, "prep_sec": 2, "follow_prob": 100, "calibrate": "--calib" in sys.argv, "overlay": True,
            "tts_rate": 0, "mirror": True, "sessions_dir": sys.argv[1]}
page.start(qs, settings, "harness")

script = [(float(x.split(":")[0]), x.split(":")[1]) for x in sys.argv[3].split(",")] if len(sys.argv) > 3 else []
for at, key in script:
    k = {"space": Qt.Key.Key_Space, "n": Qt.Key.Key_N, "a": Qt.Key.Key_A, "enter": Qt.Key.Key_Return, "g": Qt.Key.Key_G}[key]
    def press(k=k, key=key):
        log(f"KEY {key}")
        w = QApplication.focusWidget() or win
        QTest.keyClick(w, k)
    QTimer.singleShot(int(at * 1000), press)
_lt = QTimer(); _lt.setInterval(100); _lt.timeout.connect(_lag_tick); _lt.start()
_lr = QTimer(); _lr.setInterval(3000); _lr.timeout.connect(_lag_report); _lr.start()
app.exec()
log("event loop ended")
