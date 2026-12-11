"""Block 목록 → Question 목록 휴리스틱."""
from __future__ import annotations

import re
from pathlib import Path

from .base import Question
from .extract import Block, extract

STRONG_END = re.compile(
    r"(\?|나요|까요|가요|니까|는가|은가|인가|던가|는지|은지|을지|할지|냐|니|래요|줄래요|겠어요|었어요|세요|"
    r"해\s?주세요|해\s?보세요|해\s?달라|해달라|해\s?줘|하시오|봐라|말해라|해\s?봐|하라)[\s?.!~]*$"
)
TOPIC_WORDS = re.compile(
    r"(자기\s?소개|지원\s?동기|장점|단점|강점|약점|성격|경험|이유|포부|계획|목표|설명|소개|각오|역량|입사\s?후|"
    r"하고\s?싶은\s?말|궁금한|영어로|차이|비전|가치관|존경|스트레스|취미|특기|실패|성공|갈등|협업|리더십)"
)
NOT_QUESTION_HEAD = re.compile(r"(질문|질문들|목록|정리|리스트|형식|요약|팁|전략|일정|참고|출처|후기|틀|복기|가이드|체크|구성|기초)(\s*\([^)]*\))?\s*$")
NUM_PREFIX = re.compile(
    r"^\s*(?:질문\s*\d+(?:\s*\+\s*a)?\s*[.:)]?|[A-Za-z]{0,2}\d{1,3}(?:-[a-z0-9])?\s*[.)]|Q\s*\d+\s*[.:)]?|[①-⑳])\s*"
)
LABEL_RE = re.compile(r"^\s*(?:질문|Q)\s*\d+(\s*\+\s*a)?\s*[.:)]?\s*(.*)$", re.I)
INTERVIEWER_RE = re.compile(r"면접관\s*[A-Za-z가-힣0-9]?\s*[:：]?")
FOLLOW_PREFIX = re.compile(r"^\s*(?:↳|└|ㄴ\s|\+\s*a\b|꼬리(?:질문)?\s*[:：])\s*")
FOLLOW_CUE = re.compile(r"^(그럼|그러면|그래서|만약에|그렇다면|그게|그건|왜\s|어느\s쪽|그\s경험)")
KEYWORD_LINE = re.compile(r"^\**\s*(키워드|keyword|핵심)\s*[:：]\s*(.+?)\**$", re.I)
# "17-1. 그 의견을 낸 사람은?" / "Q1-2." / "1-a." → 바로 앞 본질문의 꼬리질문
SUBNUM = re.compile(r"^\s*(?:Q\s*)?(\d{1,3})\s*[-–]\s*(\d{1,2}|[a-zA-Z])\s*[.)]?\s+(.+)$")
LEAD_BULLET = re.compile(r"^[·•‧∙・]\s*")
TIME_LINE = re.compile(r"^\**\s*(?:답변\s*)?(?:시간|제한\s*시간)\s*[:：]\s*(\d+)\s*(초|분)", re.I)
INLINE_FOLLOW = re.compile(r"\s*[└↳]\s*")
SCHEDULE_LINE = re.compile(r"[:：]\s*\d+\s*(?:분|초|min|sec)\s*$", re.I)
ARROW = re.compile(r"\s*(?:->|→|=>)\s*")
SUB_MARKER = re.compile(r"^(?:\(?\d{1,2}\)|[①-⑳]|[a-z][.)])$")  # 본질문(Q1.) 아래 1) 2) ① ② a) = 꼬리질문


def clean(text: str) -> str:
    t = text
    t = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", t)
    t = re.sub(r"\[\[([^\]]+)\]\]", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"<br\s*/?>", " ", t)
    t = t.replace("**", "").replace("__", "").replace("`", "")
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def strip_num(text: str) -> str:
    return NUM_PREFIX.sub("", text, count=1).strip()


def question_score(text: str) -> float:
    t = clean(text).strip(" \"'“”‘’")
    if not t or len(t) < 2:
        return 0.0
    if len(t) > 220:
        return 0.1
    if STRONG_END.search(t):
        return 0.95
    if "?" in t and len(t) <= 120:
        return 0.85
    if TOPIC_WORDS.search(t) and len(t) <= 40:
        return 0.6
    return 0.1


def time_hint(text: str) -> int | None:
    t = clean(text)
    if "자기소개" in t or "자기 소개" in t:
        m = re.search(r"(\d+)\s*분", t)
        if m:
            return int(m.group(1)) * 60
        m = re.search(r"(\d+)\s*초", t)
        if m:
            return int(m.group(1))
    m = re.search(r"\((?:[^)]*?\s)?(\d+)\s*(분|초)(?:\s[^)]*)?\)", t)
    if m:
        n = int(m.group(1))
        return n * 60 if m.group(2) == "분" else n
    return None


def _quoted(text: str) -> list[str]:
    return [q.strip() for q in re.findall(r"[\"“]([^\"”]{4,})[\"”]", text) if "?" in q or STRONG_END.search(q)]


class _Builder:
    def __init__(self, source: str):
        self.source = source
        self.items: list[Question] = []
        self.category = ""
        self.section: Question | None = None  # 제목형 질문: 아래 본문을 스크립트로 흡수
        self.section_level = 0
        self.last: Question | None = None
        self.pending_label: str | None = None  # "질문 3. 면접관 B" 같은 라벨 다음 줄이 질문
        self.just_added = False
        self.from_label = False  # 마지막 질문이 "Q1." / "질문 1." 라벨로 시작했는지

    def add(self, text: str, score: float, *, context: str = "", section: bool = False) -> Question:
        t = clean(text)
        q = Question(
            text=t,
            category=self.category,
            context=clean(context),
            source=self.source,
            answer_seconds=time_hint(t),
            enabled=score >= 0.55,
            confidence=round(score, 2),
        )
        self.items.append(q)
        self.last = q
        self.section = q if section else None
        self.just_added = True
        self.from_label = False
        return q

    def demote_empty_section(self) -> None:
        """내용 없이 바로 표·하위 제목이 온 제목형 질문은 주제였던 것으로 보고 카테고리로 바꾼다."""
        q = self.section
        if q is not None and q is self.last and not (q.script or q.keywords or q.followups):
            self.items.remove(q)
            self.category = q.text
            self.last = self.items[-1] if self.items else None
        self.section = None

    def follow(self, text: str) -> None:
        """꼬리질문 추가. "A? └ B?"처럼 이어진 것은 나누고, "질문? → 답변메모"의 메모는 본질문 스크립트로."""
        if not self.last:
            return
        q = self.last
        for part in INLINE_FOLLOW.split(clean(FOLLOW_PREFIX.sub("", text))):
            part = FOLLOW_PREFIX.sub("", part).strip()
            if not part:
                continue
            pieces = ARROW.split(part, maxsplit=1)
            ftext = strip_num(pieces[0]).strip(" :：-")
            memo = pieces[1].strip() if len(pieces) > 1 else ""
            if len(ftext) >= 2 and ftext not in q.followups:
                q.followups.append(ftext)
            if memo:
                line = f"↳ {ftext}: {memo}" if ftext else memo
                q.script = (q.script + "\n" + line).strip() if q.script else line
        self.just_added = True

    def note(self, text: str) -> None:
        q = self.section or self.last
        if not q:
            return
        t = clean(text)
        tm = TIME_LINE.match(t)
        if tm:
            n = int(tm.group(1))
            q.answer_seconds = n * 60 if tm.group(2) == "분" else n
            return
        m = KEYWORD_LINE.match(t)
        if m:
            q.keywords.extend(k.strip() for k in re.split(r"[/,·|]", m.group(2)) if k.strip())
            return
        q.script = (q.script + "\n" + t).strip() if q.script else t


def _table(b: _Builder, rows: list[list[str]]) -> None:
    if not rows:
        return
    b.demote_empty_section()
    header = [clean(c) for c in rows[0]]
    qcol = next((i for i, h in enumerate(header) if "질문" in h or h.lower() in ("question", "q")), None)
    body = rows[1:]
    if qcol is None:
        counts = [sum(1 for r in rows if i < len(r) and question_score(r[i]) >= 0.9) for i in range(len(header))]
        if not counts or max(counts) == 0:
            return
        qcol = counts.index(max(counts))
        body = rows if question_score(rows[0][qcol]) >= 0.9 else rows[1:]
    script_cols = [i for i, h in enumerate(header) if i != qcol and re.search(r"답변|답|축|메모|포인트|비고", h)]
    kw_cols = [i for i, h in enumerate(header) if re.search(r"키워드|keyword", h, re.I)]
    ctx_col = None
    if qcol > 0 and header[0] not in ("#", "No", "no", "번호", "") and 0 not in script_cols:
        ctx_col = 0
    last_ctx = ""
    for r in body:
        if qcol >= len(r):
            continue
        cell = r[qcol]
        first = r[0].strip() if r else ""
        if not clean(cell):
            continue
        if first.startswith("↳") or FOLLOW_PREFIX.match(cell) or re.match(r"^\d+\s*[-–]\s*\w+$", first):
            b.follow(cell)
            continue
        ctx = ""
        if ctx_col is not None:
            ctx = clean(r[ctx_col]) or last_ctx
            last_ctx = ctx
        q = b.add(cell, max(question_score(cell), 0.7), context=ctx)
        for i in script_cols:
            if i < len(r) and clean(r[i]):
                q.script = (q.script + "\n" + clean(r[i])).strip()
        for i in kw_cols:
            if i < len(r):
                q.keywords.extend(k.strip() for k in re.split(r"[/,·]", clean(r[i])) if k.strip())
    b.section = None


def blocks_to_questions(blocks: list[Block], source: str = "", loose_items: bool = True) -> list[Question]:
    b = _Builder(source)
    for blk in blocks:
        kind = blk.kind
        if kind == "heading":
            text = clean(blk.text)
            sm = SUBNUM.match(text)
            if sm and blk.level >= 3 and b.last is not None:
                b.follow(sm.group(3))
                b.section = b.last
                continue
            body = strip_num(text)
            numbered = body != text
            b.pending_label = None
            if b.section is not None and blk.level > b.section_level:
                b.demote_empty_section()
            if blk.level <= 2:
                b.category = body
                b.section = None
                continue
            is_q = (question_score(body) >= 0.6 or numbered) and not NOT_QUESTION_HEAD.search(body)
            if is_q:
                b.add(body, max(question_score(body), 0.7), section=True)
                b.section_level = blk.level
            else:
                b.category = body
                b.section = None
            continue

        if kind == "table":
            b.pending_label = None
            _table(b, blk.rows)
            continue

        text = LEAD_BULLET.sub("", clean(blk.text))
        if not text:
            continue

        if kind == "note":
            b.note(text)
            continue

        # "시간: 90초" / "키워드: …" 줄은 직전 질문에 붙인다
        if b.last is not None and kind in ("para", "item") and (TIME_LINE.match(text) or KEYWORD_LINE.match(text)):
            b.note(text)
            continue

        # "17-1. …" 하위 번호 = 꼬리질문
        sm = SUBNUM.match(text)
        if sm and kind in ("para", "item"):
            b.pending_label = None
            if b.last is not None:
                b.follow(sm.group(3))
            else:
                b.add(sm.group(3), max(question_score(sm.group(3)), 0.7))
            continue

        # "질문 3. 면접관 B" 라벨
        m = LABEL_RE.match(text)
        if m and kind in ("para", "item"):
            rest = INTERVIEWER_RE.sub("", m.group(2)).strip(" :：.-")
            is_follow = bool(m.group(1))
            if len(rest) < 4 or question_score(rest) < 0.5 and len(rest) < 15:
                b.pending_label = "follow" if is_follow else "q"
                continue
            if is_follow:
                b.follow(rest)
            else:
                b.add(rest, max(question_score(rest), 0.8))
                b.from_label = True
            continue

        # Q1. 본질문 아래 "1) …" "① …" 목록 = 꼬리질문
        if kind == "item" and SUB_MARKER.match(blk.marker) and b.last is not None and (b.from_label or b.section is not None):
            if question_score(text) >= 0.5:
                b.follow(text)
                continue

        if b.pending_label:
            if text.startswith("(") and text.endswith(")"):
                continue
            mode = b.pending_label
            b.pending_label = None
            if mode == "follow":
                b.follow(text)
            else:
                b.add(text, max(question_score(text), 0.8))
                b.from_label = True
            continue

        if FOLLOW_PREFIX.match(text):
            b.follow(text)
            continue

        if INLINE_FOLLOW.search(text) and not FOLLOW_PREFIX.match(text):
            head, tail = INLINE_FOLLOW.split(text, maxsplit=1)
            hs = strip_num(ARROW.split(head, maxsplit=1)[0])
            if b.section is None and question_score(hs) >= 0.9:
                b.add(hs, question_score(hs))
                rest = ARROW.split(head, maxsplit=1)
                if len(rest) > 1 and rest[1].strip():
                    b.note(rest[1])
            elif head.strip():
                b.note(head)
            b.follow(tail)
            continue

        if b.section is not None:
            quoted = _quoted(text)
            if quoted and kind == "item":
                for q in quoted:
                    b.section.followups.append(q)
                continue
            b.note(text)
            continue

        if kind == "quote":
            continue

        parts = ARROW.split(text, maxsplit=1)
        left = strip_num(parts[0].strip())
        right = parts[1] if len(parts) > 1 else ""
        score = question_score(left)
        if SCHEDULE_LINE.search(left) and "?" not in left:
            b.just_added = False
            continue  # "자기소개와 지원동기: 5분" 같은 진행 시간표
        numbered = left != parts[0].strip() or bool(re.match(r"\d", blk.marker))
        if (numbered or kind == "para") and score < 0.9 and len(left) <= 40 and (" · " in left or NOT_QUESTION_HEAD.search(left)):
            b.category = left
            b.just_added = False
            continue
        threshold = 0.5 if kind == "item" else 0.9
        if kind == "item" and not loose_items and score < 0.9:
            score = min(score, 0.4)  # md 목록의 명사형 항목은 후보로만(기본 해제)
            threshold = 0.4
        if score >= threshold:
            if (
                b.last is not None
                and b.just_added
                and kind == "para"
                and FOLLOW_CUE.match(left)
                and b.last.source == source
            ):
                b.follow(left)
            else:
                b.add(left, score)
            if right.strip():
                b.note(right)
            continue
        b.just_added = False
        if b.last is not None and kind == "para" and not b.section:
            # 질문 바로 아래 일반 문단은 답변 메모로 본다
            pass
    return b.items


def parse_file(path: str | Path) -> list[Question]:
    p = Path(path)
    loose = p.suffix.lower() not in (".md", ".markdown")
    return blocks_to_questions(extract(p), source=p.name, loose_items=loose)


def _norm(t: str) -> str:
    return re.sub(r"[\s?.!,~\"'“”]", "", t)


def parse_files(paths: list[str | Path]) -> tuple[list[Question], list[str]]:
    out: list[Question] = []
    errors: list[str] = []
    seen: set[str] = set()
    for p in paths:
        try:
            for q in parse_file(p):
                key = _norm(q.context + q.text)
                if key in seen:
                    continue
                seen.add(key)
                out.append(q)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{Path(p).name}: {e}")
    return out, errors
