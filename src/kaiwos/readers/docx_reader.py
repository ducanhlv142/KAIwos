from __future__ import annotations

from pathlib import Path

from .document import Document, Page, Table


def read_docx(path: Path) -> Document:
    import docx

    d = docx.Document(str(path))
    lines = [p.text for p in d.paragraphs if p.text.strip()]
    doc = Document(path=path, kind="docx", pages=[Page(1, "\n".join(lines))])
    for t in d.tables:
        rows = [[c.text.strip() for c in r.cells] for r in t.rows]
        doc.tables.append(Table(rows=rows))
    cp = d.core_properties
    doc.metadata.update(title=cp.title or "", author=cp.author or "")
    doc.warnings.append("DOCX không có số trang cố định; toàn văn gộp thành trang 1")
    return doc
