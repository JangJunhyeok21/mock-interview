"""인라인 SVG 차트. 단일 시리즈 선(라벨·범례 불필요), 상태 띠(색+라벨), 툴팁은 report.js가 처리."""
from __future__ import annotations

import html
import json
import math

W, H = 900, 170
PAD_L, PAD_R, PAD_T, PAD_B = 44, 12, 12, 24


def _nice_ticks(lo: float, hi: float, n: int = 4) -> list[float]:
    if hi <= lo:
        hi = lo + 1
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = min((s * mag for s in (1, 2, 2.5, 5, 10) if s * mag >= raw), default=raw)
    start = math.floor(lo / step) * step
    ticks = []
    v = start
    while v <= hi + 1e-9:
        if v >= lo - 1e-9:
            ticks.append(round(v, 6))
        v += step
    return ticks


def _fmt(v: float) -> str:
    return f"{v:.0f}" if abs(v - round(v)) < 1e-6 else f"{v:.1f}"


def line_chart(points: list[tuple[float, float | None]], *, y_label: str, unit: str, x_max: float | None = None,
               y_range: tuple[float, float] | None = None, bands: list[tuple[float, float]] | None = None,
               band_label: str = "", aria: str = "") -> str:
    pts = [(t, v) for t, v in points if t is not None]
    vals = [v for _, v in pts if v is not None]
    if len(vals) < 2:
        return '<p class="muted">데이터가 부족해 그래프를 그리지 않았습니다.</p>'
    x0 = 0.0
    x1 = x_max or max(t for t, _ in pts) or 1
    lo, hi = y_range or (min(vals), max(vals))
    if hi - lo < 1e-6:
        hi = lo + 1
    ticks = _nice_ticks(lo, hi)
    lo, hi = min(lo, ticks[0]), max(hi, ticks[-1])
    pw, ph = W - PAD_L - PAD_R, H - PAD_T - PAD_B

    def sx(t):
        return PAD_L + (t - x0) / (x1 - x0) * pw

    def sy(v):
        v = min(max(v, lo), hi)  # 범위 밖 값은 축 안으로
        return PAD_T + (1 - (v - lo) / (hi - lo)) * ph

    parts = [f'<svg class="chart line" viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(aria or y_label)}" '
             f'data-unit="{html.escape(unit)}" data-x0="{x0}" data-x1="{x1}" data-padl="{PAD_L}" data-pw="{pw}" '
             f'data-points="{html.escape(json.dumps([[round(t, 2), v] for t, v in pts]))}">']
    for a, b in bands or []:
        if b <= x0 or a >= x1:
            continue
        parts.append(f'<rect class="band" x="{sx(max(a, x0)):.1f}" y="{PAD_T}" width="{max(1, sx(min(b, x1)) - sx(max(a, x0))):.1f}" height="{ph}">'
                     f'<title>{html.escape(band_label)} {a:.1f}~{b:.1f}초</title></rect>')
    for tv in ticks:
        y = sy(tv)
        parts.append(f'<line class="grid" x1="{PAD_L}" x2="{W - PAD_R}" y1="{y:.1f}" y2="{y:.1f}"/>')
        parts.append(f'<text class="tick" x="{PAD_L - 6}" y="{y + 4:.1f}" text-anchor="end">{_fmt(tv)}</text>')
    for tx in _nice_ticks(0, x1, 6):
        x = sx(tx)
        parts.append(f'<text class="tick" x="{x:.1f}" y="{H - 6}" text-anchor="middle">{int(tx) // 60}:{int(tx) % 60:02d}</text>')
    # 결측(무성음)에서 끊기는 경로
    d = []
    pen = False
    for t, v in pts:
        if v is None:
            pen = False
            continue
        d.append(f'{"L" if pen else "M"}{sx(t):.1f},{sy(v):.1f}')
        pen = True
    parts.append(f'<path class="series" d="{" ".join(d)}"/>')
    parts.append(f'<text class="axis-label" x="4" y="{PAD_T + 2}" dominant-baseline="hanging">{html.escape(unit)}</text>')
    parts.append('<line class="cross" x1="0" x2="0" y1="{0}" y2="{1}" visibility="hidden"/>'.format(PAD_T, PAD_T + ph))
    parts.append("</svg>")
    return "".join(parts)


def status_strip(track: list[tuple[int, int]], threshold: int = 70) -> str:
    """초 단위 카메라 응시 비율. 응시(good)/이탈(critical) 두 상태, 아래에 라벨 범례."""
    if not track:
        return '<p class="muted">영상 분석 데이터가 없습니다.</p>'
    n = max(t for t, _ in track) + 1
    pw = W - PAD_L - PAD_R
    cw = pw / n
    h = 18
    out = [f'<svg class="chart strip" viewBox="0 0 {W} {h + 22}" role="img" aria-label="초별 카메라 응시">']
    for t, pct in track:
        cls = "good" if pct >= threshold else "bad"
        gap = 2 if cw > 4 else 0
        out.append(f'<rect class="{cls}" x="{PAD_L + t * cw:.1f}" y="0" width="{max(cw - gap, 1):.1f}" height="{h}" rx="2">'
                   f'<title>{t // 60}:{t % 60:02d} 응시 {pct}%</title></rect>')
    for tx in _nice_ticks(0, n, 6):
        out.append(f'<text class="tick" x="{PAD_L + tx * cw:.1f}" y="{h + 16}" text-anchor="middle">{int(tx) // 60}:{int(tx) % 60:02d}</text>')
    out.append("</svg>")
    out.append('<div class="legend"><span><i class="sw good"></i>카메라 응시</span><span><i class="sw bad"></i>시선 이탈</span></div>')
    return "".join(out)


def trend_chart(history: list[dict]) -> str:
    pts = [(h["created"], h["total"]) for h in reversed(history) if h.get("total")]
    if len(pts) < 2:
        return '<p class="muted">세션이 2회 이상 쌓이면 점수 추이가 표시됩니다.</p>'
    pw, ph = W - PAD_L - PAD_R, H - PAD_T - PAD_B
    n = len(pts)

    def sx(i):
        return PAD_L + (i / (n - 1)) * pw

    def sy(v):
        return PAD_T + (1 - v / 100) * ph

    out = [f'<svg class="chart trend" viewBox="0 0 {W} {H}" role="img" aria-label="세션별 종합 점수 추이">']
    for tv in (0, 25, 50, 75, 100):
        out.append(f'<line class="grid" x1="{PAD_L}" x2="{W - PAD_R}" y1="{sy(tv):.1f}" y2="{sy(tv):.1f}"/>')
        out.append(f'<text class="tick" x="{PAD_L - 6}" y="{sy(tv) + 4:.1f}" text-anchor="end">{tv}</text>')
    d = " ".join(f'{"M" if i == 0 else "L"}{sx(i):.1f},{sy(v):.1f}' for i, (_, v) in enumerate(pts))
    out.append(f'<path class="series" d="{d}"/>')
    for i, (c, v) in enumerate(pts):
        out.append(f'<circle class="dot" cx="{sx(i):.1f}" cy="{sy(v):.1f}" r="4.5"/>'
                   f'<circle class="hit" cx="{sx(i):.1f}" cy="{sy(v):.1f}" r="12"><title>{html.escape(c)} · {v}점</title></circle>')
    c, v = pts[-1]
    out.append(f'<text class="value" x="{sx(n - 1) - 6:.1f}" y="{sy(v) - 10:.1f}" text-anchor="end">이번 {v}점</text>')
    for i in (0, n - 1):
        out.append(f'<text class="tick" x="{sx(i):.1f}" y="{H - 6}" text-anchor="{"start" if i == 0 else "end"}">{html.escape(pts[i][0][5:])}</text>')
    out.append("</svg>")
    return "".join(out)
