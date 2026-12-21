"""Giá theo "Bảng tính chi phí và lãi" của VTD (file GIẢ LẬP cùng bố cục, số liệu bịa cho test)."""
import math

import openpyxl
import pytest

from kaiwos.plans import data, engine, report, vtd


def _book(path):
    wb = openpyxl.Workbook()
    pl = wb.active
    pl.title = "P&L"
    for row, label, amount in ((15, "Thiết bị nhập khẩu", 25_000_000), (17, "Hàng hóa VTD mua trong nước", 5_000_000),
                               (29, "Chi phí TTHĐ", 500_000), (31, "Chi phí thuê tháo dỡ và lắp đặt mới", 7_000_000),
                               (37, "Vận chuyển hàng không", 1_250_000), (38, "Vận chuyển nội địa", 300_000),
                               (42, "Chi phí bảo lãnh dự thầu", 900_000), (47, "Chi phí lãi vay ngân hàng tạm tính", 120_000),
                               (49, "Chi phí bán hàng", 15_000_000), (52, "Thuế TNDN", 4_400_000),
                               (53, "Thưởng cho người bán hàng", 0), (54, "Thưởng cho kế toán", 0)):
        pl.cell(row, 2, label)
        pl.cell(row, 8, amount)
    pl["H49"], pl["B49"], pl["A48"] = 15_000_000, None, "Chi phí bán hàng"
    pl["C67"], pl["A67"] = 100_000_000, "Giá bản chào đầu"
    pl["H61"], pl["H53"], pl["H54"] = 20_000_000, 2_000_000, 400_000
    cal = wb.create_sheet("Cal")
    cal["P1"], cal["Q1"] = "Tỷ giá USD/VND", 25000
    head = ["TT", "Mô tả của HSMT", "Ký mã hiệu", "Nhãn hiệu", "Năm sản xuất", "Xuất xứ", "Hãng sản xuất", "Unit", "QTY",
            "exw price\n(USD)", "total exw\n(USD)", "Unit CIF price\n(USD)", "total CIF\n(USD)", "financial fee\n(USD)",
            "total financial fee\n(USD)", "Unit selling price - Markup\n(USD)"]
    cal.append([]), None
    for i, h in enumerate(head, 1):
        cal.cell(2, i, h)
    cal["N3"], cal["P3"] = 0.02, 0.5
    for r, vals in ((4, ("I", "Thiết bị")), (5, (1, "Cảm biến gió", "W-1", "Omega", 2024, "Mỹ", "Omega", "Bộ", 2, 1000)),
                    (6, (2, "Cáp tín hiệu", "", "Nội", 2024, "VN", "Nội", "Mét", 100, 2)), (7, ("II", "Dịch vụ")),
                    (8, (1, "Lắp đặt", None, None, None, None, None, "Gói", 1, 400))):
        for i, v in enumerate(vals, 1):
            cal.cell(r, i, v)
    cal["J30"], cal["K30"] = "Thiết bị nhập ngoại", "=K5"
    cal["D35"], cal["H35"], cal["D36"], cal["H36"] = "Vận chuyển QT", 0.05, "Vận chuyển nội địa", 0.015
    wb.save(path)
    return path


def test_reads_rates_items_and_imports(tmp_path):
    cfg = vtd.load(_book(tmp_path / "g.xlsx"))
    assert (cfg["rate"], cfg["fee"], cfg["markup"], cfg["intl"], cfg["dom"]) == (25000, 0.02, 0.5, 0.05, 0.015)
    by = {x["desc"]: x for x in cfg["items"]}
    assert by["Cảm biến gió"]["imported"] and not by["Cáp tín hiệu"]["imported"] and by["Lắp đặt"]["service"]
    assert vtd.load(tmp_path / "khong_co.xlsx") is None


def test_unit_price_follows_the_sheet_formula(tmp_path):
    cfg = vtd.load(_book(tmp_path / "g.xlsx"))
    k = vtd.factor(cfg, [(1000, 2, True), (2, 100, False)])
    assert k == pytest.approx((2000 * 0.05 + 2200 * 0.015) / 2000)
    want = math.ceil(1000 * (1 + k) * 1.02 / 0.5 * 25000 / 1000) * 1000
    assert vtd.unit_price(cfg, 1000, k) == want


def _snap(cfg, tmp_path):
    cand = {"id": "Omega W-1", "vendor": "Omega", "model": "W-1", "fail": 0, "unclear": 0, "passed": 1,
            "evidence": ["YC-1"], "exceed": 0, "beats": 0, "price": None, "cost": None, "price_src": "",
            "unclear_reqs": []}
    data.apply_vtd(cfg, cand, "Omega", "W-1")
    assert cand["exw"] == 1000 and cand["price_src"] == "giá vốn"
    lines = [{"key": "g", "item": "Cảm biến gió", "unit": "bộ", "qty": 2.0, "device_type": "cảm biến gió"},
             {"key": "c", "item": "Cáp tín hiệu", "unit": "mét", "qty": 100.0, "device_type": "truyền dẫn"}]
    return {"lines": lines, "reqs": {"cảm biến gió": ["YC-1"]}, "candidates": {"cảm biến gió": [cand]},
            "line_price": {"c": data.line_cost(cfg, "Cáp tín hiệu")}, "tactics": [], "mode": "BCNCKT", "banner": "x",
            "warnings": [], "margin": 0.15, "min_margin": 0.08, "evaluation": None, "weights": dict(engine.WEIGHTS),
            "vtd": cfg}


def test_plan_price_and_sales_workbook_use_the_company_method(tmp_path):
    cfg = vtd.load(_book(tmp_path / "g.xlsx"))
    snap = _snap(cfg, tmp_path)
    plans, why = engine.build_plans(snap, 10)
    res = engine.evaluate(snap, plans)
    k = vtd.factor(cfg, [(1000, 2, True), (2, 100, False)])
    total = 2 * vtd.unit_price(cfg, 1000, k) + 100 * vtd.unit_price(cfg, 2, k)
    assert res["results"][0]["total"] == total
    report.write_all(tmp_path / "out", "P", snap, plans, res, why, {})
    wb = openpyxl.load_workbook(tmp_path / "out" / "B3_gia" / "Gia_cho_Sales.xlsx")
    assert {"Cal", "P&L"} <= set(wb.sheetnames)
    formulas = [str(c.value) for ws in (wb["Cal"], wb["P&L"]) for r in ws.iter_rows() for c in r
                if str(c.value).startswith("=")]
    assert any("ROUNDUP" in f for f in formulas) and any("Cal!" in f for f in formulas)
    labels = [c.value for r in wb["P&L"].iter_rows() for c in r if isinstance(c.value, str)]
    assert any("Lãi tính toán" in x for x in labels) and any("hoà vốn" in x for x in labels)
    fixed = [r for r in wb["P&L"].iter_rows() if r[0].value and "lắp đặt" in str(r[0].value)]
    assert fixed and fixed[0][2].value in (None, 0)          # khoản riêng từng hợp đồng: để trống cho người nhập


def test_pnl_matches_the_sheet_arithmetic(tmp_path):
    cfg = vtd.load(_book(tmp_path / "g.xlsx"))
    got = vtd.pnl(cfg, price=100_000_000, imported=25_000_000, domestic=5_000_000,
                  fixed={"Chi phí thuê tháo dỡ và lắp đặt mới": 7_000_000, "Chi phí bảo lãnh dự thầu": 900_000})
    assert got["total_cost"] == pytest.approx(25e6 + 5e6 + 5e5 + 7e6 + 1.25e6 + 3e5 + 9e5 + 1.2e5 + 15e6 + 4.4e6)
    assert got["net"] == pytest.approx((100e6 - got["total_cost"]) * (1 - 0.1 - 0.02))
