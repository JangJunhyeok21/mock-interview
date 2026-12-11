from __future__ import annotations

import json
import logging
from pathlib import Path

from PySide6.QtCore import QThread, Qt, QUrl, Signal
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
        root.setContentsMargins(48, 36, 48, 32)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(36)
        left = QVBoxLayout()
        left.setSpacing(2)
        self.h = QLabel("분석 중")
        self.h.setObjectName("h1")
        self.sub = QLabel("")
        self.sub.setObjectName("muted")
        self.sub.setWordWrap(True)
        left.addWidget(self.h)
        left.addWidget(self.sub)
        head.addLayout(left, 1)
        # 점수: 종합은 크게, 세부는 작게
        self.scores: dict[str, QLabel] = {}
        for key, label in (("total", "종합"), ("voice", "목소리"), ("video", "시선·표정"), ("content", "답변 구성")):
            col = QVBoxLayout()
            col.setSpacing(0)
            v = QLabel("")
            v.setObjectName("score" if key == "total" else "h1")
            v.setAlignment(Qt.AlignmentFlag.AlignRight)
            t = QLabel(label)
            t.setObjectName("hint")
            t.setAlignment(Qt.AlignmentFlag.AlignRight)
            col.addWidget(v)
            col.addWidget(t)
            head.addLayout(col)
            self.scores[key] = v
            if key == "total":
                head.addSpacing(10)
        root.addLayout(head)
        root.addSpacing(8)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        root.addWidget(self.bar)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(120)
        root.addWidget(self.log)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["질문", "종합", "목소리", "시선·표정", "답변 구성"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for c in range(1, 5):
            self.table.setColumnWidth(c, 96)
            self.table.horizontalHeaderItem(c).setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        root.addWidget(self.table, 1)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.b_report = QPushButton("리포트 열기")
        self.b_report.setObjectName("primary")
        self.b_report.setToolTip("질문별 녹화 영상, 전사문, 그래프와 피드백을 브라우저에서 봅니다")
        self.b_report.clicked.connect(self.open_report)
        self.b_folder = QPushButton("녹화 폴더 열기")
        self.b_folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.session_dir)))
        self.b_retry = QPushButton("같은 질문으로 다시")
        self.b_retry.clicked.connect(self.retry)
        self.b_home = QPushButton("처음으로")
        self.b_home.clicked.connect(self.home)
        for b in (self.b_report, self.b_folder, self.b_retry):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.b_home)
        root.addLayout(row)
        self.worker = None
        self.session_dir = ""

    def start(self, session_dir: str):
        self.session_dir = session_dir
        self.h.setText("분석 중")
        self.sub.setText("음성 인식, 목소리 분석, 영상 분석 순서로 진행합니다. 첫 실행은 모델을 불러오느라 10~20초 더 걸립니다.")
        self.bar.setValue(0)
        self.bar.show()
        self.log.clear()
        self.log.show()
        for v in self.scores.values():
            v.setText("")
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
        self.h.setText("분석을 마쳤습니다")
        g = s.get("group_scores", {})
        self.sub.setText("질문별 녹화 영상과 구간별 피드백은 리포트에서 볼 수 있습니다.")
        self.scores["total"].setText(str(s["total"]))
        for k in ("voice", "video", "content"):
            self.scores[k].setText(str(g.get(k, "–")))
        self.bar.hide()
        self.log.hide()
        rs = res["results"]
        self.table.setRowCount(len(rs))
        for i, r in enumerate(rs):
            gs = r["score"]["group_scores"]
            vals = [("↳ " if r.get("is_followup") else "") + r["text"], r["score"]["total"], gs.get("voice", "–"),
                    gs.get("video", "–"), gs.get("content", "–")]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if c:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(i, c, it)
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
