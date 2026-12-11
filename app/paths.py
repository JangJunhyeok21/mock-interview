"""실행 위치(개발/exe)에 따른 경로."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def resource_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", app_root()))
    return Path(__file__).resolve().parent


def models_dir() -> Path:
    return app_root() / "models"


def user_data_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "MockInterview"
    base.mkdir(parents=True, exist_ok=True)
    return base


def default_sessions_dir() -> Path:
    docs = Path.home() / "Documents"
    d = docs / "MockInterview" / "sessions"
    return d
