from __future__ import annotations

import json
import logging
from pathlib import Path

from PySide6.QtCore import QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit, QProgressBar, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

log = logging.getLogger(__name__)


class AnalysisWorker(QThread):
    progress = Signal(int, str)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, session_dir: str):
        super().__init__()
        self.session_dir = session_dir

    def run(self):
        try:
            from ..analysis.pipeline import analyze_session

            res = analyze_session(self.session_dir, lambda p, m: self.progress.emit(p, m))
            self.done.emit(res)
        except Exception as e:  # noqa: BLE001
            log.exception("analysis failed")
            self.failed.emit(str(e))


class AnalysisPage(QWidget):
    home = Signal()
    retry = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        root = QVBoxLayout(self)
        root.setContentsMargins(40, 32, 40, 32)
        self.h = QLabel("분석 중")
        self.h.setObjectName("h1")
        root.addWidget(self.h)
        self.sub = QLabel("")
        self.sub.setObjectName("muted")
        root.addWidget(self.sub)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        root.addWidget(self.bar)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(120)
        root.addWidget(self.log)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["질문", "종합", "음성", "영상", "구성"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        root.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.b_report = QPushButton("리포트 열기 (영상·그래프)")
        self.b_report.setObjectName("primary")
        self.b_report.clicked.connect(self.open_report)
        self.b_folder = QPushButton("녹화 폴더 열기")
        self.b_folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.session_dir)))
        self.b_retry = QPushButton("같은 질문으로 다시")
        self.b_retry.clicked.connect(self.retry)
        self.b_home = QPushButton("처음으로")
        self.b_home.clicked.connect(self.home)
        for b in (self.b_report, self.b_folder, self.b_retry, self.b_home):
            row.addWidget(b)
        row.addStretch(1)
        root.addLayout(row)
        self.worker = None
        self.session_dir = ""

    def start(self, session_dir: str):
        self.session_dir = session_dir
        self.h.setText("분석 중")
        self.sub.setText("음성 인식 → 목소리 분석 → 영상 분석 순서로 진행합니다. 첫 실행은 모델을 불러오느라 조금 더 걸립니다.")
        self.bar.setValue(0)
        self.log.clear()
        self.table.setRowCount(0)
        self._buttons(False)
        self.worker = AnalysisWorker(session_dir)
        self.worker.progress.connect(self._on_progress)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def show_existing(self, session_dir: str):
        self.session_dir = session_dir
        p = Path(session_dir) / "analysis.json"
        if p.exists():
            self._on_done(json.loads(p.read_text(encoding="utf-8")), open_browser=False)

    def _buttons(self, on: bool):
        for b in (self.b_report, self.b_folder, self.b_retry, self.b_home):
            b.setEnabled(on)
        self.b_home.setEnabled(True)

    def _on_progress(self, p: int, msg: str):
        self.bar.setValue(p)
        self.log.appendPlainText(msg)

    def _on_done(self, res: dict, open_browser: bool = True):
        s = res["summary"]
        self.h.setText(f"종합 {s['total']}점")
        g = s.get("group_scores", {})
        self.sub.setText(f"음성 {g.get('voice', '–')} · 영상 {g.get('video', '–')} · 구성 {g.get('content', '–')}  —  "
                         f"자세한 피드백과 녹화 영상은 리포트에서 확인하세요.")
        self.bar.setValue(100)
        rs = res["results"]
        self.table.setRowCount(len(rs))
        for i, r in enumerate(rs):
            gs = r["score"]["group_scores"]
            vals = [("↳ " if r.get("is_followup") else "") + r["text"], r["score"]["total"], gs.get("voice", "–"),
                    gs.get("video", "–"), gs.get("content", "–")]
            for c, v in enumerate(vals):
                self.table.setItem(i, c, QTableWidgetItem(str(v)))
        self._buttons(True)
        if open_browser:
            self.open_report()

    def _on_failed(self, msg: str):
        self.h.setText("분석 실패")
        self.sub.setText(msg)
        self._buttons(True)
        self.b_report.setEnabled(False)

    def open_report(self):
        p = Path(self.session_dir) / "report.html"
        if p.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
