"""음성 지표: 피치(억양), 성량, 발화/쉼 구간(호흡 단위), 말 속도, 습관어."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import parselmouth

from .audio_io import load_mono

FILLERS_HARD = {"음", "어", "아", "으", "흠", "에", "엄", "음음", "어어"}
FILLERS_SOFT = ("약간", "이제", "뭔가", "그러니까", "좀", "막", "되게", "사실")


@dataclass
class VoiceMetrics:
    duration: float = 0.0  # 녹음 전체 길이
    speech_time: float = 0.0  # 발화 구간 합
    latency: float = 0.0  # 첫 발화까지
    trailing_silence: float = 0.0
    syllables: int = 0
    rate_sps: float = 0.0  # 조음 속도(음절/발화초)
    overall_sps: float = 0.0  # 첫 발화~마지막 발화 기준
    f0_mean: float = 0.0
    f0_std_st: float = 0.0  # 세미톤 표준편차
    f0_range_st: float = 0.0  # p90-p10
    rising_end_ratio: float = 0.0  # 문장 끝 올림 비율
    sentence_ends: int = 0
    intensity_mean: float = 0.0
    intensity_std: float = 0.0
    tail_drop_db: float = 0.0  # 앞 2/3 대비 끝 1/3 성량 하락
    pauses: list[tuple[float, float]] = field(default_factory=list)
    long_pauses: list[tuple[float, float]] = field(default_factory=list)
    breath_group_mean: float = 0.0  # 쉼 사이 평균 발화 길이
    breath_group_max: float = 0.0
    filler_hard: int = 0
    filler_soft: dict[str, int] = field(default_factory=dict)
    fillers_per_min: float = 0.0
    pitch_track: list[tuple[float, float]] = field(default_factory=list)  # 리포트 그래프용(다운샘플)
    intensity_track: list[tuple[float, float]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def count_syllables(text: str) -> int:
    hangul = len(re.findall(r"[가-힣]", text))
    digits = len(re.findall(r"\d", text))  # 숫자는 대략 1자리=1~2음절 → 1로 근사
    latin_words = re.findall(r"[A-Za-z]+", text)
    latin = sum(max(1, len(re.findall(r"[aeiouyAEIOUY]+", w))) for w in latin_words)
    return hangul + digits + latin


def speech_segments(intensity_t: np.ndarray, intensity_db: np.ndarray, min_silence=0.3, min_speech=0.12):
    """성량 기반 발화 구간. 문턱 = max(바닥소음+12dB, 최대-30dB)."""
    if len(intensity_db) == 0:
        return []
    floor = np.percentile(intensity_db, 10)
    peak = np.percentile(intensity_db, 98)
    thr = max(floor + 12.0, peak - 30.0)
    voiced = intensity_db > thr
    dt = float(intensity_t[1] - intensity_t[0]) if len(intensity_t) > 1 else 0.01
    segs = []
    start = None
    for i, v in enumerate(voiced):
        t = float(intensity_t[i])
        if v and start is None:
            start = t
        elif not v and start is not None:
            segs.append([start, t])
            start = None
    if start is not None:
        segs.append([start, float(intensity_t[-1]) + dt])
    merged: list[list[float]] = []
    for s in segs:
        if merged and s[0] - merged[-1][1] < min_silence:
            merged[-1][1] = s[1]
        else:
            merged.append(s)
    return [(a, b) for a, b in merged if b - a >= min_speech]


def _downsample(t: np.ndarray, v: np.ndarray, n: int = 300) -> list[tuple[float, float]]:
    """구간별 평균."""
    if len(t) == 0:
        return []
    edges = np.linspace(0, len(t), num=min(n, len(t)) + 1).astype(int)
    return [(round(float(t[(a + b - 1) // 2]), 2), round(float(np.mean(v[a:b])), 1)) for a, b in zip(edges[:-1], edges[1:])]


def count_fillers(words: list[dict] | list, text: str) -> tuple[int, dict[str, int]]:
    hard = 0
    tokens = [re.sub(r"[^\w가-힣]", "", (w["text"] if isinstance(w, dict) else w.text)) for w in words] if words else re.findall(r"[\w가-힣]+", text)
    for tok in tokens:
        if tok in FILLERS_HARD:
            hard += 1
    # "그..." "그, " 처럼 끊긴 '그'
    hard += len(re.findall(r"(?:^|\s)그(?:\.\.\.|…|,)", text))
    soft: dict[str, int] = {}
    for f in FILLERS_SOFT:
        n = sum(1 for tok in tokens if tok == f or (tok.startswith(f) and f in ("약간", "뭔가", "그러니까")))
        if n:
            soft[f] = n
    return hard, soft


def analyze_voice(wav_path: str | Path, transcript_text: str = "", words: list | None = None, cfg: dict | None = None) -> VoiceMetrics:
    cfg = cfg or {}
    long_pause = float(cfg.get("long_pause_sec", 2.5))
    breath_pause = float(cfg.get("breath_pause_sec", 0.35))

    audio, sr = load_mono(wav_path, 16000)
    m = VoiceMetrics(duration=round(len(audio) / sr, 2))
    if len(audio) < sr * 0.5:
        return m
    snd = parselmouth.Sound(audio.astype(np.float64), sampling_frequency=sr)

    inten = snd.to_intensity(minimum_pitch=75, time_step=0.01)
    it = inten.xs()
    iv = inten.values[0]
    segs = speech_segments(it, iv, min_silence=0.25)
    if not segs:
        return m

    m.latency = round(segs[0][0], 2)
    m.trailing_silence = round(m.duration - segs[-1][1], 2)
    m.speech_time = round(sum(b - a for a, b in segs), 2)

    pauses = [(segs[i][1], segs[i + 1][0]) for i in range(len(segs) - 1)]
    m.pauses = [(round(a, 2), round(b, 2)) for a, b in pauses]
    m.long_pauses = [(round(a, 2), round(b, 2)) for a, b in pauses if b - a >= long_pause]
    # 호흡 단위: breath_pause 이상 쉼으로 나뉜 발화 덩어리
    groups = []
    g_start = segs[0][0]
    for i, (a, b) in enumerate(pauses):
        if b - a >= breath_pause:
            groups.append(a - g_start)
            g_start = b
    groups.append(segs[-1][1] - g_start)
    m.breath_group_mean = round(float(np.mean(groups)), 2)
    m.breath_group_max = round(float(np.max(groups)), 2)

    # 성량
    mask = np.zeros_like(iv, dtype=bool)
    for a, b in segs:
        mask |= (it >= a) & (it <= b)
    sv = iv[mask]
    st = it[mask]
    m.intensity_mean = round(float(np.mean(sv)), 1)
    m.intensity_std = round(float(np.std(sv)), 1)
    if len(sv) > 30:
        span0, span1 = st[0], st[-1]
        cut = span0 + (span1 - span0) * 2 / 3
        head = sv[st < cut]
        tail = sv[st >= cut]
        if len(head) and len(tail):
            m.tail_drop_db = round(float(np.median(head) - np.median(tail)), 1)
    m.intensity_track = _downsample(it, np.clip(iv, 0, None))

    # 피치
    pitch = snd.to_pitch_ac(time_step=0.01, pitch_floor=65, pitch_ceiling=500)
    pt = pitch.xs()
    pf = pitch.selected_array["frequency"]
    voiced = pf > 0
    if voiced.sum() > 20:
        f = pf[voiced]
        med = np.median(f)
        st_vals = 12 * np.log2(f / med)
        # 옥타브 오류 제거
        keep = np.abs(st_vals) < 12
        f, st_vals = f[keep], st_vals[keep]
        m.f0_mean = round(float(np.mean(f)), 1)
        m.f0_std_st = round(float(np.std(st_vals)), 2)
        m.f0_range_st = round(float(np.percentile(st_vals, 90) - np.percentile(st_vals, 10)), 2)
        track = np.where(voiced, 12 * np.log2(np.where(voiced, pf, med) / med), np.nan)
        m.pitch_track = _downsample_nan(pt, track)

        # 문장 끝 억양: 각 호흡 단위 끝 0.5초의 기울기
        ends = []
        bounds = []
        g_start = segs[0][0]
        for a, b in pauses:
            if b - a >= breath_pause:
                bounds.append((g_start, a))
                g_start = b
        bounds.append((g_start, segs[-1][1]))
        for a, b in bounds:
            if b - a < 0.8:
                continue
            sel = (pt >= b - 0.5) & (pt <= b) & voiced
            if sel.sum() < 5:
                continue
            y = 12 * np.log2(pf[sel] / med)
            x = pt[sel]
            slope = np.polyfit(x, y, 1)[0] * 0.5  # 0.5초 동안 변화량(st)
            ends.append(slope)
        m.sentence_ends = len(ends)
        if ends:
            m.rising_end_ratio = round(float(np.mean(np.array(ends) > 1.5)), 2)

    # 말 속도·습관어
    text = transcript_text or ""
    m.syllables = count_syllables(text)
    if m.speech_time > 0:
        m.rate_sps = round(m.syllables / m.speech_time, 2)
    span = segs[-1][1] - segs[0][0]
    if span > 0:
        m.overall_sps = round(m.syllables / span, 2)
    m.filler_hard, m.filler_soft = count_fillers(words or [], text)
    minutes = max(span / 60.0, 1e-6)
    m.fillers_per_min = round((m.filler_hard + sum(m.filler_soft.values())) / minutes, 1)
    return m


def _downsample_nan(t: np.ndarray, v: np.ndarray, n: int = 300):
    """구간별 중앙값(무성음만 있는 구간은 None)."""
    if len(t) == 0:
        return []
    edges = np.linspace(0, len(t), num=min(n, len(t)) + 1).astype(int)
    out = []
    for a, b in zip(edges[:-1], edges[1:]):
        seg = v[a:b]
        seg = seg[~np.isnan(seg)]
        tc = round(float(t[(a + b - 1) // 2]), 2)
        out.append((tc, round(float(np.median(seg)), 2) if len(seg) >= max(1, (b - a) // 3) else None))
    return out
