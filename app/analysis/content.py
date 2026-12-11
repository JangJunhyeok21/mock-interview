"""오프라인 내용 지표: 준비 키워드 일치율, 답변 시간 활용."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field


@dataclass
class ContentMetrics:
    keywords: list[str] = field(default_factory=list)
    hit: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    coverage: float | None = None
    auto_keywords: bool = False
    time_used_ratio: float = 0.0

    def to_dict(self):
        return asdict(self)


_NUM_UNIT = re.compile(r"\d+(?:[.,]\d+)?\s*(?:%|kW|W|ms|V|A|배|년|개월|명|회|시간|초|분|km|mm|cm|kg|위|등)")
_LATIN = re.compile(r"\b[A-Z][A-Za-z0-9\-]{1,}\b")


def _norm(s: str) -> str:
    return re.sub(r"[\s·,./\-–—()'\"“”‘’]", "", s).lower()


def split_keywords(keywords: list[str]) -> list[str]:
    out: list[str] = []
    for k in keywords:
        for part in re.split(r"[·/,|]|\s=\s|→", k):
            p = part.strip(" =")
            if len(_norm(p)) >= 2 and p not in out:
                out.append(p)
    return out[:20]


def auto_keywords(script: str) -> list[str]:
    found: list[str] = []
    for m in _NUM_UNIT.findall(script) + _LATIN.findall(script):
        m = m.strip()
        if m not in found:
            found.append(m)
    return found[:10]


def _hit(keyword: str, text_norm: str) -> bool:
    # 키워드 안의 의미 토큰(2자 이상)이 70% 이상 등장하면 맞힌 것으로 본다
    toks = [t for t in re.findall(r"[가-힣A-Za-z]{2,}|\d+(?:\.\d+)?", keyword)]
    if not toks:
        return _norm(keyword) in text_norm
    hits = 0
    for t in toks:
        tn = _norm(t)
        if tn in text_norm or (len(tn) >= 3 and re.fullmatch(r"[가-힣]+", tn) and tn[:-1] in text_norm):
            hits += 1
    return hits / len(toks) >= 0.7


def analyze_content(transcript: str, keywords: list[str], script: str, answer_dur: float, limit: float) -> ContentMetrics:
    m = ContentMetrics()
    kws = split_keywords(keywords)
    if not kws and script:
        kws = auto_keywords(script)
        m.auto_keywords = bool(kws)
    m.keywords = kws
    tn = _norm(transcript)
    if kws:
        m.hit = [k for k in kws if _hit(k, tn)]
        m.missed = [k for k in kws if k not in m.hit]
        m.coverage = round(len(m.hit) / len(kws), 2)
    if limit > 0:
        m.time_used_ratio = round(min(answer_dur / limit, 1.5), 2)
    return m
