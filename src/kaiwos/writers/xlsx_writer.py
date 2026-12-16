"""Xuất Excel: công thức thật, định dạng VNĐ, cố định tiêu đề, bộ lọc."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .common import Meta

FORMATS = {
    "vnd": '#,##0" ₫"',        # phân cách hàng nghìn
    "num": "#,##0.##",
    "int": "#,##0",
    "pct": "0.00%",
    "date": "dd/mm/yyyy",
    "text": "@",
}
_THIN = Side(style="thin", color="BFBFBF")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


@dataclass
class Col:
    header: str
    key: str
    fmt: str = "text"
    width: int = 16
    formula: str | None = None   # mẫu công thức theo dòng, VD "={qty}*{price}" ({key} -> ô cùng dòng)
    total: bool = False          # thêm SUM ở dòng tổng


@dataclass
class SheetSpec:
    name: str
    columns: list[Col]
    rows: list[dict] = field(default_factory=list)
    title: str | None = None
    total_label: str = "TỔNG CỘNG"
    note: str | None = None


class Formula(str):
    """Công thức Excel do HỆ THỐNG tạo (đáng tin). Chuỗi thường bắt đầu bằng '=' vẫn bị vô hiệu hoá bởi _safe."""


def _safe(v):
    """Chặn chèn công thức ngoài ý muốn từ dữ liệu cào về (CSV/formula injection)."""
    if isinstance(v, Formula):
        return str(v)
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") and not v.replace(".", "", 1).lstrip("+-").isdigit():
        return "'" + v
    return v


def first_data_row(sp: SheetSpec) -> int:
    """Số dòng của dòng dữ liệu đầu tiên (để viết công thức tham chiếu chéo sheet): 4 dòng banner + tiêu đề/ghi chú + dòng trống + tiêu đề cột."""
    return 4 + (1 if sp.title else 0) + (1 if sp.note else 0) + 1 + 1 + 1


def write_xlsx(path: str | Path, sheets: list[SheetSpec], meta: Meta) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    for sp in sheets:
        ws = wb.create_sheet(sp.name[:31])
        r = 1
        for i, line in enumerate(meta.lines()):
            c = ws.cell(r, 1, line)
            c.font = Font(italic=True, bold=(i == 3), color="C00000" if i == 3 else "595959", size=9)
            r += 1
        if sp.title:
            ws.cell(r, 1, sp.title).font = Font(bold=True, size=13)
            r += 1
        if sp.note:
            ws.cell(r, 1, sp.note).font = Font(italic=True, size=9)
            r += 1
        r += 1
        hdr = r
        for j, col in enumerate(sp.columns, 1):
            c = ws.cell(hdr, j, col.header)
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F4E78")
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = _BORDER
            ws.column_dimensions[get_column_letter(j)].width = col.width
        letters = {c.key: get_column_letter(j) for j, c in enumerate(sp.columns, 1)}
        first = hdr + 1
        for k, row in enumerate(sp.rows):
            rr = first + k
            for j, col in enumerate(sp.columns, 1):
                if col.formula:
                    val = col.formula.format(**{key: f"{ltr}{rr}" for key, ltr in letters.items()})
                else:
                    val = _safe(row.get(col.key))
                c = ws.cell(rr, j, val)
                c.number_format = FORMATS.get(col.fmt, "@")
                if col.fmt == "link" and str(val or "").startswith(("http://", "https://", "file://")):
                    c.hyperlink, c.style = val, "Hyperlink"
                c.border = _BORDER
                if col.fmt == "text":
                    c.alignment = Alignment(wrap_text=True, vertical="top")
        last = first + len(sp.rows) - 1
        if sp.rows and any(c.total for c in sp.columns):
            tr = last + 1
            ws.cell(tr, 1, sp.total_label).font = Font(bold=True)
            for j, col in enumerate(sp.columns, 1):
                if col.total:
                    c = ws.cell(tr, j, f"=SUM({get_column_letter(j)}{first}:{get_column_letter(j)}{last})")
                    c.number_format = FORMATS[col.fmt]
                    c.font = Font(bold=True)
                    c.fill = PatternFill("solid", fgColor="DDEBF7")
                    c.border = _BORDER
        ws.freeze_panes = ws.cell(first, 1)
        ws.auto_filter.ref = f"A{hdr}:{get_column_letter(len(sp.columns))}{max(last, hdr)}"
    wb.save(path)
    return path
