from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..paths import default_sessions_dir, user_data_dir


@dataclass
class AnswerRecord:
    idx: int
    qid: str
    text: str
    spoken: str
    category: str = ""
    is_followup: bool = False
    parent_idx: int | None = None
    keywords: list[str] = field(default_factory=list)
    script: str = ""
    limit: int = 60
    answer_dur: float = 0.0
    hit_limit: bool = False
    skipped: bool = False
    video_raw: str = ""
    audio: str = ""
    mp4: str = ""
    frames: str = ""


@dataclass
class Session:
    dir: str
    title: str
    created: str
    settings: dict = field(default_factory=dict)
    baseline: dict = field(default_factory=dict)
    answers: list[AnswerRecord] = field(default_factory=list)
    status: str = "recording"  # recording | recorded | analyzed

    def save(self):
        p = Path(self.dir) / "session.json"
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, d: str | Path) -> "Session":
        data = json.loads((Path(d) / "session.json").read_text(encoding="utf-8"))
        data["answers"] = [AnswerRecord(**a) for a in data.get("answers", [])]
        data["dir"] = str(d)
        return cls(**data)


def settings_path() -> Path:
    return user_data_dir() / "settings.json"


def load_settings() -> dict:
    p = settings_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    return {}


def save_settings(s: dict):
    settings_path().write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")


def sessions_root(settings: dict | None = None) -> Path:
    s = settings or load_settings()
    root = Path(s.get("sessions_dir") or default_sessions_dir())
    root.mkdir(parents=True, exist_ok=True)
    return root


def new_session(title: str, settings: dict) -> Session:
    root = sessions_root(settings)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    d = root / stamp
    d.mkdir(parents=True, exist_ok=True)
    s = Session(dir=str(d), title=title, created=time.strftime("%Y-%m-%d %H:%M"), settings=settings)
    s.save()
    return s


def history(settings: dict | None = None, limit: int = 30) -> list[dict]:
    out = []
    root = sessions_root(settings)
    for d in sorted(root.iterdir(), reverse=True):
        f = d / "summary.json"
        if f.exists():
            try:
                out.append(json.loads(f.read_text(encoding="utf-8")) | {"dir": str(d)})
            except Exception:  # noqa: BLE001
                continue
        if len(out) >= limit:
            break
    return out


# ---- 질문 세트
def sets_dir() -> Path:
    d = user_data_dir() / "sets"
    d.mkdir(exist_ok=True)
    return d


def save_set(name: str, questions: list[dict]) -> Path:
    safe = "".join(ch for ch in name if ch not in '\\/:*?"<>|').strip() or "질문세트"
    p = sets_dir() / f"{safe}.json"
    p.write_text(json.dumps({"name": name, "saved": time.strftime("%Y-%m-%d %H:%M"), "questions": questions},
                            ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def list_sets() -> list[Path]:
    return sorted(sets_dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)


def load_set(p: Path) -> tuple[str, list[dict]]:
    data = json.loads(p.read_text(encoding="utf-8"))
    return data.get("name", p.stem), data.get("questions", [])
