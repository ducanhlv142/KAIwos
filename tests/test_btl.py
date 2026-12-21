"""Bảng tính lãi trên web và xuất theo mẫu (mẫu GIẢ LẬP cùng bố cục file BTL, số bịa cho test)."""
import io

import openpyxl
import pytest

from kaiwos.plans import btl


def _template(path):
    wb = openpyxl.Workbook()
    pl = wb.active
    pl.title = "P&L"
    cells = {"B4": "XYZ", "H4": "DỰ ÁN CŨ", "H5": "KHÁCH CŨ", "B6": "Người Cũ",
             "A29": 0.005, "B29": "Chi phí TTHĐ", "A30": 0.005, "E31": "=7000000", "A32": 0.005, "A33": 0.005,
             "A34": 0.01, "A37": 0.05, "D38": "=(C15+E17)*1%", "A39": 0.005,
             "B42": "Chi phí bảo lãnh dự thầu", "D42": "=90000000*1%", "D43": "=C67*1.1*1%*3%",
             "D44": "=C67*1.1*1%*15%", "D45": "=C67*1.1*5%*1%", "D47": "=(SUM(H15:H18))*8%*3/12/5",
             "A48": "Chi phí bán hàng", "J49": 0.15, "B52": "Thuế TNDN", "H52": "=(H49+H31)*0.2",
             "H53": "=H61*10%", "H54": "=H53/5", "F72": 123000000, "F76": "=Cal!S30"}
    for k, v in cells.items():
        pl[k] = v
    cal = wb.create_sheet("Cal")
    cal["Q1"], cal["J2"], cal["N3"], cal["P3"] = "=25000", "exw price\n(USD)", 0.02, 0.5
    cal["A4"], cal["B4"] = "I", "Thiết bị"
    for c, v in enumerate([1, "Cảm biến cũ", "OLD-1", "Hãng", 2024, "Mỹ", "Hãng", "Bộ", 2, 1000], 1):
        cal.cell(5, c, v)
    cal["A26"], cal["B26"] = "II", "Dịch vụ"
    for c, v in enumerate([1, "Lắp đặt cũ", None, None, None, None, None, "Gói", 1, "=5000000/Q1"], 1):
        cal.cell(27, c, v)
    cal["J30"], cal["K30"] = "Thiết bị nhập ngoại", "=K5"
    cal["D35"], cal["H35"], cal["D36"], cal["H36"] = "Vận chuyển QT", 0.05, "Vận chuyển nội địa", 0.015
    wb.save(path)
    return path


def _item(n, **kw):
    return {"desc": f"Hàng {n}", "model": f"M{n}", "brand": "Omega", "unit": "Bộ", "qty": 1, "usd": 100.0,
            "vnd": None, "imported": True, "service": False, **kw}


def test_rates_come_from_template_but_not_the_old_contract(tmp_path):
    t = _template(tmp_path / "m.xlsx")
    st = btl.load(t)
    assert (st["rate"], st["markup"], st["sales"], st["advance"], st["loan_div"]) == (25000, 0.5, 0.15, 0.15, 5)
    assert st["items"] == [] and st["install"] == 0 and st["bid"] == 0 and st["customer"] == ""
    full = btl.load(t, with_contract=True)
    assert [x["desc"] for x in full["items"]] == ["Cảm biến cũ", "Lắp đặt cũ"]
    assert full["items"][1] == {**full["items"][1], "service": True, "vnd": 5000000, "usd": None}
    assert full["items"][0]["imported"] and full["install"] == 7000000 and full["bid"] == 90000000


def test_wrong_file_is_refused(tmp_path):
    wb = openpyxl.Workbook()
    wb.save(tmp_path / "khac.xlsx")
    with pytest.raises(ValueError):
        btl.load(tmp_path / "khac.xlsx")


def test_calc_reacts_to_inputs_and_breakeven_is_zero_profit(tmp_path):
    st = btl.load(_template(tmp_path / "m.xlsx"))
    st["items"] = [_item(1, qty=10), _item(2, service=True, imported=False, usd=None, vnd=2_000_000)]
    base = btl.calc(st)
    assert base["rows"][0]["unit_price"] == 5_432_000        # 100*(1+0.065)*1.02/0.5*25000, làm tròn lên nghìn
    assert base["rows"][1]["unit_price"] == 2_000_000
    assert base["price"] == 56_320_000 and base["net"] < base["gross"] < base["price"]
    assert btl.calc({**st, "markup": 0.6})["net"] > base["net"]
    assert btl.calc({**st, "install": 1_000_000})["net"] < base["net"]
    other = sum(v for name, v in base["cost"] if name not in (
        "Chi phí TTHĐ", "Khảo sát vị trí lắp đặt", "Giám sát lắp đặt", "Nghiệm thu hoàn thành", "Thanh quyết toán",
        "Bảo lãnh thực hiện HĐ", "Bảo lãnh tạm ứng", "Bảo lãnh bảo hành", "Chi phí bán hàng", "Thuế TNDN"))
    share = 0.03 + 1.1 * 0.01 * 0.23 + 0.15 * 1.2
    assert base["breakeven"] == pytest.approx(other / (1 - share))


def test_export_fills_template_and_drops_old_project_text(tmp_path):
    t = _template(tmp_path / "m.xlsx")
    st = {**btl.load(t), "customer": "Khách mới", "items": [_item(1), _item(2, imported=False)]}
    wb = openpyxl.load_workbook(io.BytesIO(btl.export(t, st)))
    pl, cal = wb["P&L"], wb["Cal"]
    assert pl["H5"].value == "Khách mới" and pl["H4"].value is None and pl["B6"].value is None
    assert cal["B5"].value == "Hàng 1" and cal["R5"].value == "=ROUNDUP(P5*$Q$1,-3)" and cal["K30"].value == "=K5"
    assert not any("cũ" in str(c.value) for ws in wb.worksheets for r in ws.iter_rows() for c in r)


def test_export_more_items_than_the_template_pushes_totals_down(tmp_path):
    t = _template(tmp_path / "m.xlsx")
    st = {**btl.load(t), "items": [_item(n) for n in range(30)] + [_item(99, service=True, imported=False)]}
    wb = openpyxl.load_workbook(io.BytesIO(btl.export(t, st)))
    cal, pl = wb["Cal"], wb["P&L"]
    s = 30 + (2 + 31) - 25
    assert cal[f"J{s}"].value == "Thiết bị nhập ngoại" and cal[f"S{s}"].value == f"=SUM(S5:S{s - 1})"
    assert cal["L5"].value == f"=J5*(1+$K${s + 6})"
    assert pl["F76"].value == f"=Cal!S{s}" and pl["C15"].value == f"=Cal!K{s}"
    assert cal["B35"].value == "Dịch vụ" and cal["B36"].value == "Hàng 99"


def test_tab_renders_and_recalculates(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    t = _template(tmp_path / "m.xlsx")

    def app(template, root):
        from pathlib import Path

        from kaiwos.plans import btl_ui

        class Paths:
            def project(self, name):
                return Path(root) / name

        btl_ui.TEMPLATE, btl_ui.ROOT = Path(template), Path(root)
        btl_ui.render(Paths(), "P")

    at = AppTest.from_function(app, args=(str(t), str(tmp_path))).run()
    assert not at.exception and [m.label for m in at.metric][0].startswith("Giá chào")
    at.button(key="btl_sample").click().run()
    before = next(m.value for m in at.metric if m.label.startswith("Lãi tính toán"))
    at.number_input(key=f"btl_markup_{at.session_state['btl']['version']}").set_value(60.0).run()
    assert not at.exception and next(m.value for m in at.metric if m.label.startswith("Lãi tính toán")) != before
    at.button(key="btl_save").click().run()
    assert not at.exception and list((tmp_path / "P" / "B3_gia").glob("BTL_P_*.xlsx"))
