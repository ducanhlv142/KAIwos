import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import json
from datetime import date

import openpyxl
import docx
import pytest

from kaiwos.agents.agent1 import build_tables, read_boq_rows
from kaiwos.agents.agent3 import Agent3, compute_totals
from kaiwos.agents.orchestrator import Orchestrator
from kaiwos.db import Database
from kaiwos.llm import FakeClient
from kaiwos.writers import Col, Meta, SheetSpec, first_data_row, write_xlsx
from test_agent1 import FULL, _boq

NARR = json.dumps({"options": [
    {"code": "tiet_kiem", "configuration": "Cấu hình tối thiểu", "pros": ["Giá thấp"], "cons": ["Ít dự phòng"], "evaluation_risk": ["Điểm kỹ thuật thấp"]},
    {"code": "can_bang", "configuration": "Cân bằng", "pros": ["p"], "cons": ["c"], "evaluation_risk": ["r"]},
    {"code": "ky_thuat_cao", "configuration": "Dự phòng đầy đủ", "pros": ["p"], "cons": ["Giá cao"], "evaluation_risk": ["r"]}],
    "recommendation": "Cân bằng", "open_questions": ["Giá gói thầu?"]})


def _tables(tmp_path, prices=(100e6, 140e6, 120e6)):
    boq = tmp_path / "bk.xlsx"; _boq(boq)
    db = Database(":memory:"); s = db.add_source(file_path="ref.txt")
    for p in prices:
        db.add_unit_price("TEST", s, category="cảm biến gió", item_name="Thiết bị đo gió", unit="bộ",
                          price_vnd=p, evidence="e", confidence="Cao", **FULL)
    return db, boq, build_tables(db, "TEST", read_boq_rows(boq), 3, date(2026, 12, 9))


def test_first_data_row_matches_writer(tmp_path):
    for title, note in ((None, None), ("T", None), ("T", "N")):
        sp = SheetSpec("S", [Col("A", "a")], [{"a": "marker"}], title=title, note=note)
        ws = openpyxl.load_workbook(write_xlsx(tmp_path / "x.xlsx", [sp], Meta("P", "v")))["S"]
        assert ws.cell(first_data_row(sp), 1).value == "marker"


def test_compute_totals(tmp_path):
    _, _, t = _tables(tmp_path)
    f = {"tiet_kiem": 1.0, "can_bang": 1.0, "ky_thuat_cao": 1.0}
    tot = compute_totals(t["C"], f)
    qty = 2 + 3                                          # SB1 + SB2 thiết bị đo gió
    assert tot["tiet_kiem"]["total"] == qty * 100e6 and tot["can_bang"]["total"] == qty * 120e6
    assert tot["ky_thuat_cao"]["total"] == qty * 140e6 and tot["can_bang"]["missing"] == 2   # 2 "thiết bị lạ"


def test_agent3_outputs_formulas_and_guards(tmp_path):
    db, boq, t = _tables(tmp_path)
    res = Agent3(FakeClient([NARR])).run("TEST", tables=t, budget=1_000_000_000, output_root=tmp_path / "out")
    wb = openpyxl.load_workbook(next(f for f in res.files if f.suffix == ".xlsx"))
    assert wb.sheetnames == ["So_sanh", "Chi_tiet", "Nhan_dinh", "Tham_so"]
    cmp_ = wb["So_sanh"]
    h = first_data_row(SheetSpec("S", [], [], title="x", note="y"))
    assert str(cmp_.cell(h, 2).value).startswith("=SUM(Chi_tiet!")          # công thức thật, không phải số cứng
    assert "Tham_so!$B$" in str(cmp_.cell(h, 3).value)
    assert str(cmp_.cell(h, 5).value).startswith("=COUNTIFS(")
    det = wb["Chi_tiet"]
    hdr = next(r for r in range(1, 12) if det.cell(r, 1).value == "Sân bay")
    assert any("Cần báo giá hãng" in str(det.cell(r, 12).value) for r in range(hdr + 1, det.max_row + 1))
    par = wb["Tham_so"]
    assert par.cell(first_data_row(SheetSpec("S", [], [], title="x")), 2).value == 1_000_000_000
    assert any("chưa có đơn giá" in w for w in res.warnings)
    assert not any("dưới 3 mẫu" in w for w in res.warnings)            # đủ 3 mẫu thì không cảnh báo
    d = docx.Document(next(f for f in res.files if f.suffix == ".docx"))
    cells = [c.text for tb in d.tables for r in tb.rows for c in r.cells]
    assert any("600.000.000" in c for c in cells)                          # tổng cân bằng 5 × 120 triệu


def test_agent3_no_budget_and_empty(tmp_path):
    db, boq, t = _tables(tmp_path)
    res = Agent3(FakeClient([NARR])).run("TEST", tables=t, output_root=tmp_path / "o")
    assert any("giá gói thầu" in w for w in res.warnings)
    with pytest.raises(ValueError, match="bảng kê"):
        Agent3(FakeClient([])).run("TEST", tables={"C": []}, output_root=tmp_path / "o2")


def test_agent3_no_prices_warns(tmp_path):
    db, boq, t = _tables(tmp_path, prices=())
    res = Agent3(FakeClient([NARR])).run("TEST", tables=t, output_root=tmp_path / "o")
    assert any("Bảng B trống" in w for w in res.warnings)


def test_orchestrator_run_agent3_from_db(tmp_path):
    db, boq, _ = _tables(tmp_path)
    res = Orchestrator(db, FakeClient([NARR]), {}).run_agent3("TEST", boq_path=boq, output_root=tmp_path / "o")
    assert res.files and "Phương án cân bằng" in res.summary
    with pytest.raises(ValueError):
        Orchestrator(db, FakeClient([]), {}).run_agent3("TEST")


def test_agent3_warns_few_samples(tmp_path):
    db, boq, t = _tables(tmp_path, prices=(100e6,))
    res = Agent3(FakeClient([NARR])).run("TEST", tables=t, output_root=tmp_path / "o")
    assert any("dưới 3 mẫu" in w for w in res.warnings)
