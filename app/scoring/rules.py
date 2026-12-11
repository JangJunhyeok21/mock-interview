"""지표 → 항목 점수(0~100) + 한국어 피드백 문장."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from ..paths import resource_root, user_data_dir


def load_thresholds() -> dict:
    user = user_data_dir() / "thresholds.yaml"
    base = resource_root() / "scoring" / "thresholds.yaml"
    path = user if user.exists() else base
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@dataclass
class Item:
    key: str
    label: str
    group: str  # voice | video | content
    score: int
    ok: bool
    value: str
    feedback: str = ""


@dataclass
class AnswerScore:
    items: list[Item] = field(default_factory=list)
    group_scores: dict[str, int] = field(default_factory=dict)
    total: int = 0

    def to_dict(self):
        return asdict(self)


def _band(x: float, lo: float, hi: float, hard_lo: float, hard_hi: float) -> int:
    if lo <= x <= hi:
        return 100
    if x < lo:
        return int(max(0, 100 - 60 * (lo - x) / max(lo - hard_lo, 1e-6)))
    return int(max(0, 100 - 60 * (x - hi) / max(hard_hi - hi, 1e-6)))


def _ts(sec: float) -> str:
    sec = max(0, int(round(sec)))
    return f"{sec // 60}:{sec % 60:02d}"


def score_answer(voice: dict | None, face: dict | None, content: dict | None, meta: dict, th: dict) -> AnswerScore:
    v, vd, c = th["voice"], th["video"], th["content"]
    items: list[Item] = []

    def add(key, label, group, score, value, fb_bad, fb_good=""):
        score = int(max(0, min(100, score)))
        ok = score >= 70
        items.append(Item(key, label, group, score, ok, value, fb_good if ok else fb_bad))

    if voice and voice.get("speech_time", 0) > 1:
        r = voice["overall_sps"]
        lo, hi = v["rate_sps"]
        hlo, hhi = v["rate_hard"]
        add("rate", "말 속도", "voice", _band(r, lo, hi, hlo, hhi), f"{r:.1f} 음절/초",
            ("말이 빠릅니다. 문장 사이에 반 박자씩 쉬어 주세요." if r > hi else "말이 느립니다. 핵심 문장은 끊지 말고 이어서 말해 보세요."),
            "속도가 적정합니다.")
        s = voice["f0_std_st"]
        if s < v["pitch_std_st_min"]:
            sc = 100 - (v["pitch_std_st_min"] - s) * 40
            fb = "억양이 단조롭습니다. 숫자·결론 단어에서 음을 살짝 올려 강조해 보세요."
        elif s > v["pitch_std_st_max"]:
            sc = 100 - (s - v["pitch_std_st_max"]) * 25
            fb = "음 높낮이 변화가 큽니다. 긴장해 목소리가 들뜨지 않았는지 확인해 보세요."
        else:
            sc, fb = 100, ""
        rise = voice.get("rising_end_ratio", 0)
        if voice.get("sentence_ends", 0) >= 3 and rise > v["rising_end_max"]:
            sc -= 25
            fb = (fb + " " if fb else "") + f"문장 끝을 올리는 습관이 있습니다({int(rise * 100)}%). '~습니다'로 내려 닫아 주세요."
        add("pitch", "억양(음 높낮이)", "voice", sc, f"변동 {s:.1f}st · 끝올림 {int(rise * 100)}%", fb, "억양 변화가 자연스럽습니다.")

        drop = voice.get("tail_drop_db", 0)
        im = voice.get("intensity_mean", 0)
        sc = 100
        fb = ""
        if drop > v["tail_drop_db_max"]:
            sc -= min(60, (drop - v["tail_drop_db_max"]) * 12)
            fb = f"답변 후반 성량이 {drop:.0f}dB 떨어집니다. 마지막 문장까지 같은 크기로 끝맺어 주세요."
        if im and im < v["intensity_min_db"]:
            sc -= 30
            fb = (fb + " " if fb else "") + "전체 성량이 작습니다. 마이크와 거리를 확인하고 한 톤 크게 말해 보세요."
        add("volume", "성량·끝맺음", "voice", sc, f"평균 {im:.0f}dB · 후반 하락 {drop:.1f}dB", fb, "성량이 끝까지 유지됩니다.")

        bg = voice.get("breath_group_mean", 0)
        blo, bhi = v["breath_group_range"]
        lp = voice.get("long_pauses", [])
        lat = voice.get("latency", 0)
        sc = 100
        fbs = []
        if bg < blo:
            sc -= 30
            fbs.append(f"말이 자주 끊깁니다(한 호흡 평균 {bg:.1f}초). 숨을 미리 쉬고 한 문장을 한 호흡에 말해 보세요.")
        elif bg > bhi:
            sc -= 25
            fbs.append(f"쉼 없이 길게 이어 말합니다(한 호흡 평균 {bg:.1f}초). 문장마다 짧게 숨을 고르세요.")
        if len(lp) > v["long_pause_max"]:
            sc -= 15 * (len(lp) - v["long_pause_max"])
            spans = ", ".join(f"{_ts(a)}~{_ts(b)}" for a, b in lp[:3])
            fbs.append(f"{v['long_pause_sec']}초 이상 침묵이 {len(lp)}번 있습니다({spans}).")
        if lat > v["latency_max"]:
            sc -= 15
            fbs.append(f"첫 마디까지 {lat:.1f}초 걸렸습니다. 결론 한 문장을 먼저 꺼내는 연습을 해 보세요.")
        add("breath", "호흡·쉼", "voice", sc, f"한 호흡 {bg:.1f}초 · 긴 침묵 {len(lp)}회 · 시작 {lat:.1f}초", " ".join(fbs), "호흡과 쉼이 안정적입니다.")

        fpm = voice.get("fillers_per_min", 0)
        hard = voice.get("filler_hard", 0)
        soft = voice.get("filler_soft", {})
        detail = ", ".join([f"음·어 {hard}"] + [f"{k} {n}" for k, n in soft.items()])
        sc = 100 - max(0, fpm - v["fillers_per_min_max"]) * 12
        add("filler", "습관어", "voice", sc, f"분당 {fpm:.1f}회 ({detail})", "습관어가 잦습니다. 말이 막히면 '음' 대신 잠깐 멈추세요.", "습관어가 적습니다.")

    if face and face.get("frames", 0) > 10:
        lr = face["look_ratio"]
        sc = 100 if lr >= vd["look_ratio_min"] else int(100 - (vd["look_ratio_min"] - lr) * 200)
        spans = face.get("away_spans", [])
        fb = f"카메라 응시 {int(lr * 100)}%입니다."
        if spans:
            longest = sorted(spans, key=lambda s: s[1] - s[0], reverse=True)[:3]
            fb += " 시선 이탈: " + ", ".join(f"{_ts(a)}~{_ts(b)} {d}" for a, b, d in longest) + "."
        fb += " 화면 속 면접관보다 카메라 렌즈를 보세요."
        if not face.get("baseline_calibrated"):
            fb += " (보정 없이 측정)"
        add("gaze", "시선", "video", sc, f"응시 {int(lr * 100)}% · 이탈 {len(spans)}회", fb, "카메라 응시가 안정적입니다.")

        sc = 100
        fbs = []
        if not face.get("smile_start"):
            sc -= 20
            fbs.append("답변 시작에 미소가 없습니다.")
        if not face.get("smile_end"):
            sc -= 15
            fbs.append("답변을 마칠 때 표정이 굳어 있습니다.")
        if face.get("frown_ratio", 0) > 0.3:
            sc -= 25
            fbs.append("미간을 찌푸리는 시간이 깁니다.")
        bpm = face.get("blinks_per_min", 0)
        if bpm > vd["blink_per_min_max"]:
            sc -= 15
            fbs.append(f"눈 깜빡임이 분당 {bpm:.0f}회로 많습니다(긴장 신호).")
        add("expression", "표정", "video", sc, f"미소 {int(face.get('smile_ratio', 0) * 100)}% · 깜빡임 {bpm:.0f}/분",
            " ".join(fbs), "표정이 자연스럽습니다.")

        sc = 100
        fbs = []
        hs = max(face.get("head_yaw_std", 0), face.get("head_pitch_std", 0))
        if hs > vd["head_std_max"]:
            sc -= min(40, (hs - vd["head_std_max"]) * 6)
            fbs.append("고개 움직임이 많습니다.")
        roll = abs(face.get("head_roll_mean", 0))
        if roll > vd["roll_abs_max"]:
            sc -= 15
            fbs.append(f"고개가 한쪽으로 {roll:.0f}° 기울어 있습니다.")
        st = face.get("shoulder_tilt_mean")
        if st is not None and abs(st) > vd["shoulder_tilt_max"]:
            sc -= 15
            fbs.append(f"어깨가 {abs(st):.0f}° 기울어 있습니다.")
        hf = face.get("hand_face_count", 0)
        if hf > vd["hand_face_max"]:
            sc -= 10 * (hf - vd["hand_face_max"])
            fbs.append(f"손이 얼굴 근처로 {hf}번 올라갔습니다.")
        if face.get("face_ratio", 1) < vd["face_ratio_min"] or face.get("off_center_ratio", 0) > 0.3:
            sc -= 15
            fbs.append("얼굴이 화면 중앙에서 자주 벗어납니다.")
        add("posture", "자세·움직임", "video", sc, f"고개 흔들림 {hs:.1f}° · 손 {hf}회", " ".join(fbs), "자세가 안정적입니다.")

    dur = meta.get("answer_dur", 0)
    limit = meta.get("limit", 60)
    if voice:
        speak_span = max(0.0, voice.get("duration", 0) - voice.get("latency", 0) - voice.get("trailing_silence", 0))
        ratio = speak_span / limit if limit else 1
        sc = 100
        fb = ""
        if ratio < c["min_time_ratio"]:
            sc = int(ratio / c["min_time_ratio"] * 65)
            fb = f"제한 {limit}초 중 {speak_span:.0f}초만 말했습니다. 근거(경험 한 장면·숫자 하나)를 더 채우세요."
        elif meta.get("hit_limit"):
            sc = 75
            fb = "시간 제한에 걸려 끊겼습니다. 결론을 앞에 두고 마무리 문장을 준비하세요."
        add("length", "답변 길이", "content", sc, f"{speak_span:.0f}초 / {limit}초", fb, "시간을 알맞게 썼습니다.")
    if content and content.get("coverage") is not None:
        cov = content["coverage"]
        sc = int(cov / c["keyword_coverage_min"] * 69) if cov < c["keyword_coverage_min"] else int(80 + 20 * cov)
        missed = content.get("missed", [])
        label = "준비 키워드" + (" (스크립트 자동 추출)" if content.get("auto_keywords") else "")
        good = "준비한 키워드를 모두 말했습니다." if not missed else "대부분 말했습니다. 빠진 것: " + ", ".join(missed[:8])
        add("keywords", label, "content", sc, f"{len(content.get('hit', []))}/{len(content.get('keywords', []))}",
            "빠진 키워드: " + ", ".join(missed[:8]), good)

    res = AnswerScore(items=items)
    for g in ("voice", "video", "content"):
        s = [i.score for i in items if i.group == g]
        if s:
            res.group_scores[g] = int(round(sum(s) / len(s)))
    w = th["weights"]
    tw = sum(w[g] for g in res.group_scores)
    if tw:
        res.total = int(round(sum(res.group_scores[g] * w[g] for g in res.group_scores) / tw))
    return res
