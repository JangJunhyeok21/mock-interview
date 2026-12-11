"""녹화가 끝난 세션 → STT·음성·영상·내용 분석 → 점수 → 리포트."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Callable

from ..scoring.rules import load_thresholds, score_answer
from ..storage.sessions import Session
from .content import analyze_content
from .face import Baseline, FrameFeat, aggregate_face
from .voice import analyze_voice

log = logging.getLogger(__name__)

_recognizer = None


def get_recognizer(prefer_gpu: bool = True):
    global _recognizer
    if _recognizer is None:
        from .stt import SpeechRecognizer

        _recognizer = SpeechRecognizer(prefer_gpu=prefer_gpu)
    return _recognizer


def analyze_session(session_dir: str | Path, progress: Callable[[int, str], None] | None = None) -> dict:
    prog = progress or (lambda p, m: None)
    sess = Session.load(session_dir)
    d = Path(session_dir)
    th = load_thresholds()
    answers = [a for a in sess.answers if not a.skipped and a.audio]
    prog(2, "음성 인식 모델 불러오는 중…")
    rec = get_recognizer(sess.settings.get("prefer_gpu", True))
    try:
        rec.load()
    except Exception as e:  # noqa: BLE001
        log.exception("STT load failed")
        rec = None
        prog(5, f"음성 인식을 쓸 수 없어 건너뜁니다: {e}")
    baseline = Baseline(**sess.baseline) if sess.baseline else Baseline()
    results = []
    n = max(len(answers), 1)
    for i, a in enumerate(answers):
        base = 5 + int(90 * i / n)
        step = 90 / n
        prog(base, f"[{i + 1}/{n}] 음성 인식: {a.text[:30]}")
        wav = d / a.audio
        tr = None
        lang = "en" if _is_english(a.text) else "ko"
        if rec is not None:
            try:
                tr = rec.transcribe(wav, language=lang).to_dict()
            except Exception as e:  # noqa: BLE001
                log.exception("transcribe failed")
                tr = {"text": "", "words": [], "segments": [], "error": str(e)}
        tr = tr or {"text": "", "words": [], "segments": []}
        prog(int(base + step * 0.5), f"[{i + 1}/{n}] 음성 분석")
        vcfg = th["voice"]
        try:
            voice = analyze_voice(wav, tr.get("text", ""), tr.get("words", []), vcfg).to_dict()
        except Exception as e:  # noqa: BLE001
            log.exception("voice failed")
            voice = None
        prog(int(base + step * 0.75), f"[{i + 1}/{n}] 영상 분석")
        face = None
        if a.frames and (d / a.frames).exists():
            raw = json.loads((d / a.frames).read_text(encoding="utf-8"))
            frames = [FrameFeat(**f) for f in raw]
            face = aggregate_face(frames, baseline, th["video"]).to_dict()
        content = analyze_content(tr.get("text", ""), a.keywords, a.script, a.answer_dur, a.limit).to_dict()
        meta = {"answer_dur": a.answer_dur, "limit": a.limit, "hit_limit": a.hit_limit}
        score = score_answer(voice, face, content, meta, th).to_dict()
        results.append({
            "idx": a.idx, "qid": a.qid, "text": a.text, "category": a.category, "is_followup": a.is_followup,
            "limit": a.limit, "answer_dur": a.answer_dur, "mp4": a.mp4, "transcript": tr, "voice": voice,
            "face": face, "content": content, "score": score,
        })
    totals = [r["score"]["total"] for r in results if r["score"]["total"]]
    groups: dict[str, list[int]] = {}
    for r in results:
        for g, s in r["score"]["group_scores"].items():
            groups.setdefault(g, []).append(s)
    summary = {
        "title": sess.title,
        "created": sess.created,
        "answers": len(results),
        "total": int(round(sum(totals) / len(totals))) if totals else 0,
        "group_scores": {g: int(round(sum(v) / len(v))) for g, v in groups.items()},
        "stt_device": rec.device if rec else "",
    }
    analysis = {"summary": summary, "results": results, "baseline": sess.baseline}
    (d / "analysis.json").write_text(json.dumps(analysis, ensure_ascii=False, indent=1), encoding="utf-8")
    (d / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    sess.status = "analyzed"
    sess.save()
    prog(96, "리포트 작성 중…")
    from ..report.build import build_report

    build_report(d)
    prog(100, "완료")
    return analysis


def _is_english(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    latin = sum(1 for c in letters if c.isascii())
    return latin / len(letters) > 0.7
