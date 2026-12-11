"""질문 확인·편집 + 면접 설정."""
from __future__ import annotations

import random

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QGroupBox, QScrollArea, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSlider,
                               QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..capture.audio_recorder import list_input_devices
from ..parsing.base import Question
from ..paths import default_sessions_dir
from ..storage.sessions import load_settings, save_set, save_settings
from .drop_page import DropZone

COLS = ["사용", "카테고리", "질문", "꼬리", "시간", "키워드", "출처"]


def camera_names() -> list[str]:
    try:
        from PySide6.QtMultimedia import QMediaDevices

        return [d.description() for d in QMediaDevices.videoInputs()]
    except Exception:  # noqa: BLE001
        return []


class PreparePage(QWidget):
    start_requested = Signal(list, dict, str)  # plan, settings, title
    add_files = Signal(list)
    back = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        self.questions: list[Question] = []
        self.title = ""
        self._rows: list[int] = []  # 표 행 → questions 인덱스
        self._loading = False

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 18, 28, 22)
        root.setSpacing(10)
        top = QHBoxLayout()
        b = QPushButton("← 처음으로")
        b.setObjectName("ghost")
        b.clicked.connect(self.back)
        top.addWidget(b)
        top.addSpacing(6)
        self.title_lbl = QLabel("질문 확인")
        self.title_lbl.setObjectName("h1")
        self.title_lbl.setStyleSheet("font-size: 22px;")
        top.addWidget(self.title_lbl, 1)
        self.count_lbl = QLabel("")
        self.count_lbl.setObjectName("muted")
        top.addWidget(self.count_lbl)
        root.addLayout(top)

        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split, 1)

        # ---- 왼쪽: 질문 표 + 상세
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 8, 0)
        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("질문 검색")
        self.search.textChanged.connect(self.refresh_table)
        self.cat = QComboBox()
        self.cat.currentIndexChanged.connect(self.refresh_table)
        tools.addWidget(self.search, 2)
        self.cat.setMinimumWidth(200)
        tools.addWidget(self.cat, 1)
        for label, fn in (("보이는 것 모두 선택", lambda: self._check_visible(True)),
                          ("모두 해제", lambda: self._check_visible(False)),
                          ("+ 질문 추가", self._add_question), ("삭제", self._delete_selected)):
            btn = QPushButton(label)
            btn.clicked.connect(fn)
            tools.addWidget(btn)
        ll.addLayout(tools)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for c, w in ((0, 46), (1, 140), (3, 44), (4, 52), (5, 76), (6, 140)):
            self.table.setColumnWidth(c, w)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.itemSelectionChanged.connect(self._on_select)
        ll.addWidget(self.table, 5)

        self.dropmini = DropZone("파일을 더 끌어다 놓으면 질문이 추가됩니다 (클릭해서 고르기)", compact=True)
        self.dropmini.files_dropped.connect(self.add_files)
        ll.addWidget(self.dropmini)

        det = QGroupBox("선택한 질문")
        dl = QVBoxLayout(det)
        dl.setSpacing(8)
        cols = QHBoxLayout()
        cols.setSpacing(18)
        fl = QFormLayout()
        fr2 = QFormLayout()
        for fx in (fl, fr2):
            fx.setVerticalSpacing(8)
            fx.setHorizontalSpacing(10)
            fx.setFormAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.e_text = QLineEdit()
        self.e_ctx = QLineEdit()
        self.e_ctx.setPlaceholderText("예: 캡스톤 프로젝트")
        self.e_ctx.setToolTip("적으면 질문 앞에 '○○ 관련 질문입니다'를 붙여 읽습니다")
        self.e_follow = QPlainTextEdit()
        self.e_follow.setPlaceholderText("한 줄에 하나씩")
        self.e_follow.setFixedHeight(62)
        self.e_kw = QLineEdit()
        self.e_kw.setPlaceholderText("답변에 넣을 말, / 로 구분")
        self.e_script = QPlainTextEdit()
        self.e_script.setPlaceholderText("준비한 답변 메모. 키워드가 없으면 여기서 숫자와 영문 용어를 뽑아 비교합니다")
        self.e_script.setFixedHeight(62)
        self.e_sec = QSpinBox()
        self.e_sec.setRange(0, 600)
        self.e_sec.setSpecialValueText("기본값")
        self.e_sec.setSuffix(" 초")
        self.spoken_lbl = QLabel("")
        self.spoken_lbl.setObjectName("preview")
        self.spoken_lbl.setWordWrap(True)
        self.spoken_lbl.setToolTip("면접관이 읽어 주는 문장입니다")
        dl.addWidget(self.spoken_lbl)
        fl.addRow("질문", self.e_text)
        fl.addRow("맥락", self.e_ctx)
        fl.addRow("키워드", self.e_kw)
        fl.addRow("답변 시간", self.e_sec)
        fr2.addRow("꼬리질문", self.e_follow)
        fr2.addRow("답변 메모", self.e_script)
        cols.addLayout(fl, 1)
        cols.addLayout(fr2, 1)
        cols.setAlignment(fl, Qt.AlignmentFlag.AlignTop)
        cols.setAlignment(fr2, Qt.AlignmentFlag.AlignTop)
        dl.addLayout(cols)
        for w in (self.e_text, self.e_ctx, self.e_kw):
            w.textEdited.connect(self._save_detail)
        for w in (self.e_follow, self.e_script):
            w.textChanged.connect(self._save_detail)
        self.e_sec.valueChanged.connect(self._save_detail)
        det.setMaximumHeight(270)
        ll.addWidget(det, 2)
        split.addWidget(left)

        # ---- 오른쪽: 설정
        # 설정 묶음은 스크롤되게, 시작 버튼은 늘 보이게 (노트북 150% 배율에서도 잘리지 않도록)
        right = QWidget()
        outer = QVBoxLayout(right)
        outer.setContentsMargins(8, 0, 0, 0)
        outer.setSpacing(8)
        inner = QWidget()
        inner.setObjectName("page")
        rl = QVBoxLayout(inner)
        rl.setContentsMargins(0, 0, 10, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        g_run = QGroupBox("진행")
        f = QFormLayout(g_run)
        g_dev = QGroupBox("카메라와 마이크")
        f2 = QFormLayout(g_dev)
        g_an = QGroupBox("분석")
        f3 = QFormLayout(g_an)
        for fx in (f, f2, f3):
            fx.setVerticalSpacing(9)
            fx.setHorizontalSpacing(14)
        self.s_count = QSpinBox()
        self.s_count.setRange(1, 200)
        self.s_order = QComboBox()
        self.s_order.addItems(["무작위", "순서대로", "카테고리별 무작위"])
        self.s_follow = QSlider(Qt.Orientation.Horizontal)
        self.s_follow.setRange(0, 100)
        self.s_follow_lbl = QLabel()
        self.s_follow.valueChanged.connect(lambda v: self.s_follow_lbl.setText(f"{v}%"))
        fr = QHBoxLayout()
        fr.addWidget(self.s_follow, 1)
        fr.addWidget(self.s_follow_lbl)
        self.s_prep = QSpinBox()
        self.s_prep.setRange(0, 120)
        self.s_prep.setSuffix(" 초")
        self.s_answer = QSpinBox()
        self.s_answer.setRange(10, 600)
        self.s_answer.setSuffix(" 초")
        self.s_cam = QComboBox()
        cams = camera_names() or ["카메라 0"]
        self.s_cam.addItems(cams)
        self.s_mic = QComboBox()
        self.s_mic.addItem("기본 마이크", None)
        for idx, name in list_input_devices():
            self.s_mic.addItem(name, idx)
        self.s_rate = QSlider(Qt.Orientation.Horizontal)
        self.s_rate.setRange(-5, 5)
        self.s_calib = QCheckBox("시작 전 5초 동안 시선 기준 잡기")
        self.s_overlay = QCheckBox("시선이 벗어나면 화면에 알려 주기")
        self.s_gaze = QCheckBox("시선 표시기 보이기 (면접 중 G)")
        self.s_mirror = QCheckBox("내 화면 좌우 반전 (거울처럼)")
        self.s_gpu = QCheckBox("그래픽카드로 음성 인식 (더 빠름)")
        self.s_dir = QLineEdit()
        bdir = QPushButton("…")
        bdir.setFixedWidth(36)
        bdir.clicked.connect(self._pick_dir)
        dr = QHBoxLayout()
        dr.addWidget(self.s_dir, 1)
        dr.addWidget(bdir)
        f.addRow("질문 수", self.s_count)
        f.addRow("출제 순서", self.s_order)
        f.addRow("꼬리질문 확률", fr)
        f.addRow("준비 시간", self.s_prep)
        f.addRow("기본 답변 시간", self.s_answer)
        f.addRow("질문 읽기 속도", self.s_rate)
        f2.addRow("카메라", self.s_cam)
        f2.addRow("마이크", self.s_mic)
        f2.addRow(self.s_mirror)
        f3.addRow(self.s_calib)
        f3.addRow(self.s_gaze)
        f3.addRow(self.s_overlay)
        f3.addRow(self.s_gpu)
        f3.addRow("녹화 저장 폴더", dr)
        for gb in (g_run, g_dev, g_an):
            rl.addWidget(gb)
        rl.addStretch(1)
        bs = QPushButton("질문 세트 저장")
        bs.clicked.connect(self._save_set)
        outer.addWidget(bs)
        self.start_btn = QPushButton("면접 시작")
        self.start_btn.setObjectName("primary")
        self.start_btn.clicked.connect(self._start)
        outer.addWidget(self.start_btn)
        for cb in (self.s_order, self.s_cam, self.s_mic):
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(8)
        self.s_dir.setMinimumWidth(80)
        right.setMaximumWidth(400)
        right.setMinimumWidth(360)
        split.addWidget(right)
        split.setSizes([900, 360])
        self._load_settings()

    # ---------------- 데이터
    def set_questions(self, qs: list[Question], title: str, append: bool = False):
        if append:
            seen = {q.text for q in self.questions}
            self.questions += [q for q in qs if q.text not in seen]
        else:
            self.questions = qs
            self.title = title
        self.title_lbl.setText(self.title or "질문 확인")
        cats = sorted({q.category for q in self.questions if q.category})
        self.cat.blockSignals(True)
        self.cat.clear()
        self.cat.addItem("모든 카테고리")
        self.cat.addItems(cats)
        self.cat.blockSignals(False)
        self.refresh_table()

    def _visible(self) -> list[int]:
        s = self.search.text().strip()
        c = self.cat.currentText() if self.cat.currentIndex() > 0 else ""
        out = []
        for i, q in enumerate(self.questions):
            if c and q.category != c:
                continue
            if s and s not in q.text and s not in q.context:
                continue
            out.append(i)
        return out

    def refresh_table(self):
        self._loading = True
        self._rows = self._visible()
        self.table.setRowCount(len(self._rows))
        for r, i in enumerate(self._rows):
            q = self.questions[i]
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            chk.setCheckState(Qt.CheckState.Checked if q.enabled else Qt.CheckState.Unchecked)
            self.table.setItem(r, 0, chk)
            vals = [q.category, (f"[{q.context}] " if q.context else "") + q.text, str(len(q.followups) or ""),
                    str(q.answer_seconds or ""), str(len(q.keywords) or ("스크립트" if q.script else "")), q.source]
            for c, v in enumerate(vals, start=1):
                it = QTableWidgetItem(v)
                if c == 2:
                    it.setToolTip(q.text)
                if q.confidence < 0.55:
                    it.setForeground(Qt.GlobalColor.gray)
                self.table.setItem(r, c, it)
        self._loading = False
        self._update_count()

    def _update_count(self):
        n = sum(q.enabled for q in self.questions)
        self.count_lbl.setText(f"{len(self.questions)}개 중 {n}개 사용")
        self.count_lbl.setToolTip("회색 글씨는 질문인지 확실하지 않아 처음엔 꺼 둔 항목입니다")
        self.s_count.setMaximum(max(1, n))
        if self.s_count.value() > n:
            self.s_count.setValue(max(1, n))

    def _on_item_changed(self, it: QTableWidgetItem):
        if self._loading or it.column() != 0:
            return
        q = self.questions[self._rows[it.row()]]
        q.enabled = it.checkState() == Qt.CheckState.Checked
        self._update_count()

    def _check_visible(self, on: bool):
        for i in self._rows:
            self.questions[i].enabled = on
        self.refresh_table()

    def _current(self) -> Question | None:
        r = self.table.currentRow()
        if r < 0 or r >= len(self._rows):
            return None
        return self.questions[self._rows[r]]

    def _on_select(self):
        q = self._current()
        self._loading = True
        if q:
            self.e_text.setText(q.text)
            self.e_ctx.setText(q.context)
            self.e_follow.setPlainText("\n".join(q.followups))
            self.e_kw.setText(" / ".join(q.keywords))
            self.e_script.setPlainText(q.script)
            self.e_sec.setValue(q.answer_seconds or 0)
            self.spoken_lbl.setText(q.spoken)
        self._loading = False

    def _save_detail(self, *_):
        if self._loading:
            return
        q = self._current()
        if not q:
            return
        q.text = self.e_text.text().strip()
        q.context = self.e_ctx.text().strip()
        q.followups = [x.strip() for x in self.e_follow.toPlainText().splitlines() if x.strip()]
        q.keywords = [x.strip() for x in self.e_kw.text().split("/") if x.strip()]
        q.script = self.e_script.toPlainText().strip()
        q.answer_seconds = self.e_sec.value() or None
        self.spoken_lbl.setText(q.spoken)
        r = self.table.currentRow()
        self._loading = True
        self.table.item(r, 2).setText((f"[{q.context}] " if q.context else "") + q.text)
        self.table.item(r, 3).setText(str(len(q.followups) or ""))
        self.table.item(r, 4).setText(str(q.answer_seconds or ""))
        self.table.item(r, 5).setText(str(len(q.keywords) or ("스크립트" if q.script else "")))
        self._loading = False

    def _add_question(self):
        text, ok = QInputDialog.getText(self, "질문 추가", "질문:")
        if ok and text.strip():
            cur = self.cat.currentText() if self.cat.currentIndex() > 0 else "직접 추가"
            self.questions.append(Question(text=text.strip(), category=cur, source="직접 입력"))
            self.refresh_table()

    def _delete_selected(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        idx = sorted({self._rows[r] for r in rows}, reverse=True)
        for i in idx:
            del self.questions[i]
        self.refresh_table()

    def _save_set(self):
        name, ok = QInputDialog.getText(self, "질문 세트 저장", "세트 이름:", text=self.title)
        if ok and name.strip():
            save_set(name.strip(), [q.to_dict() for q in self.questions])
            self.title = name.strip()
            self.title_lbl.setText(self.title or "질문 확인")
            QMessageBox.information(self, "저장", "질문 세트를 저장했습니다. 처음 화면에서 다시 불러올 수 있습니다.")

    def _pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "녹화 저장 폴더", self.s_dir.text())
        if d:
            self.s_dir.setText(d)

    # ---------------- 설정
    def _load_settings(self):
        s = load_settings()
        self.s_count.setValue(s.get("count", 5))
        self.s_order.setCurrentIndex(s.get("order", 0))
        self.s_follow.setValue(s.get("follow_prob", 40))
        self.s_follow_lbl.setText(f"{self.s_follow.value()}%")
        self.s_prep.setValue(s.get("prep_sec", 5))
        self.s_answer.setValue(s.get("answer_sec", 60))
        if s.get("camera", 0) < self.s_cam.count():
            self.s_cam.setCurrentIndex(s.get("camera", 0))
        mic = s.get("mic")
        i = self.s_mic.findData(mic)
        self.s_mic.setCurrentIndex(i if i >= 0 else 0)
        self.s_rate.setValue(s.get("tts_rate", 0))
        self.s_calib.setChecked(s.get("calibrate", True))
        self.s_overlay.setChecked(s.get("overlay", True))
        self.s_gaze.setChecked(s.get("gaze_view", True))
        self.s_mirror.setChecked(s.get("mirror", True))
        self.s_gpu.setChecked(s.get("prefer_gpu", True))
        self.s_dir.setText(s.get("sessions_dir") or str(default_sessions_dir()))

    def settings(self) -> dict:
        s = load_settings()
        s.update({
            "count": self.s_count.value(), "order": self.s_order.currentIndex(), "follow_prob": self.s_follow.value(),
            "prep_sec": self.s_prep.value(), "answer_sec": self.s_answer.value(), "camera": self.s_cam.currentIndex(),
            "mic": self.s_mic.currentData(), "tts_rate": self.s_rate.value(), "calibrate": self.s_calib.isChecked(),
            "overlay": self.s_overlay.isChecked(), "gaze_view": self.s_gaze.isChecked(), "mirror": self.s_mirror.isChecked(),
            "prefer_gpu": self.s_gpu.isChecked(), "sessions_dir": self.s_dir.text().strip(),
        })
        save_settings(s)
        return s

    def _start(self):
        chosen = [q for q in self.questions if q.enabled and q.text]
        if not chosen:
            QMessageBox.warning(self, "질문 없음", "사용할 질문을 하나 이상 선택해 주세요.")
            return
        s = self.settings()
        n = min(s["count"], len(chosen))
        if s["order"] == 1:
            plan = chosen[:n]
        elif s["order"] == 2:
            by: dict[str, list[Question]] = {}
            for q in chosen:
                by.setdefault(q.category, []).append(q)
            cats = list(by)
            for v in by.values():
                random.shuffle(v)
            plan = []
            while len(plan) < n:
                for c in cats:
                    if by[c] and len(plan) < n:
                        plan.append(by[c].pop())
        else:
            plan = random.sample(chosen, n)
        self.start_requested.emit(plan, s, self.title)
