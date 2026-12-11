"""카메라 스레드: 미리보기, 벽시계 동기 녹화, 프레임 분석 큐."""
from __future__ import annotations

import logging
import queue
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

log = logging.getLogger(__name__)


class FrameAnalysisThread(threading.Thread):
    """MediaPipe는 생성한 스레드에서만 쓴다."""

    def __init__(self, enabled: bool = True):
        super().__init__(daemon=True)
        self.q: queue.Queue = queue.Queue(maxsize=4)
        self.enabled = enabled
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._buckets: dict[str, list] = {}
        self._active: str | None = None
        self.latest = None
        self.ready = threading.Event()
        self.error: str | None = None

    def run(self):
        if not self.enabled:
            self.ready.set()
            return
        try:
            from ..analysis.face import FrameAnalyzer

            fa = FrameAnalyzer(use_pose=True)
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            log.exception("FrameAnalyzer init failed")
            self.ready.set()
            return
        self.ready.set()
        while not self._stop.is_set():
            try:
                t, rgb, bucket = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                feat = fa.process(rgb, t)
            except Exception:  # noqa: BLE001
                log.exception("frame analysis failed")
                continue
            self.latest = feat
            if bucket:
                with self._lock:
                    self._buckets.setdefault(bucket, []).append(feat)
        fa.close()

    def push(self, t: float, rgb: np.ndarray):
        if not self.enabled or self.error:
            return
        try:
            self.q.put_nowait((t, rgb, self._active))
        except queue.Full:
            pass

    def set_bucket(self, name: str | None):
        self._active = name

    def take(self, name: str) -> list:
        # 큐에 남은 프레임 처리 대기
        deadline = time.time() + 2.0
        while not self.q.empty() and time.time() < deadline:
            time.sleep(0.02)
        time.sleep(0.05)
        with self._lock:
            return self._buckets.pop(name, [])

    def stop(self):
        self._stop.set()


class CameraThread(QThread):
    frame_ready = Signal(QImage)
    error = Signal(str)
    opened = Signal(int, int, float)

    def __init__(self, index: int = 0, width: int = 1280, height: int = 720, analyze: bool = True):
        super().__init__()
        self.index = index
        self.req_w, self.req_h = width, height
        self.fps = 30.0
        self._run = True
        self._lock = threading.Lock()
        self._writer: cv2.VideoWriter | None = None
        self._rec_t0 = 0.0
        self._written = 0
        self.size = (width, height)
        self.analyzer = FrameAnalysisThread(enabled=analyze)
        self._analyze_every = 2
        self._n = 0
        self.mirror_preview = True
        # 미리보기: 화면이 이전 프레임을 다 그린 뒤에만 다음 프레임을 보낸다(대기열 폭주 방지)
        self.preview_size = (960, 540)
        self.preview_free = threading.Event()
        self.preview_free.set()

    def run(self):
        self.analyzer.start()
        cap = cv2.VideoCapture(self.index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap = cv2.VideoCapture(self.index)
        if not cap.isOpened():
            self.error.emit(f"카메라 {self.index}번을 열 수 없습니다.")
            return
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.req_w)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.req_h)
        cap.set(cv2.CAP_PROP_FPS, 30)
        ok, frame = cap.read()
        if not ok:
            self.error.emit("카메라 영상을 받지 못했습니다.")
            cap.release()
            return
        h, w = frame.shape[:2]
        self.size = (w, h)
        f = cap.get(cv2.CAP_PROP_FPS)
        self.fps = float(f) if f and 5 <= f <= 60 else 30.0
        self.opened.emit(w, h, self.fps)
        while self._run:
            ok, frame = cap.read()
            if not ok:
                time.sleep(0.01)
                continue
            now = time.perf_counter()
            with self._lock:
                if self._writer is not None:
                    target = int((now - self._rec_t0) * self.fps) + 1
                    while self._written < target:
                        self._writer.write(frame)
                        self._written += 1
            self._n += 1
            if self._n % self._analyze_every == 0:
                small = cv2.resize(frame, (640, int(640 * h / w)))
                self.analyzer.push(now, cv2.cvtColor(small, cv2.COLOR_BGR2RGB))
            if self.preview_free.is_set():
                pw, ph = self.preview_size
                scale = min(pw / w, ph / h, 1.0)
                dw, dh = max(2, int(w * scale)), max(2, int(h * scale))
                disp = cv2.resize(frame, (dw, dh), interpolation=cv2.INTER_AREA) if scale < 1.0 else frame
                if self.mirror_preview:
                    disp = cv2.flip(disp, 1)
                rgb = np.ascontiguousarray(cv2.cvtColor(disp, cv2.COLOR_BGR2RGB))
                img = QImage(rgb.data, dw, dh, 3 * dw, QImage.Format.Format_RGB888).copy()
                self.preview_free.clear()
                self.frame_ready.emit(img)
        with self._lock:
            if self._writer is not None:
                self._writer.release()
                self._writer = None
        cap.release()
        self.analyzer.stop()

    def begin_record(self, path: str | Path, t0: float, bucket: str):
        with self._lock:
            w, h = self.size
            self._writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), self.fps, (w, h))
            self._rec_t0 = t0
            self._written = 0
        self.analyzer.set_bucket(bucket)

    def end_record(self) -> int:
        with self._lock:
            n = self._written
            if self._writer is not None:
                self._writer.release()
                self._writer = None
        self.analyzer.set_bucket(None)
        return n

    def stop(self):
        self._run = False
        self.wait(3000)
