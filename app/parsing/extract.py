"""문서 형식별 원문 추출 → 공통 Block 목록.

Block 종류
- heading: level(1~6), text
- para: text
- item: text (목록 항목. indent 포함)
- table: rows(list[list[str]])
"""
from __future__ import annotations

import re
import struct
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET


@dataclass
class Block:
    kind: str
    text: str = ""
    level: int = 0
    rows: list[list[str]] = field(default_factory=list)


SUPPORTED = {".md", ".markdown", ".txt", ".docx", ".pdf", ".hwp", ".hwpx"}

_LIST_RE = re.compile(r"^\s*(?:[-*+•·▪◦○●□■◆◇]|\d{1,3}[.)]|[①-⑳])\s+")
_DASH_ITEM_RE = re.compile(r"^\s*[-•·]\s*(?!>)")


def extract(path: str | Path) -> list[Block]:
    p = Path(path)
    ext = p.suffix.lower()
    if ext in (".md", ".markdown"):
        return parse_markdown(_read_text(p))
    if ext == ".txt":
        return parse_plain_lines(_read_text(p).splitlines())
    if ext == ".docx":
        return extract_docx(p)
    if ext == ".pdf":
        return extract_pdf(p)
    if ext == ".hwp":
        return parse_plain_lines(extract_hwp_text(p).splitlines())
    if ext == ".hwpx":
        return parse_plain_lines(extract_hwpx_text(p).splitlines())
    raise ValueError(f"지원하지 않는 형식: {ext}")


def _read_text(p: Path) -> str:
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "cp949", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


# ---------------------------------------------------------------- markdown
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", s)]


def parse_markdown(text: str) -> list[Block]:
    blocks: list[Block] = []
    lines = text.splitlines()
    i = 0
    in_front = False
    para: list[str] = []

    def flush():
        if para:
            blocks.append(Block("para", " ".join(x.strip() for x in para)))
            para.clear()

    if lines and lines[0].strip() == "---":
        in_front = True
        i = 1
    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if in_front:
            if s == "---":
                in_front = False
            i += 1
            continue
        if not s or s in ("---", "***", "___"):
            flush()
            i += 1
            continue
        if s.startswith("```"):
            flush()
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                i += 1
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            flush()
            blocks.append(Block("heading", m.group(2).strip(), level=len(m.group(1))))
            i += 1
            continue
        if s.startswith("|") and i + 1 < len(lines) and _TABLE_SEP_RE.match(lines[i + 1]):
            flush()
            rows = [_split_row(s)]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_split_row(lines[i]))
                i += 1
            blocks.append(Block("table", rows=rows))
            continue
        if s.startswith(">"):
            flush()
            blocks.append(Block("quote", s.lstrip("> ").strip()))
            i += 1
            continue
        if _LIST_RE.match(line):
            flush()
            indent = len(line) - len(line.lstrip())
            blocks.append(Block("item", _LIST_RE.sub("", line, count=1).strip(), level=indent))
            i += 1
            continue
        para.append(line)
        i += 1
    flush()
    return blocks


# ---------------------------------------------------------------- plain lines (txt/pdf/hwp)
_HEADING_LIKE_RE = re.compile(r"^\s*(?:\*|#|\[|【|<|■|◆|▶|\d+\s*차|[IVX]+\.)")


def parse_plain_lines(lines: list[str]) -> list[Block]:
    blocks: list[Block] = []
    for raw in lines:
        line = raw.replace("\u3000", " ").rstrip()
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            m = re.match(r"^(#{1,6})\s*(.*)$", s)
            blocks.append(Block("heading", m.group(2).strip(), level=len(m.group(1))))
        elif s.startswith("->") or s.startswith("→") or s.startswith("=>"):
            blocks.append(Block("note", s.lstrip("-=>→ ").strip()))
        elif _DASH_ITEM_RE.match(s) or _LIST_RE.match(s):
            txt = _LIST_RE.sub("", s, count=1) if _LIST_RE.match(s) else _DASH_ITEM_RE.sub("", s, count=1)
            blocks.append(Block("item", txt.strip(), level=len(line) - len(line.lstrip())))
        elif s.startswith("*") and not s.startswith("**") and len(s) < 60:
            blocks.append(Block("heading", s.lstrip("* ").strip(), level=2))
        elif re.match(r"^[\[【<■◆▶]", s) and len(s) < 60 and not s.rstrip().endswith("?"):
            blocks.append(Block("heading", s.strip("[]【】<>■◆▶ "), level=2))
        else:
            blocks.append(Block("para", s))
    return blocks


# ---------------------------------------------------------------- docx
def extract_docx(p: Path) -> list[Block]:
    import docx  # python-docx

    d = docx.Document(str(p))
    blocks: list[Block] = []
    body = d.element.body
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            para = Paragraph(child, d)
            text = para.text.strip()
            if not text:
                continue
            style = (para.style.name or "").lower() if para.style is not None else ""
            m = re.search(r"(heading|제목)\s*(\d)", style)
            if m:
                blocks.append(Block("heading", text, level=int(m.group(2))))
            elif "list" in style or "목록" in style:
                blocks.append(Block("item", text))
            else:
                blocks.extend(parse_plain_lines(text.splitlines()))
        elif tag == "tbl":
            t = Table(child, d)
            rows = []
            for r in t.rows:
                cells = []
                for c in r.cells:
                    cells.append(" ".join(c.text.split()))
                rows.append(cells)
            if rows:
                blocks.append(Block("table", rows=rows))
    return blocks


# ---------------------------------------------------------------- pdf
def extract_pdf(p: Path) -> list[Block]:
    import pymupdf

    lines: list[str] = []
    with pymupdf.open(str(p)) as doc:
        for page in doc:
            lines.extend(page.get_text().splitlines())
    return parse_plain_lines(lines)


# ---------------------------------------------------------------- hwp (HWP 5.0 binary)
_EXT_CTRL = set(range(1, 10)) | {11, 12} | set(range(14, 24))


def _decode_para_text(rec: bytes) -> str:
    n = len(rec) // 2
    codes = struct.unpack(f"<{n}H", rec[: n * 2])
    out = []
    i = 0
    while i < n:
        c = codes[i]
        if c < 32:
            if c in _EXT_CTRL:
                i += 8
                continue
            if c in (10, 13):
                out.append("\n")
            elif c == 9:
                out.append("\t")
            i += 1
            continue
        out.append(chr(c))
        i += 1
    return "".join(out)


def extract_hwp_text(p: Path) -> str:
    import olefile

    ole = olefile.OleFileIO(str(p))
    try:
        header = ole.openstream("FileHeader").read()
        flags = struct.unpack("<I", header[36:40])[0]
        compressed = bool(flags & 1)
        if flags & 2:
            raise ValueError("암호가 걸린 HWP 파일은 읽을 수 없습니다.")
        sections = sorted(
            (e for e in ole.listdir() if e[0] == "BodyText"),
            key=lambda e: int(re.sub(r"\D", "", e[1]) or 0),
        )
        paras: list[str] = []
        for entry in sections:
            data = ole.openstream(entry).read()
            if compressed:
                data = zlib.decompress(data, -15)
            i = 0
            while i + 4 <= len(data):
                h = struct.unpack("<I", data[i : i + 4])[0]
                i += 4
                tag = h & 0x3FF
                size = (h >> 20) & 0xFFF
                if size == 0xFFF:
                    size = struct.unpack("<I", data[i : i + 4])[0]
                    i += 4
                rec = data[i : i + size]
                i += size
                if tag == 67:  # HWPTAG_PARA_TEXT
                    paras.append(_decode_para_text(rec))
        return "\n".join(x.strip("\r\n") for x in paras)
    finally:
        ole.close()


def extract_hwpx_text(p: Path) -> str:
    out: list[str] = []
    with zipfile.ZipFile(p) as z:
        names = sorted(
            (n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n)),
            key=lambda n: int(re.sub(r"\D", "", n)),
        )
        for n in names:
            root = ET.fromstring(z.read(n))
            for para in root.iter():
                if para.tag.endswith("}p"):
                    texts = [t.text or "" for t in para.iter() if t.tag.endswith("}t")]
                    line = "".join(texts).strip()
                    if line:
                        out.append(line)
    return "\n".join(out)
