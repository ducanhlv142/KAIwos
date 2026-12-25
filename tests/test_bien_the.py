"""Biến thể ("Option 1", "có bộ sưởi") của một model mang theo số của model gốc (dữ liệu GIẢ LẬP)."""
import json

import pytest

from kaiwos.compete import analysis, hang
from kaiwos.db import Database
from kaiwos.kho import equipment
from kaiwos.llm import FakeClient
from kaiwos.match import compare
from kaiwos.match import report as match_report
from kaiwos.match import requirements as rq
from kaiwos.plans import data, engine

from test_hang import _doc, _param

ACME = "Acme"


def _variant(db, doc, model, version, name, value, unit=None, cond=None, page=11):
    _param(db, doc, ACME, model, name, value, unit, cond, page)
    db.conn.execute("UPDATE equipment_params SET version=? WHERE id=(SELECT MAX(id) FROM equipment_params)", (version,))


@pytest.fixture
def db(tmp_path):
    """Như hãng thật: model gốc G40 chỉ đo tới 65 m/s, G41 tới 75 m/s; G40C chưa có số liệu dải đo."""
    with Database(":memory:") as base:
        d = _doc(base, "acme.pdf")
        _param(base, d, ACME, "G40", "measurement_range", "0 – 65", "m/s", "wind speed", page=45)
        _param(base, d, ACME, "G40", "resolution", "0.01", "m/s", "wind speed", page=45)
        _variant(base, d, "G40", "Option 1", "communication_interface", "RS-422")
        _variant(base, d, "G40", "bản dải rộng", "measurement_range", "0 – 80", "m/s", "wind speed")
        _param(base, d, ACME, "G40C", "dimensions", "446 x 213", "mm")
        _param(base, d, ACME, "G41", "measurement_range", "to 75", "m/s", "wind speed", page=1)
        f = tmp_path / "bcnckt.txt"
        f.write_text("Dải đo tốc độ gió 0 đến 75 m/s, chu kỳ lấy mẫu 1 giây", encoding="utf-8")
        reply = {"requirements": [{"item": "Thiết bị đo gió - tốc độ gió", "device_type": "cảm biến gió",
                                   "requirement": "Dải đo tốc độ gió", "quote": "Dải đo tốc độ gió 0 đến 75 m/s", "logic": "VÀ",
                                   "conditions": [{"param": "measurement_range", "op": "range", "value": "0", "value_max": "75",
                                                   "unit": "m/s", "condition": "tốc độ gió"},
                                                  {"param": "sampling_rate", "op": "=", "value": "1", "unit": "giây"}]}]}
        rq.read(base, FakeClient([json.dumps(reply)]), "P", f, role="BCNCKT")
        yield base


def _plans(db, tmp_path):
    snap = data.snapshot(db, "P", None, tmp_path / "khong_co.xlsx", {})
    return snap, engine.build_plans(snap, 10)[0]


def test_variant_of_a_failing_model_fails_too_in_the_matrix(db):
    _, _, rows = match_report.matrix(db, "P")
    by = {r["model"]: r for r in rows}
    assert by["Acme G40"]["result"] == "KHONG_DAT"
    got = by["Acme G40 Option 1"]
    assert got["result"] == "KHONG_DAT" and got["page"] == 45 and "model gốc" in got["reason"]
    assert by["Acme G40C"]["result"] == "CHUA_RO"             # tên gần giống không phải bằng chứng


def test_variant_keeps_its_own_figure_over_the_base_model(db):
    rows = equipment.by_version(equipment.per_model(equipment.find(db)))
    wide = rows[("cảm biến gió", ACME, "G40", "bản dải rộng")]
    assert [p["value"] for p in wide if p["name"] == "measurement_range"] == ["0 – 80"]
    assert [p["value"] for p in wide if p["name"] == "resolution"] == ["0.01"]
    _, _, matrix = match_report.matrix(db, "P")
    assert next(r for r in matrix if r["model"].endswith("dải rộng"))["result"] == "CHUA_RO"      # chỉ còn thiếu chu kỳ


def test_no_plan_offers_a_variant_of_a_failing_model(db, tmp_path):
    snap, plans = _plans(db, tmp_path)
    fail = {c["id"]: c["fail"] for c in snap["candidates"]["cảm biến gió"]}
    assert fail["Acme G40"] == fail["Acme G40 Option 1"] == 1 and not fail["Acme G41"]
    assert plans and all(p["config"]["cảm biến gió"] not in ("Acme G40", "Acme G40 Option 1") for p in plans)


def test_equal_models_prefer_the_one_whose_datasheet_meets_more(db, tmp_path):
    """Cùng "chưa rõ" thì chọn máy đã có số liệu đạt, không chọn theo thứ tự chữ cái."""
    db.conn.execute("DELETE FROM equipment_params WHERE version='bản dải rộng'")
    _, plans = _plans(db, tmp_path)
    assert {p["config"]["cảm biến gió"] for p in plans} == {"Acme G41"}


def test_meeting_figure_taken_from_the_base_model_still_needs_confirmation(db):
    """Số đạt mượn của model gốc: chưa khẳng định đạt cho biến thể, phải hỏi hãng."""
    rows = equipment.by_version(equipment.per_model(equipment.find(db)))
    cond = {"param": "resolution", "op": "<=", "value": "0,1", "unit": "m/s", "condition": "tốc độ gió"}
    assert compare.check(cond, rows[("cảm biến gió", ACME, "G40", "")])["result"] == "DAT"
    got = compare.check(cond, rows[("cảm biến gió", ACME, "G40", "Option 1")])
    assert got["result"] == "CO_DIEU_KIEN" and "model gốc" in got["reason"]


def test_analysis_prompt_does_not_repeat_the_base_model_for_every_variant(db):
    hang.save_mine(db, "P", ACME)
    text = analysis._context(db, "P", "")[0]
    assert "Acme G40 – Không đạt" in text and "Option 1 – Không đạt" not in text
    _variant(db, 1, "G41", "bản rút gọn", "measurement_range", "0 – 50", "m/s", "wind speed")      # khác model gốc: phải nêu
    assert "Acme G41 bản rút gọn – Không đạt" in analysis._context(db, "P", "")[0]
