from __future__ import annotations

import logging
import os
import sys

os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "app"


def main():
    from app.diagnostics import HangWatchdog, setup_logging
    from app.gpu import register_cuda_dlls
    from app.paths import user_data_dir

    setup_logging(user_data_dir())
    logging.getLogger("app").info("시작 %s", " ".join(sys.argv[1:]))
    register_cuda_dlls()
    if "--selftest" in sys.argv:
        # 배포본 점검: MockInterview.exe --selftest [결과 파일]
        from pathlib import Path

        from app.diagnostics import run_selftest

        i = sys.argv.index("--selftest")
        out = Path(sys.argv[i + 1]) if len(sys.argv) > i + 1 else user_data_dir() / "selftest.txt"
        sys.exit(1 if run_selftest(out) else 0)
    from PySide6.QtWidgets import QApplication

    from app.ui.main_window import MainWindow
    from app.ui.style import apply_theme

    app = QApplication(sys.argv)
    app.setApplicationName("MockInterview")
    apply_theme(app)
    watchdog = HangWatchdog(user_data_dir())
    watchdog.start(app)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
