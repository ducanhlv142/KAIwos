"""Cấu trúc dữ liệu chung cho mọi reader."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Page:
    number: int                      # đánh số từ 1, dùng để trích dẫn
    text: str
    ocr: bool = False
    ocr_confidence: float | None = None   # 0-100, chỉ có khi ocr=True


@dataclass
class Table:
    rows: list[list[str]]
    page: int | None = None          # trang PDF/DOCX
    sheet: str | None = None         # tên sheet Excel
    header_row: int | None = None    # chỉ số dòng tiêu đề (0-based) nếu nhận diện được


@dataclass
class Document:
    path: Path
    kind: str                        # pdf, docx, xlsx, csv, txt, md, html, zip
    pages: list[Page] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    children: list["Document"] = field(default_factory=list)   # file con của ZIP

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text)

    @property
    def page_count(self) -> int:
        return len(self.pages)
