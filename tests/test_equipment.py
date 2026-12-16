from datetime import date

import pytest

from kaiwos.agents.agent1 import build_tables
from kaiwos.collectors.manual import merge_same_contract
from kaiwos.db import Database
from kaiwos.pricing.equipment import equipment_key, is_group_header


@pytest.mark.parametrize("boq, contract, key", [
    ("Thiết bị đo gió", "Cảm biến đo hướng và tốc độ gió, ký mã hiệu X", "wind"),
    ("Thiết bị đo tầm nhìn và xác định thời tiết hiện tại", "Thiết bị đo tầm nhìn và hiện tượng thời tiết", "visibility_pw"),
    ("Thiết bị đo ánh sáng nền (Background Luminance)", "Cảm biến ánh sáng nền, ký mã hiệu Y", "luminance"),
    ("Thiết bị đo áp suất khí quyển (thiết bị có nhiều cảm biến)", "Cảm biến khí áp, ký mã hiệu Z", "pressure"),
    ("Thiết bị đo lượng mưa", "Cảm biến đo lượng mưa", "rain"),
    ("Thiết bị phát hiện giông sét", "Thiết bị đo dông sét", "lightning"),
    ("Bộ thu thập xử lý dữ liệu Data logger", "Bộ thu thập số liệu (Data logger), ký mã hiệu 1", "logger"),
    ("Data logger", "Bộ thu thập dữ liệu data logger", "logger"),
    ("Hệ thống dữ liệu trung tâm gồm 02 máy chủ", "Hệ thống xử lý dữ liệu trung tâm: 02 máy chủ", "central_server"),
])
def test_same_kind_despite_different_names(boq, contract, key):
    assert equipment_key(boq) == key == equipment_key(contract)


@pytest.mark.parametrize("name", [
    "Bộ gá lắp chuyên dụng cho thiết bị đo gió trên cột khí tượng", "Tủ chứa data logger kèm bộ gá lắp",
    "Bộ kiểm tra hiệu chỉnh cảm biến đo ánh sáng nền", "Cột và phụ kiện lắp đặt hoàn chỉnh",
    "Kim thu sét, ống thủy tinh, cáp thoát sét", "Hệ thống xử lý dữ liệu trung tâm và phần mềm của hệ thống AWOS",
    "Thiết bị đo gió và phụ kiện. Bao gồm:", "Bộ thu thập mức sáng đèn đường cất hạ cánh (RLIM)",
])
def test_accessories_and_headers_are_not_equipment(name):
    assert equipment_key(name) is None


def test_header_detection_keeps_items_that_mention_bao_gom():
    assert is_group_header("Thiết bị đo gió và phụ kiện, bao gồm:")
    assert not is_group_header("Thiết bị đo mây trạm TDZ, bao gồm Accu và bộ sạc")


def test_bang_c_prices_child_only_and_counts_samples_once():
    db = Database(":memory:")
    src = db.add_source(file_path="hd.pdf", kind="manual")
    for name in ("Cảm biến đo hướng và tốc độ gió", "Cảm biến đo hướng và tốc độ gió, thiết bị dự phòng"):
        db.add_unit_price("T", src, category="cảm biến gió", item_name=name, unit="bộ", price_vnd=100,
                          evidence="x", confidence="Cao", vendor="A", vat_included=0,
                          scope_level="bo", includes={"phu_kien": False, "lap_dat": False},
                          price_date=date.today().isoformat())
    db.add_unit_price("T", src, category="hiển thị/máy tính", item_name="Hệ thống xử lý dữ liệu trung tâm: 02 máy chủ",
                      unit="HT", price_vnd=500, evidence="x", confidence="Cao",
                      vendor="A", scope_level="he_thong", includes={"phu_kien": False, "lap_dat": False},
                      price_date=date.today().isoformat())      # chưa rõ VAT
    row = lambda stt, item: {"airport": "A", "stt": stt, "item": item, "unit": "bộ", "qty": 1.0, "group": ""}
    rows = [row("1", "Thiết bị đo gió và phụ kiện. Bao gồm:"), row("1.1", "Thiết bị đo gió"),
            row("2", "Hệ thống xử lý dữ liệu trung tâm"), row("2.1", "Hệ thống dữ liệu trung tâm gồm 02 máy chủ")]
    c = build_tables(db, "T", rows, 3, date.today())["C"]
    assert [r["ref_price"] for r in c] == [None, 100, None, None]
    assert c[1]["ref_n"] == 1 and "chưa VAT" in c[1]["basis"] and "cần xác nhận" in c[1]["basis"]
    assert "chưa đủ thông tin" in c[3]["basis"] and "dòng con" in c[2]["basis"]


def test_merge_same_contract_fills_blanks():
    out = merge_same_contract([{"award_price": 5, "approval_date": None}, {"award_price": 5, "approval_date": "2024-05-27"},
                               {"award_price": 7}])
    assert len(out) == 2 and out[0]["approval_date"] == "2024-05-27"
