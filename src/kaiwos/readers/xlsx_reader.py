from __future__ import annotations

from pathlib import Path

from .document import Document, Page, Table


def _guess_header(rows: list[list[str]]) -> int | None:
    """Dòng tiêu đề = dòng đầu tiên có >=2 ô chữ không rỗng và toàn bộ ô không phải số."""
    for i, r in enumerate(rows[:15]):
        cells = list(dict.fromkeys(c for c in r if c))   # bỏ trùng (ô gộp)
        if len(cells) >= 2 and all(not c.replace(".", "").replace(",", "").replace("-", "").isdigit() for c in cells):
            return i
    return None


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def read_xlsx(path: Path) -> Document:
    import openpyxl

    wb = openpyxl.load_workbook(str(path), data_only=True)
    doc = Document(path=path, kind="xlsx", metadata={"sheets": wb.sheetnames})
    for n, ws in enumerate(wb.worksheets, 1):
        # Ô gộp: lan giá trị ô góc trái trên ra toàn vùng để không mất dữ liệu
        merged = {}
        for rng in ws.merged_cells.ranges:
            v = ws.cell(rng.min_row, rng.min_col).value
            for r in range(rng.min_row, rng.max_row + 1):
                for c in range(rng.min_col, rng.max_col + 1):
                    merged[(r, c)] = v
        rows = []
        for r in range(1, ws.max_row + 1):
            rows.append([_fmt(merged.get((r, c), ws.cell(r, c).value)) for c in range(1, ws.max_column + 1)])
        while rows and not any(rows[-1]):
            rows.pop()
        if ws.sheet_state != "visible":
            doc.warnings.append(f"Sheet '{ws.title}' đang ẩn")
        blank = sum(1 for r in rows for c in r if not c)
        doc.tables.append(Table(rows=rows, sheet=ws.title, header_row=_guess_header(rows)))
        doc.pages.append(Page(n, f"[Sheet: {ws.title}]\n" + "\n".join(" | ".join(r) for r in rows if any(r))))
        doc.metadata.setdefault("blank_cells", {})[ws.title] = blank
    return doc


def read_csv(path: Path) -> Document:
    import csv
    from .text_readers import read_text_file

    base = read_text_file(path)
    rows = [r for r in csv.reader(base.pages[0].text.splitlines())]
    doc = Document(path=path, kind="csv", metadata=base.metadata, warnings=base.warnings,
                   pages=[Page(1, "\n".join(" | ".join(r) for r in rows))])
    doc.tables.append(Table(rows=rows, header_row=_guess_header(rows)))
    return doc
