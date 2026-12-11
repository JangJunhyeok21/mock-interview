from __future__ import annotations

from pathlib import Path

import sys
import threading

from PySide6.QtCore import QProcess, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMessageBox, QProgressDialog, QPushButton, QVBoxLayout, QWidget)

from ..parsing.extract import SUPPORTED
from ..paths import app_root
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
        lay.setSpacing(6)
        big = QLabel(text or "질문 파일을 여기로 끌어다 놓으세요")
        big.setObjectName("dropTitleSmall" if compact else "dropTitle")
        big.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(big)
        if not compact:
            sub = QLabel("md, txt, docx, pdf, hwp 파일을 여러 개 한꺼번에 넣어도 됩니다. 클릭하면 파일을 고를 수 있습니다.")
            sub.setObjectName("muted")
            sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(sub)
        self.setMinimumHeight(54 if compact else 200)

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
    _gpu_offer = Signal(bool)

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        root = QVBoxLayout(self)
        root.setContentsMargins(48, 36, 48, 32)
        root.setSpacing(0)
        head = QHBoxLayout()
        tl = QVBoxLayout()
        tl.setSpacing(6)
        t = QLabel("모의면접 연습")
        t.setObjectName("h1")
        s = QLabel("질문 파일을 넣으면 면접관 목소리로 질문하고, 답변을 녹화해 시선, 표정, 목소리, 호흡을 분석합니다.")
        s.setObjectName("muted")
        tl.addWidget(t)
        tl.addWidget(s)
        head.addLayout(tl, 1)
        tpl = QPushButton("질문지 양식 보기")
        tpl.setObjectName("ghost")
        tpl.setToolTip("본질문, 꼬리질문, 답변 시간, 키워드를 적는 양식 파일이 있는 폴더를 엽니다")
        tpl.clicked.connect(self._open_templates)
        head.addWidget(tpl, 0, Qt.AlignmentFlag.AlignBottom)
        self.gpu_btn = QPushButton("GPU 가속 받기")
        self.gpu_btn.setToolTip("NVIDIA 그래픽카드로 음성 인식을 더 빠르고 정확하게 합니다. 한 번만 받으면 됩니다")
        self.gpu_btn.clicked.connect(self._install_gpu)
        self.gpu_btn.hide()
        head.addSpacing(8)
        head.addWidget(self.gpu_btn, 0, Qt.AlignmentFlag.AlignBottom)
        root.addLayout(head)
        self._gpu_offer.connect(self.gpu_btn.setVisible)
        threading.Thread(target=self._check_gpu, name="gpu-check", daemon=True).start()
        root.addSpacing(22)

        self.drop = DropZone()
        self.drop.files_dropped.connect(self.files_selected)
        root.addWidget(self.drop, 3)
        root.addSpacing(28)

        row = QHBoxLayout()
        row.setSpacing(20)
        self.sets = QListWidget()
        self.sets.itemDoubleClicked.connect(self._open_set)
        self.hist = QListWidget()
        self.hist.itemDoubleClicked.connect(self._open_report)
        for title, hint, lst in (("저장한 질문 세트", "두 번 클릭하면 질문 확인 화면으로 갑니다", self.sets),
                                 ("지난 연습 기록", "두 번 클릭하면 리포트를 엽니다", self.hist)):
            col = QVBoxLayout()
            col.setSpacing(6)
            h = QLabel(title)
            h.setObjectName("h2")
            m = QLabel(hint)
            m.setObjectName("hint")
            col.addWidget(h)
            col.addWidget(m)
            col.addSpacing(4)
            col.addWidget(lst)
            row.addLayout(col, 1)
        root.addLayout(row, 2)
        self.refresh()

    @staticmethod
    def _placeholder(lst: QListWidget, text: str):
        it = QListWidgetItem(text)
        it.setFlags(Qt.ItemFlag.NoItemFlags)
        it.setForeground(Qt.GlobalColor.gray)
        lst.addItem(it)

    def _open_set(self, it: QListWidgetItem):
        path = it.data(Qt.ItemDataRole.UserRole)
        if path:
            self.set_selected.emit(path)

    def _open_report(self, it: QListWidgetItem):
        path = it.data(Qt.ItemDataRole.UserRole)
        if path:
            self.report_selected.emit(path)

    def _check_gpu(self):
        from ..gpu_addon import offer_available

        try:
            self._gpu_offer.emit(offer_available())
        except Exception:  # noqa: BLE001
            pass

    def _install_gpu(self):
        from ..gpu_addon import AddonInstaller, manifest, total_size

        m = manifest()
        if not m:
            return
        gb = total_size(m) / 1024**3
        r = QMessageBox.question(
            self, "GPU 가속 받기",
            f"NVIDIA 그래픽카드용 음성 인식 파일 {gb:.1f}GB를 GitHub 릴리스에서 받아 앱 폴더에 설치합니다.\n"
            "인터넷은 이번 한 번만 씁니다. 받는 데 몇 분 걸립니다. 계속할까요?")
        if r != QMessageBox.StandardButton.Yes:
            return
        dlg = QProgressDialog("준비 중", "취소", 0, 1000, self)
        dlg.setWindowTitle("GPU 가속 받기")
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumWidth(420)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        inst = AddonInstaller(m)
        self._installer = inst
        inst.progress.connect(lambda v, msg: (dlg.setValue(v), dlg.setLabelText(msg)))
        dlg.canceled.connect(inst.cancel)

        def ok():
            dlg.close()
            self.gpu_btn.hide()
            a = QMessageBox.question(self, "설치 완료", "GPU 가속을 설치했습니다. 앱을 다시 시작하면 적용됩니다. 지금 다시 시작할까요?")
            if a == QMessageBox.StandardButton.Yes:
                QProcess.startDetached(sys.executable, sys.argv[1:])
                QApplication.quit()

        def fail(msg: str):
            dlg.close()
            QMessageBox.warning(self, "설치하지 못했습니다", f"{msg}\n\nGPU 없이도 모든 기능은 CPU로 동작합니다.")

        inst.done.connect(ok)
        inst.failed.connect(fail)
        dlg.show()
        inst.start()

    def _open_templates(self):
        d = app_root() / "examples"
        if d.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    def refresh(self):
        self.sets.clear()
        for p in list_sets()[:30]:
            it = QListWidgetItem(p.stem)
            it.setData(Qt.ItemDataRole.UserRole, str(p))
            self.sets.addItem(it)
        if not self.sets.count():
            self._placeholder(self.sets, "아직 없습니다. 질문 확인 화면에서 '질문 세트 저장'을 누르면 여기에 남습니다.")
        self.hist.clear()
        for h in history()[:30]:
            it = QListWidgetItem(f"{h.get('created', '')}     {h.get('title', '')}     "
                                 f"{h.get('total', 0)}점, {h.get('answers', 0)}문항")
            it.setData(Qt.ItemDataRole.UserRole, str(Path(h["dir"]) / "report.html"))
            self.hist.addItem(it)
        if not self.hist.count():
            self._placeholder(self.hist, "아직 없습니다. 면접을 한 번 마치면 점수와 리포트가 여기에 쌓입니다.")
