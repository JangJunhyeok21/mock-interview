from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QStackedWidget

from ..parsing.base import Question
from ..parsing.rules import parse_files
from ..storage.sessions import load_set
from .analysis_page import AnalysisPage
from .drop_page import DropPage
from .interview_page import InterviewPage
from .prepare_page import PreparePage


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("모의면접 연습")
        self.resize(1280, 820)
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.drop = DropPage()
        self.prep = PreparePage()
        self.interview = InterviewPage()
        self.analysis = AnalysisPage()
        for w in (self.drop, self.prep, self.interview, self.analysis):
            self.stack.addWidget(w)
        self.setAcceptDrops(True)

        self.drop.files_selected.connect(lambda fs: self.load_files(fs, append=False))
        self.drop.set_selected.connect(self.load_set)
        self.drop.report_selected.connect(self.open_old_report)
        self.prep.add_files.connect(lambda fs: self.load_files(fs, append=True))
        self.prep.back.connect(self.go_home)
        self.prep.start_requested.connect(self.start_interview)
        self.interview.finished.connect(self.on_recorded)
        self.interview.aborted.connect(lambda: self.stack.setCurrentWidget(self.prep))
        self.analysis.home.connect(self.go_home)
        self.analysis.retry.connect(lambda: self.stack.setCurrentWidget(self.prep))

    def go_home(self):
        self.drop.refresh()
        self.stack.setCurrentWidget(self.drop)

    def load_files(self, files: list[str], append: bool):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            qs, errors = parse_files(files)
        finally:
            QApplication.restoreOverrideCursor()
        if errors:
            QMessageBox.warning(self, "읽지 못한 파일", "\n".join(errors))
        if not qs and not append:
            QMessageBox.information(self, "질문 없음", "파일에서 질문을 찾지 못했습니다. 다른 파일을 넣거나 질문을 직접 추가해 주세요.")
            if not errors:
                self.prep.set_questions([], Path(files[0]).stem)
                self.stack.setCurrentWidget(self.prep)
            return
        title = Path(files[0]).stem if len(files) == 1 else f"{Path(files[0]).stem} 외 {len(files) - 1}개"
        self.prep.set_questions(qs, title, append=append)
        self.stack.setCurrentWidget(self.prep)

    def load_set(self, path: str):
        name, qs = load_set(Path(path))
        self.prep.set_questions([Question.from_dict(q) for q in qs], name)
        self.stack.setCurrentWidget(self.prep)

    def open_old_report(self, path: str):
        if Path(path).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def start_interview(self, plan, settings, title):
        self.stack.setCurrentWidget(self.interview)
        self.interview.start(plan, settings, title)

    def on_recorded(self, session_dir: str):
        self.stack.setCurrentWidget(self.analysis)
        self.analysis.start(session_dir)

    # 어느 화면에서든 파일을 끌어다 놓을 수 있게
    def dragEnterEvent(self, e):
        if self.stack.currentWidget() in (self.drop, self.prep) and e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        from .drop_page import DropZone

        files = DropZone._paths(e.mimeData())
        if files:
            self.load_files(files, append=self.stack.currentWidget() is self.prep)

    def closeEvent(self, e):
        if self.stack.currentWidget() is self.interview and self.interview.state not in ("idle", "done"):
            r = QMessageBox.question(self, "종료", "면접이 진행 중입니다. 정말 닫을까요? (녹화 중인 답변은 저장되지 않을 수 있습니다)")
            if r != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            self.interview._cleanup_devices()
        super().closeEvent(e)
