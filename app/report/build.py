from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..paths import resource_root
from ..storage.sessions import history
from .charts import line_chart, status_strip, trend_chart

RAW_KEYS = {
    "voice": ["overall_sps", "rate_sps", "f0_mean", "f0_std_st", "f0_range_st", "rising_end_ratio", "intensity_mean",
              "tail_drop_db", "breath_group_mean", "breath_group_max", "latency", "fillers_per_min", "filler_soft"],
    "face": ["look_ratio", "face_ratio", "blinks_per_min", "smile_ratio", "frown_ratio", "head_yaw_std",
             "head_pitch_std", "head_roll_mean", "shoulder_tilt_mean", "hand_face_count", "baseline_calibrated"],
}


def _charts(r: dict) -> dict:
    out = {}
    v = r.get("voice")
    if v and v.get("pitch_track"):
        dur = v.get("duration") or None
        out["pitch"] = line_chart([tuple(p) for p in v["pitch_track"]], y_label="음 높낮이", unit="st", x_max=dur,
                                  y_range=(-8, 8), aria="시간에 따른 음 높낮이")
        out["intensity"] = line_chart([tuple(p) for p in v["intensity_track"]], y_label="성량", unit="dB", x_max=dur,
                                      y_range=(30, 90), bands=[tuple(p) for p in v.get("pauses", [])], band_label="쉼",
                                      aria="시간에 따른 성량")
    f = r.get("face")
    if f and f.get("look_track"):
        out["gaze"] = status_strip([tuple(p) for p in f["look_track"]])
    return out


def _raw(r: dict) -> dict:
    out = {}
    for group, keys in RAW_KEYS.items():
        src = r.get(group) or {}
        for k in keys:
            if k in src:
                out[f"{group}.{k}"] = src[k]
    return out


def build_report(session_dir: str | Path) -> Path:
    d = Path(session_dir)
    data = json.loads((d / "analysis.json").read_text(encoding="utf-8"))
    results = data["results"]
    for r in results:
        r["charts"] = _charts(r)
        r["raw"] = _raw(r)
    issues = Counter()
    example = {}
    for r in results:
        for it in r["score"]["items"]:
            if not it["ok"]:
                label = it["label"].split(" (")[0]
                issues[label] += 1
                example.setdefault(label, it["feedback"][:80])
    top = [(k, n, example[k]) for k, n in issues.most_common(3)]
    env = Environment(loader=FileSystemLoader(str(resource_root() / "report")), autoescape=select_autoescape(["html", "j2"]))
    tpl = env.get_template("template.html.j2")
    hist = history()
    if not any(h.get("dir") == str(d) for h in hist):
        hist.insert(0, data["summary"])
    html_text = tpl.render(s=data["summary"], results=results, trend=trend_chart(hist), top_issues=top)
    out = d / "report.html"
    out.write_text(html_text, encoding="utf-8")
    (d / "report.md").write_text(build_markdown(data), encoding="utf-8")
    return out


def build_markdown(data: dict) -> str:
    s = data["summary"]
    lines = [
        f"# 모의면접 기록 — {s['title']} ({s['created']})",
        "",
        f"> 종합 {s['total']}점 · 음성 {s['group_scores'].get('voice', '–')} · 영상 {s['group_scores'].get('video', '–')} · 구성 {s['group_scores'].get('content', '–')}",
        "> 전사문과 전달력 지적을 정리한 파일입니다. LLM에 넘기면 답변 내용 피드백을 이어서 받을 수 있습니다.",
        "",
    ]
    for i, r in enumerate(data["results"], 1):
        tag = " (꼬리질문)" if r.get("is_followup") else ""
        lines += [f"## Q{i}. {r['text']}{tag}", "",
                  f"- 답변 시간: {r['answer_dur']:.0f}초 / 제한 {r['limit']}초 · 종합 {r['score']['total']}점", ""]
        lines += ["**답변 전사**", "", (r["transcript"].get("text") or "(인식 실패)"), ""]
        bad = [it for it in r["score"]["items"] if not it["ok"]]
        if bad:
            lines.append("**전달력 지적**")
            lines += [f"- {it['label']} ({it['value']}): {it['feedback']}" for it in bad]
            lines.append("")
        c = r.get("content") or {}
        if c.get("missed"):
            lines += [f"**빠진 키워드**: {', '.join(c['missed'])}", ""]
    return "\n".join(lines)
