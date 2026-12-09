from __future__ import annotations

from pathlib import Path

from .document import Document, Page, Table

__all__ = ["read_any", "Document", "Page", "Table"]

_TEXT = {".txt", ".md"}
_HTML = {".html", ".htm"}


def read_any(path: str | Path) -> Document:
    """Đọc mọi định dạng hỗ trợ -> Document (text + bảng + metadata + số trang)."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(p)
    ext = p.suffix.lower()
    if ext == ".pdf":
        from .pdf_reader import read_pdf
        return read_pdf(p)
    if ext == ".docx":
        from .docx_reader import read_docx
        return read_docx(p)
    if ext in {".xlsx", ".xlsm"}:
        from .xlsx_reader import read_xlsx
        return read_xlsx(p)
    if ext == ".xls":
        import pandas as pd
        from .xlsx_reader import _guess_header
        doc = Document(path=p, kind="xls")
        for n, (name, df) in enumerate(pd.read_excel(p, sheet_name=None, header=None).items(), 1):
            rows = [["" if str(v) == "nan" else str(v) for v in r] for r in df.values.tolist()]
            doc.tables.append(Table(rows=rows, sheet=name, header_row=_guess_header(rows)))
            doc.pages.append(Page(n, f"[Sheet: {name}]\n" + "\n".join(" | ".join(r) for r in rows)))
        return doc
    if ext == ".csv":
        from .xlsx_reader import read_csv
        return read_csv(p)
    if ext in _TEXT:
        from .text_readers import read_text_file
        return read_text_file(p)
    if ext in _HTML:
        from .text_readers import read_html
        return read_html(p)
    if ext == ".zip":
        from .zip_reader import read_zip
        return read_zip(p, read_any)
    raise ValueError(f"Định dạng chưa hỗ trợ: {ext}")
