"""Giai đoạn 6: Tuyên bố đáp ứng từ mẫu của dự án cũ (HSMT, datasheet và mẫu đều GIẢ LẬP)."""
import base64
import json
from io import BytesIO

import docx
import openpyxl
import pytest
from docx.shared import Cm, Inches

from kaiwos.db import Database
from kaiwos.llm import FakeClient
from kaiwos.match import requirements as rq
from kaiwos.statement import build

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def _req(text, item, device, param, value, unit):
    return {"item": item, "device_type": device, "requirement": text, "quote": text, "logic": "VÀ",
            "conditions": [{"param": param, "op": "<=", "value": value, "value_max": None, "unit": unit,
                            "condition": None}]}


REQS = [_req("Sai số gió không quá 0,5 m/s", "Cảm biến gió", "cảm biến gió", "accuracy", "0,5", "m/s"),
        _req("Ngưỡng khởi động không quá 0,1 m/s", "Cảm biến gió", "cảm biến gió", "start_threshold", "0,1", "m/s"),
        _req("Sai số mưa không quá 0,1 mm", "Đo mưa", "lượng mưa", "accuracy", "0,1", "mm"),
        _req("Nhiệt độ làm việc không quá 60 độ", "Cảm biến gió", "cảm biến gió", "operating_temperature", "60", "°C"),
        _req("Nhiệt độ làm việc không quá 60 độ", "Đo mưa", "lượng mưa", "operating_temperature", "60", "°C")]


@pytest.fixture
def db(tmp_path):
    with Database(":memory:") as database:
        hsmt = tmp_path / "hsmt.txt"
        hsmt.write_text("\n".join(f"{i}. {r['quote']} ({r['item']})" for i, r in enumerate(REQS, 1)), encoding="utf-8")
        rq.read(database, FakeClient([json.dumps({"requirements": REQS})]), "P", hsmt, role="HSMT")
        yield database


def _kho(database):
    sid = database.add_source(file_path="d.pdf", kind="manual", sha256="x")
    database.conn.execute("INSERT INTO documents(id,kind,sha256,source_id,title,file_path,pages,added_at) "
                          "VALUES (1,'equipment','x',?,'ds_moi.pdf','ds_moi.pdf',3,'2026-01-01')", (sid,))
    for device, name, value, unit in (("cảm biến gió", "accuracy", "0.3", "m/s"),
                                      ("lượng mưa", "accuracy", "0.5", "mm")):
        model = "NEW-W1" if device == "cảm biến gió" else "NEW-R1"
        database.conn.execute(
            "INSERT INTO equipment_params(document_id,vendor,model,device_type,name,value,unit,page,quote,created_at) "
            "VALUES (1,'Omega',?,?,?,?,?,2,'q','2026-01-01')", (model, device, name, value, unit))


def _approve(database, mode="HSMT"):
    snap = {"mode": mode, "lines": [{"key": "g", "device_type": "cảm biến gió"}, {"key": "m", "device_type": "lượng mưa"}],
            "candidates": {"cảm biến gió": [{"id": "Omega NEW-W1", "vendor": "Omega", "model": "NEW-W1"}],
                           "lượng mưa": [{"id": "Omega NEW-R1", "vendor": "Omega", "model": "NEW-R1"}]}}
    plans = [{"code": "PA01", "name": "x", "config": {"g": "Omega NEW-W1", "m": "Omega NEW-R1"}}]
    database.conn.execute("INSERT INTO plan_runs(project,snapshot,plans,narrative,done,created_at) VALUES "
                          "('P',?,?,'{}',1,'2026-01-01')", (json.dumps(snap), json.dumps(plans)))
    build.approve(database, "P", "PA01")


def _template(folder):
    d = docx.Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height, sec.left_margin = Cm(21), Cm(29.7), Cm(3)
    sec.header.paragraphs[0].text = "Dự án Sân bay Cũ – Hợp đồng 12/2020/HĐ-ABC"
    sec.footer.paragraphs[0].text = "Nhà thầu VTD"
    d.core_properties.author, d.core_properties.title = "Người cũ", "Dự án Sân bay Cũ"
    d.add_heading("TUYÊN BỐ ĐÁP ỨNG", 1)
    p = d.add_paragraph()
    p.add_run("Gói thầu: ")
    p.add_run("Lắp đặt AWOS Sân bay ").bold = True
    p.add_run("Cũ")
    t = d.add_table(rows=4, cols=5)
    t.style = "Table Grid"
    for i, w in enumerate((1.0, 5.0, 4.0, 3.0, 2.5)):
        for row in t.rows:
            row.cells[i].width = Cm(w)
    head = [["STT", "Yêu cầu của HSMT", "Đề xuất của nhà thầu", "Đề xuất của nhà thầu", "Mức độ đáp ứng"],
            ["STT", "Yêu cầu của HSMT", "Thông số chào", "Model", "Mức độ đáp ứng"]]
    for r, texts in enumerate(head):
        for c, text in enumerate(texts):
            t.rows[r].cells[c].text = text
    for r in range(2):
        pass
    t.cell(0, 2).merge(t.cell(0, 3)).text = "Đề xuất của nhà thầu"
    for c, text in ((0, "STT"), (1, "Yêu cầu của HSMT"), (4, "Mức độ đáp ứng")):
        t.cell(0, c).merge(t.cell(1, c)).text = text
    t.cell(2, 0).merge(t.cell(2, 4)).text = "Thiết bị cũ OLD-900"
    for c, text in enumerate(("1", "Yêu cầu cũ", "Thông số cũ", "OLD-900", "Đáp ứng")):
        t.cell(3, c).text = text
    d.add_paragraph("Đại diện nhà thầu")
    d.add_picture(BytesIO(PNG), width=Inches(1))
    folder.mkdir(parents=True, exist_ok=True)
    d.save(folder / "mau.docx")
    return folder / "mau.docx"


def _all_text(path):
    return build.package_text(docx.Document(str(path)))


def test_same_threshold_on_two_devices_keeps_both_rows(db):
    assert len(rq.active(db, "P")[1]) == 0                  # HSMT chưa xác nhận thì chưa dùng
    rq.confirm(db, "P", "hsmt.txt")
    assert len(rq.active(db, "P")[1]) == 5


def test_missing_conditions_are_named(db, tmp_path):
    missing = build.missing(db, "P", tmp_path / "templates")
    assert len(missing) == 3 and "HSMT" in missing[0] and "phương án" in missing[1] and "mẫu" in missing[2]
    rq.confirm(db, "P", "hsmt.txt")
    _approve(db, mode="BCNCKT")
    _template(tmp_path / "templates")
    assert "BCNCKT" in build.missing(db, "P", tmp_path / "templates")[0]


def test_statement_keeps_layout_every_row_and_no_old_data(db, tmp_path):
    rq.confirm(db, "P", "hsmt.txt")
    _kho(db)
    _approve(db)
    tpl = _template(tmp_path / "templates")
    out = build.make(db, "P", tpl.parent, tmp_path / "out", project_name="Gói AWOS mới")
    f = out["docx"]
    assert f.name == "Tuyen_bo_dap_ung_P_v01_NHAP.docx" and out["xlsx"].exists()
    d, old = docx.Document(str(f)), docx.Document(str(tpl))
    s, o = d.sections[0], old.sections[0]
    assert (s.page_width, s.page_height, s.left_margin) == (o.page_width, o.page_height, o.left_margin)
    t, ot = d.tables[0], old.tables[0]
    grid = lambda x: [g.get(docx.oxml.ns.qn("w:w")) for g in x._tbl.tblGrid]
    assert grid(t) == grid(ot) and t.cell(0, 0)._tc is t.cell(1, 0)._tc and t.cell(0, 2)._tc is t.cell(0, 3)._tc
    body = [r for r in t.rows[2:] if len({id(c._tc) for c in r.cells}) == 5]
    assert [r.cells[0].text for r in body] == ["1", "2", "3", "4", "5"]
    assert [r.cells[1].text for r in body] == [r["quote"] for r in REQS]
    verdicts = [r.cells[4].text for r in body]
    assert verdicts[0] == "Đáp ứng" and verdicts[2] == "Không đáp ứng"
    assert all("CẦN BỔ SUNG" in v for i, v in enumerate(verdicts) if i in (1, 3, 4))
    assert body[0].cells[3].text == "Omega NEW-W1" and "ds_moi.pdf, trang 2" in body[0].cells[2].text
    assert body[1].cells[4].paragraphs[0].runs[0].font.highlight_color is not None
    text = _all_text(f)
    for code in ("accuracy", "start_threshold", "operating_temperature"):     # không để mã nội bộ trong file gửi đi
        assert code not in text
    assert "Độ chính xác 0.3 m/s" in body[0].cells[2].text
    for stale in ("Sân bay Cũ", "OLD-900", "12/2020/HĐ-ABC", "Người cũ", "Thông số cũ"):
        assert stale not in text
    assert "Gói AWOS mới" in text and "Nhà thầu VTD" in text and not d.inline_shapes
    wb = openpyxl.load_workbook(out["xlsx"])
    assert wb["Truy_vet"].max_row >= 7 and out["failed"] == 1
    assert build.make(db, "P", tpl.parent, tmp_path / "out")["docx"].name.startswith("Tuyen_bo_dap_ung_P_v02")


def test_unsure_columns_ask_the_user(db, tmp_path):
    rq.confirm(db, "P", "hsmt.txt")
    _approve(db)
    tpl = _template(tmp_path / "templates")
    d = docx.Document(str(tpl))
    d.tables[0].cell(0, 1).text = "Nội dung"
    d.save(tpl)
    with pytest.raises(build.Unsure, match="--cot"):
        build.make(db, "P", tpl.parent, tmp_path / "out")
    assert build.make(db, "P", tpl.parent, tmp_path / "out",
                      columns="1=stt,2=yeu_cau,3=chao,4=model,5=ket_qua")["docx"].exists()


def test_statement_covers_every_hsmt_file(db, tmp_path):
    rq.confirm(db, "P", "hsmt.txt")
    extra = tmp_path / "chuong3.txt"
    extra.write_text("1. Thời gian bảo hành không quá 12 tháng", encoding="utf-8")
    reply = {"requirements": [_req("Thời gian bảo hành không quá 12 tháng", "Bảo hành", "bảo hành", "warranty", "12", "tháng")]}
    rq.read(db, FakeClient([json.dumps(reply)]), "P", extra, role="HSMT")
    rq.confirm(db, "P", "chuong3.txt")
    _kho(db)
    _approve(db)
    tpl = _template(tmp_path / "templates")
    out = build.make(db, "P", tpl.parent, tmp_path / "out")
    assert out["rows"] == len(REQS) + 1
    assert "Thời gian bảo hành không quá 12 tháng" in _all_text(out["docx"])
