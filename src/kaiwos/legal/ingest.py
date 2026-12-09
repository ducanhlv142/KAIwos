"""Nạp văn bản từ input/legal/ vào kho."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from kaiwos.readers import read_any

from .registry import Registry
from .store import LegalStore

_NO = re.compile(r"Số\s*:?\s*(\d+\s*/\s*\d{4}\s*/\s*[A-ZĐ][\w\-ĐĐ]*|\d+\s*/\s*\d{4}\s*/\s*[A-ZĐ\-]+)")


def guess_doc_no(text: str, filename: str) -> str | None:
    m = _NO.search(text[:3000]) or _NO.search(filename)
    return re.sub(r"\s+", "", m.group(1)) if m else None


@dataclass
class LegalIngestReport:
    ingested: list[str] = field(default_factory=list)       # "số hiệu: n chunk"
    unknown_no: list[str] = field(default_factory=list)     # file không nhận ra số hiệu
    not_in_registry: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def ingest_legal(store: LegalStore, registry: Registry, folder: str | Path = "input/legal") -> LegalIngestReport:
    rep = LegalIngestReport()
    for f in sorted(Path(folder).rglob("*")):
        if not f.is_file() or f.suffix.lower() not in {".pdf", ".docx", ".txt", ".md", ".html"}:
            continue
        try:
            doc = read_any(f)
            no = guess_doc_no(doc.text, f.name)
            if not no:
                rep.unknown_no.append(f.name)
                continue
            entry = registry.get(no)
            title = entry["title"] if entry else f.stem
            if not entry:
                rep.not_in_registry.append(no)
            n = store.add_document(doc, doc_no=no, doc_title=title)
            rep.ingested.append(f"{no}: {n} đoạn")
        except Exception as e:  # noqa: BLE001
            rep.errors.append(f"{f.name}: {e}")
    return rep
