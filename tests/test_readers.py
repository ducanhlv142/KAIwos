"""Test readers bằng dữ liệu giả lập sinh tại chỗ (không dùng tài liệu nội bộ)."""
import zipfile

import docx
import openpyxl
import pymupdf
import pytest

from kaiwos.readers import read_any
from kaiwos.readers.pdf_reader import _ocr_available
from kaiwos.readers.project import check_boq, find_project_files


def test_txt_md_utf8_vietnamese(tmp_path):
    p = tmp_path / "a.md"
    p.write_text("Hệ thống quan trắc khí tượng tự động", encoding="utf-8")
    d = read_any(p)
    assert "quan trắc" in d.text and d.page_count == 1


def test_html_tables(tmp_path):
    p = tmp_path / "a.html"
    p.write_text("<html><title>T</title><body><p>Xin chào</p><table><tr><th>a</th><th>b</th></tr>"
                 "<tr><td>1</td><td>2</td></tr></table><script>x</script></body></html>", encoding="utf-8")
    d = read_any(p)
    assert d.tables[0].rows == [["a", "b"], ["1", "2"]] and "x" not in d.text.split()


def test_docx_paragraphs_and_tables(tmp_path):
    p = tmp_path / "a.docx"
    dd = docx.Document()
    dd.add_paragraph("Đoạn một")
    t = dd.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(1, 1).text = "H1", "V"
    dd.save(p)
    d = read_any(p)
    assert "Đoạn một" in d.text and d.tables[0].rows[1][1] == "V"


def _boq(path, rows_by_sheet):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in rows_by_sheet.items():
        ws = wb.create_sheet(name)
        ws.append(["STT", "Hạng mục", "Đơn vị", "Khối lượng"])
        for r in rows:
            ws.append(r)
    wb.save(path)


def test_xlsx_multisheet_merged_and_header(tmp_path):
    p = tmp_path / "b.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "SB1"
    ws["A1"] = "BẢNG KÊ"
    ws.merge_cells("A1:D1")
    ws.append(["STT", "Hạng mục", "Đơn vị", "Khối lượng"])
    ws.append([1, "Cảm biến gió", "bộ", 2])
    wb.create_sheet("SB2").append(["x", "y"])
    wb.save(p)
    d = read_any(p)
    assert d.metadata["sheets"] == ["SB1", "SB2"] and d.page_count == 2
    assert d.tables[0].rows[0][3] == "BẢNG KÊ"      # ô gộp được lan ra
    assert d.tables[0].header_row == 1


def test_csv(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text("a,b\n1,2\n", encoding="utf-8")
    assert read_any(p).tables[0].rows[1] == ["1", "2"]


def test_pdf_text_pages_and_tables(tmp_path):
    p = tmp_path / "a.pdf"
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "Trang mot noi dung du dai de vuot nguong")
    pdf.new_page().insert_text((72, 72), "Trang hai noi dung du dai de vuot nguong")
    pdf.save(p)
    d = read_any(p)
    assert d.page_count == 2 and "Trang hai" in d.pages[1].text and not d.pages[0].ocr


@pytest.mark.skipif(not _ocr_available(), reason="chưa cài Tesseract")
def test_pdf_scan_ocr(tmp_path):
    src = pymupdf.open()
    src.new_page(width=600, height=300).insert_text((40, 120), "WEATHER OBSERVATION SYSTEM", fontsize=28)
    pix = src[0].get_pixmap(dpi=200)
    p = tmp_path / "scan.pdf"
    pdf = pymupdf.open()
    pg = pdf.new_page(width=600, height=300)
    pg.insert_image(pg.rect, stream=pix.tobytes("png"))     # PDF chỉ có ảnh, không có text
    pdf.save(p)
    d = read_any(p)
    assert d.pages[0].ocr and "WEATHER" in d.pages[0].text.upper()
    assert d.pages[0].ocr_confidence is not None


def test_pdf_scan_rotated_page_is_straightened(tmp_path):
    src = pymupdf.open()
    page = src.new_page(width=600, height=400)
    for i in range(10):
        page.insert_text((30, 40 + i * 34), "Weather observation system equipment price table", fontsize=18)
    pix = page.get_pixmap(dpi=200)
    pdf = pymupdf.open()
    pg = pdf.new_page(width=400, height=600)
    pg.insert_image(pg.rect, stream=pix.tobytes("png"), rotate=90)   # trang bảng nằm ngang
    p = tmp_path / "rot.pdf"
    pdf.save(p)
    d = read_any(p)
    assert "equipment price table" in d.pages[0].text.lower()
    assert d.pages[0].ocr_confidence > 75


def test_table_lines_detected_and_removed():
    from PIL import Image, ImageDraw

    from kaiwos.readers.pdf_reader import _without_table_lines

    img = Image.new("L", (900, 900), 255)
    d = ImageDraw.Draw(img)
    for v in (100, 400, 700):
        d.line([(100, v), (700, v)], fill=0, width=3)
        d.line([(v, 100), (v, 700)], fill=0, width=3)
    d.rectangle([200, 200, 230, 230], fill=0)               # nét chữ ngắn phải được giữ lại
    out = _without_table_lines(img)
    assert out.getpixel((300, 100)) == 255 and out.getpixel((400, 300)) == 255
    assert out.getpixel((215, 215)) == 0
    assert _without_table_lines(Image.new("L", (900, 900), 255)) is None


def test_zip_reads_members_and_blocks_zip_slip(tmp_path):
    p = tmp_path / "a.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("x/n.txt", "nội dung")
        z.writestr("../evil.txt", "bad")
    d = read_any(p)
    assert any("nội dung" in c.text for c in d.children)
    assert any("không an toàn" in w for w in d.warnings)
    assert not (tmp_path.parent / "evil.txt").exists()


def test_unsupported_and_missing(tmp_path):
    (tmp_path / "a.xyz").write_text("x")
    with pytest.raises(ValueError):
        read_any(tmp_path / "a.xyz")
    with pytest.raises(FileNotFoundError):
        read_any(tmp_path / "none.pdf")


def test_project_priority(tmp_path):
    for n in ["R1_MAU.md", "Bang_ke_x.xlsx", "K1_full.txt", "BCNCKT.pdf", "K0_TOM_TAT.md", "other.txt"]:
        (tmp_path / n).write_text("x")
    names = [p.name for p in find_project_files(tmp_path)]
    assert names == ["K0_TOM_TAT.md", "K1_full.txt", "Bang_ke_x.xlsx", "BCNCKT.pdf", "R1_MAU.md", "other.txt"]


def test_boq_anomalies(tmp_path):
    p = tmp_path / "bk.xlsx"
    _boq(p, {
        "DN": [[1, "Cảm biến gió", "bộ", 2], [2, "Ceilometer", "bộ", 1], [3, "UPS", "bộ", ""]],
        "VII": [[1, "Cảm biến gió", "bộ", 10], [2, "UPS", "bộ", 1]],
    })
    msgs = "\n".join(check_boq(read_any(p)).anomalies)
    assert "thiếu khối lượng" in msgs               # UPS ở DN trống khối lượng
    assert "Ceilometer" in msgs and "VII" in msgs   # thiếu ở sheet VII
    assert "khối lượng khác nhau" in msgs           # gió 2 vs 10
