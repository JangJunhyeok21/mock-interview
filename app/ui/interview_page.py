"""면접 진행 화면."""
from __future__ import annotations

import json
import logging
import random
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QKeySequence, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..analysis.face import Baseline, gaze_offset, is_looking, make_baseline
from ..capture.audio_recorder import AudioRecorder
from ..capture.camera import CameraThread
from ..capture.muxer import mux
from ..parsing.base import Question, to_spoken
from ..scoring.rules import load_thresholds
from ..storage.sessions import AnswerRecord, Session, new_session
from .gaze_widget import GazeIndicator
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
        # 질문은 화면 위쪽 가운데(웹캠 바로 아래)에 크게 — 읽는 동안에도 시선이 렌즈 근처에 머문다.
        # 카메라는 오른쪽 아래 작은 자기 화면.
        root = QVBoxLayout(self)
        root.setContentsMargins(44, 26, 44, 28)
        root.setSpacing(0)

        top = QHBoxLayout()
        self.progress_lbl = QLabel("")
        self.progress_lbl.setObjectName("progress")
        self.category_lbl = QLabel("")
        self.category_lbl.setObjectName("category")
        top.addWidget(self.progress_lbl)
        top.addSpacing(12)
        top.addWidget(self.category_lbl)
        top.addStretch(1)
        ml = QLabel("마이크")
        ml.setObjectName("hint")
        top.addWidget(ml)
        top.addSpacing(8)
        self.mic = QProgressBar()
        self.mic.setObjectName("mic")
        self.mic.setRange(0, 100)
        self.mic.setTextVisible(False)
        self.mic.setFixedWidth(110)
        top.addWidget(self.mic)
        root.addLayout(top)
        root.addStretch(2)

        self.question = QLabel("")
        self.question.setObjectName("question")
        self.question.setWordWrap(True)
        self.question.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.question.setMaximumWidth(980)
        self.question.setMinimumHeight(110)
        qrow = QHBoxLayout()
        qrow.addStretch(1)
        qrow.addWidget(self.question, 20)
        qrow.addStretch(1)
        root.addLayout(qrow)
        root.addSpacing(26)

        self.status = QLabel("")
        self.status.setObjectName("status")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.status)
        root.addSpacing(12)
        self.timebar = QProgressBar()
        self.timebar.setTextVisible(False)
        self.timebar.setFixedWidth(420)
        root.addWidget(self.timebar, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addSpacing(14)
        self.warn = QLabel("")
        self.warn.setObjectName("warn")
        self.warn.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.warn.setFixedHeight(26)
        root.addWidget(self.warn)
        root.addStretch(3)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        self.btn_done = QPushButton("답변 완료  Space")
        self.btn_done.clicked.connect(self.on_space)
        self.btn_skip = QPushButton("건너뛰기  N")
        self.btn_skip.clicked.connect(self.on_skip)
        self.btn_end = QPushButton("면접 끝내기  Esc")
        self.btn_end.clicked.connect(self.on_escape)
        for b in (self.btn_done, self.btn_skip, self.btn_end):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            bottom.addWidget(b, 0, Qt.AlignmentFlag.AlignBottom)
        bottom.addStretch(1)
        self.gaze = GazeIndicator()
        self.gaze.hide()
        bottom.addWidget(self.gaze, 0, Qt.AlignmentFlag.AlignBottom)
        bottom.addSpacing(10)
        self.video = QLabel("카메라 준비 중")
        self.video.setObjectName("selfview")
        self.video.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video.setFixedSize(352, 198)
        bottom.addWidget(self.video, 0, Qt.AlignmentFlag.AlignBottom)
        root.addLayout(bottom)

        for key, fn in (("Space", self.on_space), ("N", self.on_skip), ("Escape", self.on_escape), ("G", self.toggle_gaze)):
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
        self.paused = False
        self.gaze.tol = float(self.th["video"].get("head_tol_deg", 12))
        self.gaze.mirror = settings.get("mirror", True)
        self.gaze.calibrated = False
        self.gaze.trail.clear()
        self.gaze.reset_ratio(False)
        self.gaze.setVisible(settings.get("gaze_view", True))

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
        self._show_question("카메라를 준비하는 중…")
        self.status.setText("")
        self.setFocus()
        QTimer.singleShot(1200, self._begin)

    def _begin(self):
        if self.settings.get("calibrate", True):
            self.state = "calib"
            self._show_question("카메라 렌즈를 편하게 바라봐 주세요.")
            self.status.setText("시선 기준을 잡는 중입니다 (5초)")
            self.t_state = time.perf_counter()
            self.state_len = 5.0
            self.cam.analyzer.set_bucket("calib")
        else:
            self.state = "gap"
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
        if self.state != "gap":
            return  # 이미 다음 질문으로 넘어갔거나 종료됨(중복 예약 무시)
        self.i += 1
        if self.i >= len(self.queue):
            self._finish()
            return
        item = self.queue[self.i]
        log.info("질문 %d/%d%s: %s", self.i + 1, len(self.queue), " (꼬리)" if item["follow"] else "", item["text"][:40])
        if not item["follow"]:
            self.main_done += 1
        tag = "꼬리질문" if item["follow"] else f"질문 {self.main_done}/{self.main_total}"
        cat = item["q"].category
        self.progress_lbl.setText(tag)
        self.category_lbl.setText(cat if cat and not item["follow"] else "")
        self._set_rec(False)
        self._show_question(item["text"] if not item["q"].context or item["follow"] else f"[{item['q'].context}] {item['text']}")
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
        self.gaze.reset_ratio(True)
        self._set_rec(True)

    def _stop_answer(self, hit_limit: bool):
        t1 = time.perf_counter()
        self.cam.end_record()
        dur = self.audio.end(self.dir / self.cur.audio, t1)
        rec = self.cur
        rec.answer_dur = round(dur, 2)
        rec.hit_limit = hit_limit
        self.session.answers.append(rec)
        self.session.save()
        self.warn.setText("")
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
        self._set_rec(False)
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
        self._show_question("수고하셨습니다. 녹화를 정리하고 있습니다…")
        self.status.setText("")
        self.progress_lbl.setText("")
        self.category_lbl.setText("")
        self._set_rec(False)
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
        log.info("키 Space (state=%s, i=%s)", self.state, getattr(self, "i", None))
        if self.paused:
            return
        if self.state == "prep":
            self._start_answer()
        elif self.state == "answer":
            if time.perf_counter() - self.t_state < 1.0:
                return
            self._stop_answer(hit_limit=False)
        elif self.state == "ask":
            self.speaker.stop()
            self._on_tts_done()

    def on_skip(self):
        log.info("키 N (state=%s, i=%s)", self.state, getattr(self, "i", None))
        if self.paused:
            return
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
        log.info("키 Esc (state=%s, i=%s)", self.state, getattr(self, "i", None))
        if self.state in ("done", "idle") or self.paused:
            return
        self.paused = True
        t_pause = time.perf_counter()
        try:
            r = QMessageBox.question(self, "면접 종료", "지금까지 답한 내용으로 면접을 끝내고 분석할까요?\n(아니오를 누르면 계속합니다)")
        finally:
            self.paused = False
        if r != QMessageBox.StandardButton.Yes:
            if self.state in ("prep", "calib"):
                self.t_state += time.perf_counter() - t_pause  # 멈춘 시간만큼 연장
            return
        if self.state in ("done", "idle"):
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
        if self.paused:
            return
        try:
            self._tick()
        except Exception:  # noqa: BLE001
            log.exception("tick failed (state=%s)", self.state)

    def _tick(self):
        if self.audio:
            self.mic.setValue(int(self.audio.level * 100))
        now = time.perf_counter()
        if self.gaze.isVisible():
            self._update_gaze(now)
        if self.state == "calib":
            left = self.state_len - (now - self.t_state)
            self.timebar.setValue(int(100 * (1 - left / self.state_len)))
            if left <= 0:
                self.cam.analyzer.set_bucket(None)
                frames = self.cam.analyzer.take("calib")
                self.baseline = make_baseline(frames)
                self.gaze.calibrated = self.baseline.calibrated
                if not self.baseline.calibrated:
                    self.status.setText("얼굴을 찾지 못해 기본 기준으로 진행합니다.")
                self.state = "gap"
                QTimer.singleShot(600, self._next)
        elif self.state == "prep":
            left = self.state_len - (now - self.t_state)
            self.status.setText(f"생각할 시간 {max(0, left):.0f}초   바로 답하려면 Space")
            self.timebar.setValue(int(100 * (1 - left / self.state_len)))
            if left <= 0:
                self._start_answer()
        elif self.state == "answer":
            el = now - self.t_state
            left = self.state_len - el
            self.timebar.setValue(int(100 * min(1, el / self.state_len)))
            self.status.setText(f"● 녹화 중  {int(el) // 60}:{int(el) % 60:02d} / {int(self.state_len) // 60}:{int(self.state_len) % 60:02d}"
                                f"   다 말했으면 Space")
            if self.settings.get("overlay", True):
                self._overlay(now)
            if left <= 0:
                self._stop_answer(hit_limit=True)

    def toggle_gaze(self):
        if self.state in ("idle", "done"):
            return
        self.gaze.setVisible(not self.gaze.isVisible())
        self.settings["gaze_view"] = self.gaze.isVisible()

    def _set_rec(self, on: bool):
        """녹화 중이면 상태 문구·진행 막대를 빨강으로."""
        self.status.setProperty("rec", "true" if on else "false")
        self.timebar.setObjectName("recording" if on else "")
        for w in (self.status, self.timebar):
            w.style().unpolish(w)
            w.style().polish(w)

    def _show_question(self, text: str):
        """긴 질문은 글자를 줄여 3~4줄 안에 들어오게 한다."""
        n = len(text)
        px = 40 if n <= 40 else 35 if n <= 70 else 30 if n <= 120 else 26
        self.question.setStyleSheet(f"font-size: {px}px;")
        self.question.setText(text)

    def _update_gaze(self, now: float):
        f = self.cam.analyzer.latest if self.cam else None
        count = self.state == "answer"
        if f is None or now - f.t > 1.5:
            self.gaze.update_state(face=False, looking=False, stale=True, count=False)
            return
        if not f.face:
            self.gaze.update_state(face=False, looking=False, count=count)
            return
        ex, ey, hx, hy = gaze_offset(f, self.baseline, self.th["video"])
        self.gaze.update_state(face=True, looking=is_looking(f, self.baseline, self.th["video"]),
                               eff_x=ex, eff_y=ey, head_x=hx, head_y=hy, count=count)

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
        else:
            self.away_since = None
            self.warn.setText("")

    def _on_frame(self, img: QImage):
        cam = self.cam
        try:
            size = self.video.size()
            if cam is not None:
                cam.preview_size = (max(320, size.width()), max(180, size.height()))
            # 자기 화면 칸을 꽉 채우고(넘치는 부분은 잘라냄) 모서리를 둥글게
            img = img.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.FastTransformation)
            pm = QPixmap(size)
            pm.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pm)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, size.width(), size.height()), 10, 10)
            painter.setClipPath(path)
            painter.drawImage((size.width() - img.width()) // 2, (size.height() - img.height()) // 2, img)
            painter.end()
            self.video.setPixmap(pm)
        finally:
            if cam is not None:
                cam.preview_free.set()

    def _on_cam_error(self, msg: str):
        QMessageBox.critical(self, "카메라 오류", msg + "\n설정에서 다른 카메라를 골라 주세요.")
        self._cleanup_devices()
        self.aborted.emit()
