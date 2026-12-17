"""Giai đoạn 5: phương án hồ sơ, cách chọn baseline, điểm và file xuất (dữ liệu GIẢ LẬP)."""
import docx
import openpyxl
import pytest

from kaiwos.db import Database
from kaiwos.llm import FakeClient, LLMError
from kaiwos.plans import data, engine, report, run


def test_baseline_sequence_from_the_spec():
    scores = [72, 85, 78, 81, 83, 91, 87, 94, 92, 97]
    entries = [(f"PA{i:02d}", 2, s) for i, s in enumerate(scores, 1)]
    best, log = engine.select(entries, k=4)
    assert best == "PA10" and len(log) == 6
    assert [log[0]["before"]] + [x["new"] for x in log if x["replaced"]] == ["PA02", "PA06", "PA08", "PA10"]


def test_ties_all_invalid_small_n_and_provisional_never_beats_valid():
    best, log = engine.select([("A", 2, 80), ("B", 2, 80), ("C", 2, 80)], k=1)
    assert best == "A" and not any(x["replaced"] for x in log)
    assert engine.select([("A", 0, None), ("B", 0, 99)], k=1)[0] is None
    assert engine.select([("A", 2, 10), ("B", 1, 99)], k=1)[0] == "A"
    assert engine.survey_size(10) == 4 and engine.survey_size(2) == 1 and engine.survey_size(1) == 1


def test_device_type_of_boq_lines():
    want = {"Thiết bị đo gió": "cảm biến gió", "Cột an toàn lắp kim thu sét cao 3m": "cột",
            "Thiết bị đo ánh sáng nền (Background Luminance)": "ánh sáng nền",
            "Thiết bị đo tầm nhìn (để tính RVR)": "tầm nhìn/RVR", "Thiết bị đo mây trạm TDZ": "ceilometer",
            "Bộ gá lắp chuyên dụng cho thiết bị đo gió": "phụ kiện", "Switch 24 cổng": "truyền dẫn"}
    assert {k: data.device_type(k) for k in want} == want


def _snap(**kw):
    lines = [{"key": "gio", "item": "Thiết bị đo gió", "unit": "bộ", "qty": 2.0, "device_type": "cảm biến gió"},
             {"key": "cot", "item": "Cột gió", "unit": "cái", "qty": 1.0, "device_type": "cột"}]
    cand = lambda cid, vendor, price, cost, fail=0, unclear=0, exceed=0: {
        "id": cid, "vendor": vendor, "model": cid, "fail": fail, "unclear": unclear, "passed": 2 - fail - unclear,
        "evidence": ["YC-1"] if unclear else ["YC-1", "YC-2"], "exceed": exceed, "beats": 0, "price": price,
        "cost": cost, "price_src": "giá vốn" if cost else "giá tham khảo thị trường"}
    snap = {"lines": lines, "reqs": {"cảm biến gió": ["YC-1", "YC-2"]},
            "candidates": {"cảm biến gió": [cand("ZM1", "Zeta", 100.0, 80.0), cand("OM1", "Omega", 150.0, 120.0, exceed=2),
                                            cand("TRUOT", "Truot", 50.0, 40.0, fail=1)]},
            "line_price": {"cot": {"price": 30.0, "cost": 24.0, "src": "giá vốn"}}, "tactics": [], "mode": "BCNCKT",
            "banner": "Phân tích sơ bộ theo BCNCKT, chưa phải HSMT chính thức", "warnings": [], "margin": 0.2,
            "min_margin": 0.1, "evaluation": None, "weights": dict(engine.WEIGHTS)}
    snap.update(kw)
    return snap


def test_plans_are_really_different_and_failing_model_is_never_cheapest_choice():
    plans, why = engine.build_plans(_snap(), 10)
    assert 1 < len(plans) < 10 and why
    assert len({engine.signature(p) for p in plans}) == len(plans)
    assert all("TRUOT" not in p["config"].values() for p in plans)
    res = engine.evaluate(_snap(), plans)
    assert all(r["tier"] == 2 for r in res["results"]) and res["best"]
    top = next(r for r in res["results"] if r["code"] == res["best"])
    assert top["scores"]["total"] is not None and res["sensitivity"] and res["price_rank"][0]["total"] == 230.0


def test_missing_price_makes_provisional_and_basket_is_fixed_once():
    snap = _snap()
    snap["line_price"] = {}
    res = engine.evaluate(snap, engine.build_plans(snap, 10)[0])
    assert all(r["tier"] == 1 for r in res["results"]) and res["best"] and res["basket"] == ["gio"]
    assert "cot" in res["quotes_needed"]


def test_hsmt_without_declared_method_does_not_use_default_scale():
    res = engine.evaluate(_snap(mode="HSMT"), engine.build_plans(_snap(), 10)[0])
    assert all(r["scores"]["total"] is None and r["tier"] == 1 for r in res["results"])


def test_files_and_manufacturer_request_leaks_nothing_internal(tmp_path):
    snap = _snap()
    plans, why = engine.build_plans(snap, 10)
    res = engine.evaluate(snap, plans)
    files = report.write_all(tmp_path, "Du an mat", snap, plans, res, why, {})
    names = [f.relative_to(tmp_path).as_posix() for f in files]
    assert "Phuong_an_ho_so/So_sanh_10_phuong_an.xlsx" in names and "Phuong_an_ho_so/Ho_so_10_phuong_an.docx" in names
    assert "B3_gia/Gia_cho_Sales.xlsx" in names and "B3_gia/Bao_cao_phuong_an_gia.docx" in names
    wb = openpyxl.load_workbook(tmp_path / "B3_gia" / "Gia_cho_Sales.xlsx")
    assert any(str(c.value).startswith("=") for r in wb["Gia_ban"].iter_rows() for c in r)
    rfq = [f for f in files if f.name.startswith("Yeu_cau_bao_gia_NSX")]
    assert rfq and all("NHAP" in f.name for f in rfq)
    best = next(p for p in plans if p["code"] == res["best"])
    chosen = best["config"]["gio"]
    other = {"ZM1": "Omega", "OM1": "Zeta"}[chosen]
    text = "\n".join(p.text for p in docx.Document(str(rfq[0])).paragraphs)
    text += " ".join(c.text for t in docx.Document(str(rfq[0])).tables for row in t.rows for c in row.cells)
    assert chosen in text
    for secret in ("Du an mat", "80", "120", "150", "giá vốn", "lợi nhuận", other):
        assert secret not in text


def test_run_resumes_after_interruption(tmp_path):
    class Breaks(FakeClient):
        def complete(self, prompt, system="", max_tokens=8000):
            self.calls.append(prompt)
            if len(self.calls) > 1:
                raise LLMError("ngắt")
            return '{"focus": "trọng tâm do AI", "outline": "bố cục", "pros": "ưu", "cons": "nhược"}'

    ok = '{"focus": "trọng tâm do AI", "outline": "bố cục", "pros": "ưu", "cons": "nhược"}'
    with Database(":memory:") as db:
        first = Breaks([])
        out = run.run(db, first, "P", _snap(), tmp_path, n=10)
        assert out["pending"] and not out["files"]
        second = FakeClient([ok] * 20)
        out = run.run(db, second, "P", _snap(margin=0.5), tmp_path, n=10)
        assert out["files"] and not out["pending"] and out["plans"] > 1 and len(second.calls) == out["plans"] - 1
        assert out["snapshot"]["margin"] == 0.2            # dữ liệu đã khoá cho cả lượt so sánh


def test_station_and_parent_rows_are_not_priced_twice():
    row = lambda stt, item, unit="Bộ": {"airport": "A", "stt": stt, "item": item, "unit": unit, "qty": 2.0}
    rows = [row("I", "Trạm khí tượng đầu TDZ", "Trạm"), row("1", "Thiết bị đo gió và phụ kiện. Bao gồm:"),
            row("1.1", "Thiết bị đo gió"), row("1.2", "Bộ gá lắp cho thiết bị đo gió")]
    assert [x["item"] for x in data.lines(rows)] == ["Thiết bị đo gió", "Bộ gá lắp cho thiết bị đo gió"]


def test_snapshot_without_boq_uses_device_types_and_warns(tmp_path):
    import json as _json

    from kaiwos.match import requirements as rq

    with Database(":memory:") as db:
        f = tmp_path / "hsmt.txt"
        f.write_text("1. Sai số gió không quá 0,5 m/s", encoding="utf-8")
        reply = {"requirements": [{"item": "Gió", "device_type": "cảm biến gió", "requirement": "Sai số gió",
                                   "quote": "Sai số gió không quá 0,5 m/s", "logic": "VÀ",
                                   "conditions": [{"param": "accuracy", "op": "<=", "value": "0,5", "unit": "m/s"}]}]}
        rq.read(db, FakeClient([_json.dumps(reply)]), "P", f, role="BCNCKT")
        snap = data.snapshot(db, "P", None, tmp_path / "khong_co.xlsx", {})
        assert [(x["device_type"], x["qty"]) for x in snap["lines"]] == [("cảm biến gió", 1.0)]
        assert any("bảng kê" in w.lower() for w in snap["warnings"])
        plans, _ = engine.build_plans(snap, 10)
        assert engine.evaluate(snap, plans)["results"]
