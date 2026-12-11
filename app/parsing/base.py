from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass, field


@dataclass
class Question:
    text: str
    category: str = ""
    context: str = ""  # 표의 '소재' 열 등 질문 앞에 붙는 맥락
    followups: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    script: str = ""
    source: str = ""
    answer_seconds: int | None = None
    enabled: bool = True
    confidence: float = 1.0
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Question":
        known = {k: d[k] for k in cls.__dataclass_fields__ if k in d}
        return cls(**known)

    @property
    def spoken(self) -> str:
        return to_spoken(self.text, self.context)


_SENT_END_RE = re.compile(
    r"(\?|[까요다오죠라네]|해\s?줘|세요|십시오|하시오|봐라|냐|니|가|지|래|나|어|야)[.!~\s]*$"
)


def _has_batchim(ch: str) -> bool:
    if not ("가" <= ch <= "힣"):
        return False
    return (ord(ch) - 0xAC00) % 28 != 0


def to_spoken(text: str, context: str = "") -> str:
    t = re.sub(r"\([^)]*\)", "", text)
    t = re.sub(r"\s+", " ", t).strip(" .:-")
    t = t.replace(":", ". ")
    if not _SENT_END_RE.search(t):
        if t.endswith("자기소개"):
            t = f"{t} 부탁드립니다."
        elif re.search(r"(으로|로)$", t):
            t = f"{t} 말씀해 주세요."
        else:
            t = f"{t}에 대해 말씀해 주세요."
    if context:
        t = f"{context} 관련 질문입니다. {t}"
    return t
