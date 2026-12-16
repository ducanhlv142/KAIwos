import json
from datetime import date

import openpyxl
import pytest

from kaiwos.agents.agent1 import Agent1, match_reference, read_boq_rows
from kaiwos.agents.extract import extract_records, verify_evidence
from kaiwos.db import Database
from kaiwos.llm import FakeClient

DOC = "Quyết định phê duyệt: Gói thầu AWOS Sân bay Giả Lập, giá gói thầu 1.000.000.000 đồng, nhà thầu Công ty ABC trúng 900.000.000 đồng."
REPLY = json.dumps({"tenders": [{
    "package_name": "Gói thầu AWOS Sân bay Giả Lập", "notice_no": "IB-TEST-1", "package_price": 1e9,
    "award_price": 9e8, "winner": "Công ty ABC", "approval_date": "2026-03-01", "currency": "VND",
    "evidence": "nhà thầu Công ty ABC trúng 900.000.000 đồng", "confidence": "Cao", "confidence_reason": "QĐ phê duyệt"}],
    "unit_prices": [{"category": "cảm biến gió", "item_name": "Thiết bị đo gió", "unit": "bộ", "price_vnd": 150e6,
                     "evidence": "BỊA RA KHÔNG CÓ TRONG TÀI LIỆU", "confidence": "Cao"}]})

# đơn giá đủ lớp thông tin (thiếu thì chỉ để tham khảo, không vào phép tính)
FULL = dict(vendor="Hãng A", vat_included=0, scope_level="bo", includes={"phu_kien": False, "lap_dat": False},
            price_date="2026-03-01")


def test_verify_evidence_downgrades_fabricated():
    ok = verify_evidence({"evidence": "Công ty ABC  trúng", "confidence": "Cao"}, DOC)
    bad = verify_evidence({"evidence": "không có", "confidence": "Cao"}, DOC)
    assert ok["confidence"] == "Cao" and bad["confidence"] == "Thấp" and "không khớp" in bad["notes"]


def test_extract_records_with_fake():
    t, p = extract_records(FakeClient([REPLY]), DOC, "x.txt")
    assert t[0]["confidence"] == "Cao" and p[0]["confidence"] == "Thấp"


def _boq(path):
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    for name, q in (("SB1", 2), ("SB2", 3)):
        ws = wb.create_sheet(name)
        ws.append(["BẢNG KÊ " + name]); ws.append(["STT", "Nội dung / Phạm vi cung cấp", "Số lượng", "ĐVT", "Ghi chú"])
        ws.append(["I", "Trạm khí tượng", "", "", ""]); ws.append([1, "Thiết bị đo gió", q, "Bộ", ""])
        ws.append([2, "Thiết bị lạ chưa có giá", 1, "Bộ", ""])
    wb.save(path)


def test_read_boq_and_match(tmp_path):
    p = tmp_path / "bk.xlsx"; _boq(p)
    rows = read_boq_rows(p)
    assert {r["airport"] for r in rows} == {"SB1", "SB2"} and any(r["qty"] == 3 for r in rows)
    ref, _ = match_reference("Thiết bị đo gió", [{"item_name": "Thiết bị đo gió 10m", "category": "x"}])
    assert ref is not None
    assert match_reference("Thiết bị lạ", [{"item_name": "Máy chủ", "category": "x"}])[0] is None


def test_agent1_end_to_end(tmp_path):
    manual = tmp_path / "manual"; manual.mkdir()
    (manual / "kq.txt").write_text(DOC, encoding="utf-8")
    boq = tmp_path / "bk.xlsx"; _boq(boq)
    db = Database(":memory:")
    # đơn giá thật có bằng chứng khớp để Bảng C có tham chiếu
    s = db.add_source(file_path="ref.txt")
    db.add_unit_price("TEST", s, category="cảm biến gió", item_name="Thiết bị đo gió", unit="bộ",
                      price_vnd=100e6, evidence="e", confidence="Cao", **FULL)
    res = Agent1(db, FakeClient([REPLY]), {"search": {"lookback_years": 3}}).run(
        "TEST", boq_path=boq, manual_dir=manual, output_root=tmp_path / "out", as_of=date(2026, 12, 9))
    xlsx = next(f for f in res.files if f.suffix == ".xlsx")
    wb = openpyxl.load_workbook(xlsx)
    assert wb.sheetnames == ["Bang_A_Ket_qua_LCNT", "Bang_B_Don_gia_hang_muc", "Bang_C_Cau_truc_gia_de_xuat",
                             "Nguon_khong_truy_cap", "Nhat_ky_phien", "Don_gia_ngoai_cua_so"]
    a = wb["Bang_A_Ket_qua_LCNT"]
    hdr = next(r for r in range(1, 12) if a.cell(r, 1).value == "STT")
    assert a.cell(hdr + 1, 2).value.startswith("Gói thầu AWOS") and str(a.cell(hdr + 1, 11).value).startswith("=IF(")
    c = wb["Bang_C_Cau_truc_gia_de_xuat"]
    texts = [str(c.cell(r, 10).value) for r in range(1, 30)]
    assert any("Cần báo giá hãng" in t for t in texts) and any("Trung vị" in t for t in texts)
    assert any(f.suffix == ".docx" for f in res.files)
    assert (tmp_path / "out" / "B1_du_lieu" / "Chi_tiet_gia.xlsx") in res.files
    # chạy lại không nạp trùng
    res2 = Agent1(db, FakeClient([]), {}).run("TEST", boq_path=boq, manual_dir=manual,
                                              output_root=tmp_path / "out2", as_of=date(2026, 12, 9))
    assert "1 đã nạp trước" in res2.summary
    assert db.conn.execute("SELECT COUNT(*) FROM tenders").fetchone()[0] == 1


def test_manual_file_with_only_unit_prices_not_reingested(tmp_path):
    from kaiwos.collectors.manual import ingest_manual
    from kaiwos.db import Database
    from kaiwos.llm import FakeClient

    (tmp_path / "bg.txt").write_text("Cảm biến gió đơn giá 100 đồng", encoding="utf-8")
    reply = ('{"tenders": [], "unit_prices": [{"category": "cảm biến gió", "item_name": "Cảm biến gió", '
             '"unit": "bộ", "price_vnd": 100, "evidence": "Cảm biến gió đơn giá 100 đồng", "confidence": "Cao"}]}')
    db = Database(":memory:")
    first = ingest_manual(db, FakeClient([reply]), "T", tmp_path)
    second = ingest_manual(db, FakeClient([reply]), "T", tmp_path)
    assert first.unit_prices == 1 and second.unit_prices == 0 and second.skipped == ["bg.txt"]
