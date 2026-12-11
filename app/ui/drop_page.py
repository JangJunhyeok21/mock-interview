from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
                               QVBoxLayout, QWidget)

from ..parsing.extract import SUPPORTED
from ..storage.sessions import history, list_sets

FILTER = "질문 파일 (*.md *.markdown *.txt *.docx *.pdf *.hwp *.hwpx)"


class DropZone(QFrame):
    files_dropped = Signal(list)

    def __init__(self, text: str = "", compact: bool = False):
        super().__init__()
        self.setObjectName("drop")
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        big = QLabel(text or "질문 파일을 여기로 끌어다 놓으세요")
        big.setObjectName("h2" if compact else "h1")
        big.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub = QLabel("md · txt · docx · pdf · hwp · hwpx  —  여러 파일을 한 번에 넣어도 됩니다 · 클릭해서 고르기")
        sub.setObjectName("muted")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(big)
        lay.addWidget(sub)
        self.setMinimumHeight(70 if compact else 220)

    def _set_hover(self, on: bool):
        self.setProperty("hover", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    @staticmethod
    def _paths(md) -> list[str]:
        out = []
        for u in md.urls():
            p = Path(u.toLocalFile())
            if p.is_dir():
                out += [str(x) for x in sorted(p.rglob("*")) if x.suffix.lower() in SUPPORTED]
            elif p.suffix.lower() in SUPPORTED:
                out.append(str(p))
        return out

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and self._paths(e.mimeData()):
            e.acceptProposedAction()
            self._set_hover(True)

    def dragLeaveEvent(self, e):
        self._set_hover(False)

    def dropEvent(self, e):
        self._set_hover(False)
        paths = self._paths(e.mimeData())
        if paths:
            self.files_dropped.emit(paths)

    def mousePressEvent(self, e):
        files, _ = QFileDialog.getOpenFileNames(self, "질문 파일 선택", "", FILTER)
        if files:
            self.files_dropped.emit(files)


class DropPage(QWidget):
    files_selected = Signal(list)
    set_selected = Signal(str)
    report_selected = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        root = QVBoxLayout(self)
        root.setContentsMargins(40, 32, 40, 32)
        root.setSpacing(16)
        t = QLabel("모의면접 연습")
        t.setObjectName("h1")
        s = QLabel("예상 질문 파일을 넣으면 면접관 목소리로 질문하고, 답변을 녹화해 시선·표정·목소리·호흡을 분석합니다.")
        s.setObjectName("muted")
        root.addWidget(t)
        root.addWidget(s)
        self.drop = DropZone()
        self.drop.files_dropped.connect(self.files_selected)
        root.addWidget(self.drop, 2)

        row = QHBoxLayout()
        left = QVBoxLayout()
        lt = QLabel("저장한 질문 세트")
        lt.setObjectName("h2")
        self.sets = QListWidget()
        self.sets.itemDoubleClicked.connect(lambda it: self.set_selected.emit(it.data(Qt.ItemDataRole.UserRole)))
        left.addWidget(lt)
        left.addWidget(self.sets)
        right = QVBoxLayout()
        rt = QLabel("지난 연습 기록")
        rt.setObjectName("h2")
        self.hist = QListWidget()
        self.hist.itemDoubleClicked.connect(lambda it: self.report_selected.emit(it.data(Qt.ItemDataRole.UserRole)))
        right.addWidget(rt)
        right.addWidget(self.hist)
        row.addLayout(left, 1)
        row.addLayout(right, 1)
        root.addLayout(row, 1)
        hint = QLabel("두 번 클릭해서 열기")
        hint.setObjectName("muted")
        root.addWidget(hint)
        self.refresh()

    def refresh(self):
        self.sets.clear()
        for p in list_sets()[:30]:
            it = QListWidgetItem(p.stem)
            it.setData(Qt.ItemDataRole.UserRole, str(p))
            self.sets.addItem(it)
        self.hist.clear()
        for h in history()[:30]:
            it = QListWidgetItem(f"{h.get('created', '')}  ·  {h.get('title', '')}  ·  {h.get('total', 0)}점 ({h.get('answers', 0)}문항)")
            it.setData(Qt.ItemDataRole.UserRole, str(Path(h["dir"]) / "report.html"))
            self.hist.addItem(it)
