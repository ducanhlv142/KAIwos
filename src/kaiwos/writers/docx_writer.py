"""Xuất Word: tiêu đề, mục lục, đoạn, danh sách, bảng."""
from __future__ import annotations

from pathlib import Path

import docx
from docx.enum.text import WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .common import Meta

# Khối nội dung: ("h", level, text) | ("p", text) | ("ul", [items]) | ("table", header, rows[, bề rộng cột cm]) | ("pagebreak",)
Block = tuple


def _field(par, instr: str) -> None:
    for t, extra in (("begin", None), (None, instr), ("separate", None), ("end", None)):
        run = par.add_run()
        if t:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), t)
        else:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = extra
        run._r.append(el)


def write_docx(path: str | Path, title: str, meta: Meta, blocks: list[Block], toc: bool = True) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    d = docx.Document()
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(12)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")

    d.add_heading(title, 0)
    for i, line in enumerate(meta.lines()):
        p = d.add_paragraph()
        r = p.add_run(line)
        r.italic, r.font.size = True, Pt(9)
        if i == 3:
            r.bold, r.font.color.rgb = True, RGBColor(0xC0, 0, 0)
    if toc:
        d.add_heading("Mục lục", 1)
        _field(d.add_paragraph(), 'TOC \\o "1-3" \\h \\z \\u')
        d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        # Word tự cập nhật mục lục khi mở file
        s = OxmlElement("w:updateFields")
        s.set(qn("w:val"), "true")
        d.settings.element.append(s)

    for b in blocks:
        kind = b[0]
        if kind == "h":
            d.add_heading(b[2], b[1])
        elif kind == "p":
            d.add_paragraph(b[1])
        elif kind == "ul":
            for it in b[1]:
                d.add_paragraph(it, style="List Bullet")
        elif kind == "table":
            _, header, rows, *widths = b
            t = d.add_table(rows=1, cols=len(header))
            t.style = "Table Grid"
            for j, h in enumerate(header):
                cell = t.rows[0].cells[j]
                cell.text = ""
                run = cell.paragraphs[0].add_run(str(h))
                run.bold = True
            for row in rows:
                cells = t.add_row().cells
                for j, v in enumerate(row):
                    cells[j].text = "" if v is None else str(v)
            if widths:                       # bảng nhiều số: chữ 10 và cột vừa số, không để số gãy dòng
                t.autofit = False
                for row in t.rows:
                    for cell, w in zip(row.cells, widths[0]):
                        cell.width = Cm(w)
                        for r in (r for par in cell.paragraphs for r in par.runs):
                            r.font.size = Pt(10)
                for column, w in zip(t.columns, widths[0]):
                    column.width = Cm(w)
            d.add_paragraph()
        elif kind == "pagebreak":
            d.add_page_break()
        else:
            raise ValueError(f"Khối không hỗ trợ: {kind}")
    d.save(path)
    return path
