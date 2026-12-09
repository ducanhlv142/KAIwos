import docx
import openpyxl

from kaiwos.readers import read_any
from kaiwos.writers import DISCLAIMER, Col, Meta, SheetSpec, write_docx, write_markdown, write_xlsx

META = Meta(project="AWOS-TEST (giả lập)", prompt_version="v0.0")


def _sheet():
    return SheetSpec(
        name="Bang_C", title="Bảng giá thử",
        columns=[Col("Hạng mục", "item", width=30), Col("Khối lượng", "qty", "int"),
                 Col("Đơn giá", "price", "vnd"), Col("Thành tiền", "amt", "vnd", formula="={qty}*{price}", total=True)],
        rows=[{"item": "Cảm biến gió", "qty": 2, "price": 1500000},
              {"item": "=HYPERLINK(\"x\")", "qty": 1, "price": 500000}],
    )


def test_xlsx_formulas_format_freeze_filter_banner(tmp_path):
    p = write_xlsx(tmp_path / "a.xlsx", [_sheet()], META)
    ws = openpyxl.load_workbook(p)["Bang_C"]
    assert ws["A4"].value == DISCLAIMER and "AWOS-TEST" in ws["A1"].value
    # dòng tiêu đề = 7 (4 banner + title + dòng trống -> header ở dòng 7)
    hdr = next(r for r in range(1, 12) if ws.cell(r, 1).value == "Hạng mục")
    assert ws.cell(hdr + 1, 4).value == f"=B{hdr+1}*C{hdr+1}"          # công thức thật
    assert ws.cell(hdr + 3, 4).value == f"=SUM(D{hdr+1}:D{hdr+2})"      # dòng tổng
    assert "₫" in ws.cell(hdr + 1, 3).number_format and "#,##0" in ws.cell(hdr + 1, 3).number_format
    assert ws.freeze_panes == f"A{hdr+1}"
    assert ws.auto_filter.ref.startswith(f"A{hdr}:D")
    assert ws.cell(hdr + 2, 1).value.startswith("'=")                   # không để công thức lọt từ dữ liệu ngoài


def test_xlsx_roundtrip_with_reader(tmp_path):
    p = write_xlsx(tmp_path / "a.xlsx", [_sheet()], META)
    d = read_any(p)
    assert d.metadata["sheets"] == ["Bang_C"] and "Cảm biến gió" in d.text


def test_docx_toc_tables_banner(tmp_path):
    p = write_docx(tmp_path / "a.docx", "Báo cáo thử", META, [
        ("h", 1, "Phần 1"), ("p", "Nội dung"), ("ul", ["a", "b"]),
        ("table", ["Cột 1", "Cột 2"], [["x", 1], ["y", None]]), ("pagebreak",), ("h", 2, "Mục 1.1")])
    d = docx.Document(p)
    texts = [x.text for x in d.paragraphs]
    assert DISCLAIMER in texts and "Mục lục" in texts and "Phần 1" in texts
    assert 'TOC \\o "1-3"' in d.element.xml                              # trường mục lục
    assert d.tables[0].rows[1].cells[0].text == "x"
    assert read_any(p).tables[0].rows[0] == ["Cột 1", "Cột 2"]


def test_markdown(tmp_path):
    p = write_markdown(tmp_path / "a.md", "T", META, "nội dung")
    s = p.read_text(encoding="utf-8")
    assert DISCLAIMER in s and "nội dung" in s
