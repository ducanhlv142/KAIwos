"""Tách văn bản pháp luật tiếng Việt theo Điều / Khoản, giữ số trang để trích dẫn."""
from __future__ import annotations

import re
from dataclasses import dataclass

from kaiwos.readers.document import Document

_ARTICLE = re.compile(r"^\s*Điều\s+(\d+[a-z]?)\s*[.:]\s*(.*)$")
_CLAUSE = re.compile(r"^\s*(\d+)\.\s+(\S.*)$")
MAX_CHARS = 600     # mô hình embedding đa ngôn ngữ cắt ở ~128 token


@dataclass
class Chunk:
    article: str | None
    article_title: str
    clause: str | None
    page: int
    text: str            # nội dung gốc của chunk (không kèm tiền tố)

    def label(self) -> str:
        parts = []
        if self.article:
            parts.append(f"Điều {self.article}")
        if self.clause:
            parts.append(f"khoản {self.clause}")
        return ", ".join(parts) or "(phần mở đầu)"


def _split_long(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    out, cur = [], ""
    for sent in re.split(r"(?<=[.;:])\s+", text):
        if cur and len(cur) + len(sent) + 1 > limit:
            out.append(cur)
            cur = ""
        cur = f"{cur} {sent}".strip()
        while len(cur) > limit:           # câu quá dài
            out.append(cur[:limit])
            cur = cur[limit:]
    if cur:
        out.append(cur)
    return out


def split_legal(doc: Document, max_chars: int = MAX_CHARS) -> list[Chunk]:
    """Duyệt từng dòng theo trang; mỗi (Điều, Khoản) thành một chunk, khoản dài thì chia nhỏ."""
    chunks: list[Chunk] = []
    art, art_title, clause = None, "", None
    buf: list[str] = []
    buf_page = 1

    def flush():
        nonlocal buf
        text = " ".join(x.strip() for x in buf if x.strip()).strip()
        if text:
            for piece in _split_long(text, max_chars):
                chunks.append(Chunk(art, art_title, clause, buf_page, piece))
        buf = []

    for page in doc.pages:
        for line in page.text.splitlines():
            if not line.strip():
                continue
            m = _ARTICLE.match(line)
            if m:
                flush()
                art, art_title, clause, buf_page = m.group(1), m.group(2).strip(), None, page.number
                continue
            c = _CLAUSE.match(line) if art else None
            if c:
                flush()
                clause, buf_page = c.group(1), page.number
                buf.append(c.group(2))
                continue
            if not buf:
                buf_page = page.number
            buf.append(line)
    flush()
    return chunks
