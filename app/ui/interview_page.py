"""면접 진행 화면."""
from __future__ import annotations

import json
import logging
import random
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..analysis.face import Baseline, is_looking, make_baseline
from ..capture.audio_recorder import AudioRecorder
from ..capture.camera import CameraThread
from ..capture.muxer import mux
from ..parsing.base import Question, to_spoken
from ..scoring.rules import load_thresholds
from ..storage.sessions import AnswerRecord, Session, new_session
from .tts import Speaker

log = logging.getLogger(__name__)


class _Bridge(QObject):
    all_saved = Signal()


class InterviewPage(QWidget):
    finished = Signal(str)  # session dir
    aborted = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("interview")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        top = QHBoxLayout()
        self.progress_lbl = QLabel("")
        self.progress_lbl.setObjectName("status")
        top.addWidget(self.progress_lbl)
        top.addStretch(1)
        self.mic = QProgressBar()
        self.mic.setRange(0, 100)
        self.mic.setTextVisible(False)
        self.mic.setFixedWidth(140)
        ml = QLabel("마이크")
        ml.setObjectName("status")
        top.addWidget(ml)
        top.addWidget(self.mic)
        root.addLayout(top)

        self.question = QLabel("")
        self.question.setObjectName("question")
        self.question.setWordWrap(True)
        self.question.setMinimumHeight(70)
        root.addWidget(self.question)

        self.video = QLabel()
        self.video.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.video.setStyleSheet("background:#000;border-radius:12px")
        root.addWidget(self.video, 1)

        self.warn = QLabel("", self.video)
        self.warn.setObjectName("warn")
        self.warn.hide()

        bottom = QHBoxLayout()
        self.status = QLabel("")
        self.status.setObjectName("status")
        bottom.addWidget(self.status, 1)
        self.timebar = QProgressBar()
        self.timebar.setTextVisible(False)
        self.timebar.setFixedWidth(320)
        bottom.addWidget(self.timebar)
        self.btn_done = QPushButton("답변 완료 (Space)")
        self.btn_done.clicked.connect(self.on_space)
        self.btn_skip = QPushButton("건너뛰기 (N)")
        self.btn_skip.clicked.connect(self.on_skip)
        self.btn_end = QPushButton("종료 (Esc)")
        self.btn_end.clicked.connect(self.on_escape)
        for b in (self.btn_done, self.btn_skip, self.btn_end):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            bottom.addWidget(b)
        root.addLayout(bottom)

        for key, fn in (("Space", self.on_space), ("N", self.on_skip), ("Escape", self.on_escape)):
            sc = QShortcut(QKeySequence(key), self)
            sc.activated.connect(fn)

        self.tick = QTimer(self)
        self.tick.setInterval(100)
        self.tick.timeout.connect(self._on_tick)
        self.cam: CameraThread | None = None
        self.audio: AudioRecorder | None = None
        self.speaker: Speaker | None = None
        self.pool: ThreadPoolExecutor | None = None
        self.bridge = _Bridge()
        self.bridge.all_saved.connect(self._emit_finished)

    # ------------------------------------------------------------ 시작/정리
    def start(self, plan: list[Question], settings: dict, title: str):
        self.settings = settings
        self.th = load_thresholds()
        self.queue: list[dict] = []
        for q in plan:
            self.queue.append({"q": q, "text": q.text, "spoken": q.spoken, "follow": False, "parent": None,
                               "limit": q.answer_seconds or settings["answer_sec"]})
        self.main_total = len(plan)
        self.main_done = 0
        self.i = -1
        self.state = "idle"
        self.session = new_session(title or "모의면접", settings)
        self.dir = Path(self.session.dir)
        self.pending = []
        self.baseline = Baseline()
        self.away_since = None

        self.speaker = Speaker(settings.get("tts_rate", 0) / 10)
        self.speaker.finished.connect(self._on_tts_done)
        self.audio = AudioRecorder(device=settings.get("mic"))
        try:
            self.audio.start()
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "마이크 오류", f"마이크를 열 수 없습니다.\n{e}")
            self.aborted.emit()
            return
        self.cam = CameraThread(index=settings.get("camera", 0))
        self.cam.mirror_preview = settings.get("mirror", True)
        self.cam.frame_ready.connect(self._on_frame)
        self.cam.error.connect(self._on_cam_error)
        self.cam.start()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.tick.start()
        self.question.setText("카메라를 준비하는 중…")
        self.status.setText("")
        self.setFocus()
        QTimer.singleShot(1200, self._begin)

    def _begin(self):
        if self.settings.get("calibrate", True):
            self.state = "calib"
            self.question.setText("카메라 렌즈를 편하게 바라봐 주세요.")
            self.status.setText("시선 기준을 잡는 중입니다 (5초)")
            self.t_state = time.perf_counter()
            self.state_len = 5.0
            self.cam.analyzer.set_bucket("calib")
        else:
            self._next()

    def _cleanup_devices(self):
        self.tick.stop()
        if self.speaker:
            self.speaker.stop()
        if self.cam:
            self.cam.stop()
            self.cam = None
        if self.audio:
            self.audio.stop()
            self.audio = None

    # ------------------------------------------------------------ 진행
    def _next(self):
        self.i += 1
        if self.i >= len(self.queue):
            self._finish()
            return
        item = self.queue[self.i]
        if not item["follow"]:
            self.main_done += 1
        tag = "꼬리질문" if item["follow"] else f"질문 {self.main_done}/{self.main_total}"
        cat = item["q"].category
        self.progress_lbl.setText(f"{tag}" + (f"  ·  {cat}" if cat and not item["follow"] else ""))
        self.question.setText(item["text"] if not item["q"].context or item["follow"] else f"[{item['q'].context}] {item['text']}")
        self.state = "ask"
        self.status.setText("면접관이 질문하는 중…")
        self.timebar.setValue(0)
        self.speaker.say(item["spoken"])

    def _on_tts_done(self):
        if self.state != "ask":
            return
        prep = self.settings.get("prep_sec", 5)
        if prep <= 0:
            self._start_answer()
            return
        self.state = "prep"
        self.t_state = time.perf_counter()
        self.state_len = float(prep)

    def _start_answer(self):
        item = self.queue[self.i]
        n = len(self.session.answers) + 1
        self.cur = AnswerRecord(idx=n, qid=item["q"].id, text=item["text"], spoken=item["spoken"],
                                category=item["q"].category, is_followup=item["follow"], parent_idx=item["parent"],
                                keywords=[] if item["follow"] else list(item["q"].keywords),
                                script="" if item["follow"] else item["q"].script, limit=int(item["limit"]))
        stem = f"answer_{n:02d}"
        self.cur.video_raw = f"{stem}.avi"
        self.cur.audio = f"{stem}.wav"
        self.cur.frames = f"{stem}_frames.json"
        self.cur.mp4 = f"{stem}.mp4"
        t0 = time.perf_counter()
        self.cam.begin_record(self.dir / self.cur.video_raw, t0, bucket=stem)
        self.audio.begin(t0)
        self.state = "answer"
        self.t_state = t0
        self.state_len = float(item["limit"])
        self.away_since = None

    def _stop_answer(self, hit_limit: bool):
        t1 = time.perf_counter()
        self.cam.end_record()
        dur = self.audio.end(self.dir / self.cur.audio, t1)
        rec = self.cur
        rec.answer_dur = round(dur, 2)
        rec.hit_limit = hit_limit
        self.session.answers.append(rec)
        self.session.save()
        self.warn.hide()
        cam = self.cam
        d = self.dir
        self.pending.append(self.pool.submit(self._finalize, cam, rec, d))
        # 꼬리질문 출제
        item = self.queue[self.i]
        q = item["q"]
        if not item["follow"] and q.followups and random.random() * 100 < self.settings.get("follow_prob", 40):
            fq = random.choice(q.followups)
            self.queue.insert(self.i + 1, {"q": q, "text": fq, "spoken": to_spoken(fq), "follow": True,
                                           "parent": rec.idx, "limit": max(30, int(self.settings["answer_sec"] * 0.75))})
        self.state = "gap"
        self.status.setText("저장 중…")
        QTimer.singleShot(900, self._next)

    @staticmethod
    def _finalize(cam: CameraThread, rec: AnswerRecord, d: Path):
        try:
            frames = cam.analyzer.take(Path(rec.frames).stem.replace("_frames", ""))
            if frames:
                t0 = frames[0].t
                rows = []
                for f in frames:
                    r = asdict(f)
                    r["t"] = round(f.t - t0, 3)
                    rows.append(r)
                (d / rec.frames).write_text(json.dumps(rows), encoding="utf-8")
            else:
                rec.frames = ""
        except Exception:  # noqa: BLE001
            log.exception("frames save failed")
            rec.frames = ""
        ok = mux(d / rec.video_raw, d / rec.audio, d / rec.mp4)
        if not ok:
            log.warning("mux failed for %s", rec.mp4)
            rec.mp4 = rec.video_raw

    def _finish(self):
        self.state = "done"
        self.question.setText("수고하셨습니다. 녹화를 정리하고 있습니다…")
        self.status.setText("")
        self.progress_lbl.setText("")
        if self.speaker:
            self.speaker.say("수고하셨습니다.")
        pool, pending = self.pool, list(self.pending)

        def wait():
            for f in pending:
                try:
                    f.result()
                except Exception:  # noqa: BLE001
                    log.exception("finalize failed")
            pool.shutdown(wait=True)
            self.bridge.all_saved.emit()

        import threading

        threading.Thread(target=wait, daemon=True).start()

    def _emit_finished(self):
        # _finalize에서 바뀐 mp4/frames 경로 반영
        self.session.status = "recorded"
        self.session.baseline = self.baseline.to_dict()
        self.session.save()
        self._cleanup_devices()
        if self.session.answers:
            self.finished.emit(self.session.dir)
        else:
            self.aborted.emit()

    # ------------------------------------------------------------ 입력
    def on_space(self):
        if self.state == "prep":
            self._start_answer()
        elif self.state == "answer":
            if time.perf_counter() - self.t_state < 1.0:
                return
            self._stop_answer(hit_limit=False)
        elif self.state == "ask":
            self.speaker.stop()
            self.state = "ask"
            self._on_tts_done()

    def on_skip(self):
        if self.state in ("ask", "prep"):
            self.speaker.stop()
            self.state = "gap"
            QTimer.singleShot(200, self._next)
        elif self.state == "answer":
            self.cam.end_record()
            self.audio.end(self.dir / self.cur.audio, time.perf_counter())
            for f in (self.cur.video_raw, self.cur.audio):
                try:
                    (self.dir / f).unlink()
                except OSError:
                    pass
            self.pool.submit(self.cam.analyzer.take, Path(self.cur.frames).stem.replace("_frames", ""))
            self.state = "gap"
            QTimer.singleShot(200, self._next)

    def on_escape(self):
        if self.state in ("done", "idle"):
            return
        r = QMessageBox.question(self, "면접 종료", "지금까지 답한 내용으로 면접을 끝내고 분석할까요?\n(아니오를 누르면 계속합니다)")
        if r != QMessageBox.StandardButton.Yes:
            return
        if self.state == "answer":
            self._stop_answer(hit_limit=False)
            self.queue = self.queue[: self.i + 1]
        else:
            self.speaker.stop()
            self.queue = self.queue[: self.i + 1]
            self.state = "gap"
            QTimer.singleShot(100, self._next)

    # ------------------------------------------------------------ 주기 처리
    def _on_tick(self):
        if self.audio:
            self.mic.setValue(int(self.audio.level * 100))
        now = time.perf_counter()
        if self.state == "calib":
            left = self.state_len - (now - self.t_state)
            self.timebar.setValue(int(100 * (1 - left / self.state_len)))
            if left <= 0:
                self.cam.analyzer.set_bucket(None)
                frames = self.cam.analyzer.take("calib")
                self.baseline = make_baseline(frames)
                if not self.baseline.calibrated:
                    self.status.setText("얼굴을 찾지 못해 기본 기준으로 진행합니다.")
                self.state = "gap"
                QTimer.singleShot(600, self._next)
        elif self.state == "prep":
            left = self.state_len - (now - self.t_state)
            self.status.setText(f"생각할 시간 {max(0, left):.0f}초 — 바로 답하려면 Space")
            self.timebar.setValue(int(100 * (1 - left / self.state_len)))
            if left <= 0:
                self._start_answer()
        elif self.state == "answer":
            el = now - self.t_state
            left = self.state_len - el
            self.timebar.setValue(int(100 * min(1, el / self.state_len)))
            self.status.setText(f"● 녹화 중  {int(el) // 60}:{int(el) % 60:02d} / {int(self.state_len) // 60}:{int(self.state_len) % 60:02d}"
                                f"  —  다 말했으면 Space")
            if self.settings.get("overlay", True):
                self._overlay(now)
            if left <= 0:
                self._stop_answer(hit_limit=True)

    def _overlay(self, now: float):
        f = self.cam.analyzer.latest if self.cam else None
        if f is None:
            return
        msg = ""
        if not f.face:
            msg = "얼굴이 화면에 보이지 않습니다"
        elif not is_looking(f, self.baseline, self.th["video"]):
            msg = "카메라를 바라보세요"
        elif f.hand_face:
            msg = "손이 얼굴 가까이에 있습니다"
        if msg:
            if self.away_since is None:
                self.away_since = now
            if now - self.away_since > 1.5:
                self.warn.setText(msg)
                self.warn.adjustSize()
                self.warn.move(16, 16)
                self.warn.show()
        else:
            self.away_since = None
            self.warn.hide()

    def _on_frame(self, img: QImage):
        pm = QPixmap.fromImage(img).scaled(self.video.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation)
        self.video.setPixmap(pm)

    def _on_cam_error(self, msg: str):
        QMessageBox.critical(self, "카메라 오류", msg + "\n설정에서 다른 카메라를 골라 주세요.")
        self._cleanup_devices()
        self.aborted.emit()
