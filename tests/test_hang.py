"""Tên hãng, dòng trống hãng, so kỹ thuật với hãng đối thủ (dữ liệu GIẢ LẬP)."""
import json

import pytest

from kaiwos.db import Database
from kaiwos.kho import equipment, vendors


def _doc(db, title, url=None):
    src = db.add_source(url=url or f"https://example.com/{title}", kind="thiet_bi", sha256=title)
    return db.conn.execute("INSERT INTO documents(kind,sha256,source_id,title,file_path,url,pages,warnings,added_at,done) "
                           "VALUES ('thiet_bi',?,?,?,?,?,9,'','2026-01-01',1)", (title, src, title, title, url)).lastrowid


def _param(db, doc, vendor, model, name, value, unit=None, cond=None, page=1, device="cảm biến gió"):
    db.conn.execute(
        "INSERT INTO equipment_params(document_id,created_at,vendor,model,device_type,name,value,unit,condition,page,quote)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)", (doc, "2026-01-01", vendor, model, device, name, value, unit, cond, page, "trích"))


@pytest.mark.parametrize("raw", ["All Weather Inc.", "allweatherinc", "All Weather, Inc (AWI)", "All Weather, Inc.",
                                 "AWI (All Weather, Inc.)", "All Weather Inc", "AWI"])
def test_every_spelling_of_one_vendor_is_one_name(raw):
    assert vendors.name(raw) == "All Weather Inc. (AWI)"


def test_vendor_names_are_not_merged_by_accident():
    assert vendors.name("SATEL Oy") == vendors.name("SATELLINE") == "SATEL"
    assert vendors.name("SGS Frangible Tower Pvt. Ltd.") == vendors.name("SGS Frangible Towers")
    assert vendors.name("Vaisala Oyj") == "Vaisala" and vendors.name("Hãng Lạ Ltd.") == "Hãng Lạ"
    assert len({vendors.name(x) for x in ("Vaisala", "Atop", "HP", "AWI", "SATEL")}) == 5
    assert vendors.name(None) is None and vendors.name("  ") is None


def test_rival_list_follows_the_device_and_skips_the_same_company():
    wind = vendors.rivals("AWI", "cảm biến gió")
    assert wind[0] == "Vaisala" and {"Campbell Scientific", "Gill Instruments", "Thies Clima"} <= set(wind)
    assert "ADB SAFEGATE" not in wind and "All Weather Inc. (AWI)" not in wind and "Biral" not in wind      # cùng công ty mẹ
    assert "Setra Systems" in vendors.rivals("AWI", "khí áp") and "Boschung" not in vendors.rivals("AWI", "khí áp")
    assert "Leosphere" not in vendors.rivals("Vaisala") and vendors.company("Leosphere") == "Vaisala"
    assert "CL31" in vendors.with_products("Vaisala") and vendors.with_products("Hãng Lạ") == "Hãng Lạ"


def test_blank_vendor_is_filled_from_the_same_document():
    """Tài liệu dài đọc theo khúc: khúc sau không nhắc tên hãng nên dòng bị trống hãng."""
    with Database(":memory:") as db:
        d = _doc(db, "manual.pdf")
        _param(db, d, "AWI", "2040", "accuracy", "2", "°")
        _param(db, d, None, "Model 2040", "power_supply", "9-30", "V DC", page=20)
        _param(db, d, None, "Hộp nguồn", "power_supply", "115", "V AC", page=21, device="phụ kiện")
        _param(db, d, None, None, "weight", "2", "kg", page=22)
        by = {r["page"]: r for r in equipment.find(db)}
        assert {r["vendor"] for r in by.values()} == {"All Weather Inc. (AWI)"}
        assert by[20]["model"] == "2040" and by[20]["status"] == "DUNG_DUOC" and not by[20]["vendor_by_doc"]
        # chỉ suy theo hãng của tài liệu: ghi rõ và không đưa vào phép so
        assert by[21]["vendor_by_doc"] and by[21]["status"] == "THAM_KHAO"
        assert by[22]["vendor_by_doc"] and by[22]["status"] == "THAM_KHAO" and by[22]["model"] is None


def test_blank_vendor_stays_blank_when_the_document_names_several():
    with Database(":memory:") as db:
        d = _doc(db, "catalog.pdf")
        _param(db, d, "Vaisala", "A1", "accuracy", "2")
        _param(db, d, "Biral", "B1", "accuracy", "3")
        _param(db, d, None, "C1", "accuracy", "4", page=5)
        rows = equipment.find(db)
        assert next(r for r in rows if r["page"] == 5)["vendor"] is None
        assert rows[-1]["vendor"] is None                       # dòng thiếu hãng xếp cuối, không che dữ liệu tốt


def test_vendor_from_maker_website_and_search_by_any_spelling():
    with Database(":memory:") as db:
        d = _doc(db, "ds.pdf", url="https://docs.vaisala.com/ds.pdf")
        _param(db, d, None, None, "accuracy", "2")
        assert equipment.find(db)[0]["vendor"] == "Vaisala"
        e = _doc(db, "awi.pdf")
        _param(db, e, "allweatherinc", "8339", "accuracy", "2")
        assert [r["model"] for r in equipment.find(db, vendor="awi")] == ["8339"]
        assert [r["model"] for r in equipment.find(db, vendor="All Weather, Inc.")] == ["8339"]


# ---------- so hãng mình với hãng đối thủ ----------
from kaiwos.compete import hang  # noqa: E402

AWI, VAI = "All Weather Inc. (AWI)", "Vaisala"


def _kho(db):
    a, v = _doc(db, "awi.pdf"), _doc(db, "vaisala.pdf")
    _param(db, a, "AWI", "2040", "measurement_range", "0 – 65 m/s (0–145 mph)", "m/s", "wind speed", page=45)
    _param(db, a, "AWI", "2040", "accuracy", "± 2", "°", "wind direction", page=45)
    _param(db, a, "AWI", "2040", "accuracy", "±2%", "%", "wind speed @ 12 m/s", page=45)
    _param(db, a, "AWI", "2040", "protection_rating", "IP66 (NEMA 4X)", page=46)
    _param(db, a, "AWI", "2041C", "measurement_range", "to 75", "m/s", "wind speed", page=1)
    _param(db, v, "Vaisala Oyj", "WMT700", "measurement_range", "0 ... 75", "m/s", "wind speed", page=3)
    _param(db, v, "Vaisala", "WMT700", "accuracy", "±3", "°", "wind direction", page=3)
    _param(db, v, "Vaisala", "WMT700", "accuracy", "±1%", "%", "wind speed", page=3)
    _param(db, v, "Vaisala", "WMT700", "protection_rating", "IP66 and IP67", page=4)


def _row(res, title, source="So thẳng thông số"):
    return next(r for r in res["rows"] if r["title"] == title and r["source"] == source)


def test_direct_comparison_of_two_makers_cites_both_datasheets():
    with Database(":memory:") as db:
        _kho(db)
        assert hang.mine_of(db, "P") is None                  # chưa chọn thì không đoán, dù kho toàn tài liệu một hãng
        hang.save_mine(db, "P", AWI)
        assert hang.mine_of(db, "P") == AWI
        res = hang.compare_type(db, "P", AWI, "cảm biến gió")
        assert res["model"] == "2040" and res["rivals"] == [VAI]
        rng = _row(res, "Dải đo – tốc độ gió")
        assert rng["verdicts"][VAI] == -1 and "trang 45" in rng["mine"]["where"] and "trang 3" in rng["rivals"][VAI]["where"]
        assert _row(res, "Độ chính xác – hướng gió")["verdicts"][VAI] == 1
        # hai hãng công bố ở điều kiện khác nhau: không tự kết luận
        speed = _row(res, "Độ chính xác – tốc độ gió")
        assert speed["verdicts"][VAI] is None and "điều kiện đo khác nhau" in speed["reasons"][VAI]
        assert [x["vendor"] for x in res["strengths"]] == [VAI] and "hướng gió" in res["strengths"][0]["text"]
        weak = res["weaknesses"][0]
        assert "Dải đo" in weak["text"] and "2041C" in weak["action"]           # gợi ý model khác của hãng mình
        # đổi sang model 75 m/s thì hết điểm yếu này
        other = hang.compare_type(db, "P", AWI, "cảm biến gió", model="2041C")
        assert _row(other, "Dải đo – tốc độ gió")["verdicts"][VAI] == 0


def test_unknown_is_never_a_win():
    with Database(":memory:") as db:
        _kho(db)
        res = hang.compare_type(db, "P", AWI, "cảm biến gió", rivals=[VAI, "Biral"])
        assert res["no_data"] == ["Biral"]
        assert all(r["verdicts"]["Biral"] is None and "đối thủ" in r["reasons"]["Biral"] for r in res["rows"])
        d = _doc(db, "biral.pdf")
        _param(db, d, "Biral", "X", "accuracy", "±5", "°", "wind direction")
        _param(db, d, "Biral", "X", "accuracy", "±5 or ±1 (option)", "°", "wind direction")
        got = _row(hang.compare_type(db, "P", AWI, "cảm biến gió", rivals=["Biral"]), "Độ chính xác – hướng gió")
        assert got["verdicts"]["Biral"] is None                   # đối thủ có mức chưa đọc được: không nói mình hơn


def _clause(db, req, value, unit, quote, page=5):
    row = db.conn.execute("SELECT id FROM documents WHERE kind='tieu_chuan'").fetchone()
    if not row:
        src = db.add_source(url="https://example.com/wmo", sha256="wmo")
        doc = db.conn.execute("INSERT INTO documents(kind,sha256,source_id,title,file_path,pages,added_at,done,meta) VALUES "
                              "('tieu_chuan','wmo',?,'wmo.pdf','wmo.pdf',9,'x',1,'{\"number\": \"WMO-No. 8\"}')", (src,)).lastrowid
    else:
        doc = row[0]
    return db.conn.execute("INSERT INTO standard_clauses(document_id,clause,device_type,requirement,value,unit,page,quote,"
                           "created_at) VALUES (?,'1.B','cảm biến gió',?,?,?,?,?,'x')",
                           (doc, req, value, unit, page, quote)).lastrowid


def test_standard_limits_are_read_once_and_numbers_must_exist():
    import json

    from kaiwos.kho import standards
    from kaiwos.llm import FakeClient

    with Database(":memory:") as db:
        _kho(db)
        a = _clause(db, "Dải đo tốc độ gió", "0–70", "m/s", "range 0–70 m/s")
        b = _clause(db, "Độ chính xác hướng gió", "±5", "°", "5 degrees")
        c = _clause(db, "Cảm biến cơ khí: dải đo", "≥ 80", "m/s", "80 m/s")
        cond = lambda param, op, value, unit, what, top=None: {"param": param, "op": op, "value": value, "value_max": top,
                                                               "unit": unit, "condition": what}
        reply = {"clauses": [
            {"id": a, "scope": None, "conditions": [cond("measurement_range", "range", "0", "m/s", "tốc độ gió", "70")]},
            {"id": b, "scope": None, "conditions": [cond("accuracy", "<=", "5", "°", "hướng gió"),
                                                    cond("accuracy", "<=", "0.5", "°", "hướng gió")]},     # số bịa
            {"id": c, "scope": "cảm biến cơ khí", "conditions": [cond("measurement_range", "range", "0", "m/s", "tốc độ gió", "80")]},
            {"id": 999, "conditions": []}]}
        assert standards.read_limits(db, FakeClient([json.dumps(reply)]), "cảm biến gió") == 3
        assert standards.read_limits(db, FakeClient([]), "cảm biến gió") == 0          # lần sau không tốn token
        res = hang.compare_type(db, "P", AWI, "cảm biến gió")
        std = [r for r in res["rows"] if r["source"] == "Tiêu chuẩn"]
        assert len(std) == 3 and all("WMO-No. 8" in r["where"] and "trang 5" in r["where"] for r in std)
        rng, acc, mech = std
        assert rng["mine"]["result"] == "KHONG_DAT" and rng["rivals"][VAI]["result"] == "DAT" and rng["verdicts"][VAI] == -1
        assert acc["mine"]["result"] == acc["rivals"][VAI]["result"] == "DAT" and acc["verdicts"][VAI] == 0
        assert mech["mine"]["result"] == "CHUA_RO" and "cơ khí" in mech["mine"]["reason"]


def test_price_is_filled_only_when_known_and_never_mixed_between_projects():
    with Database(":memory:") as db:
        _kho(db)
        src = db.add_source(url="https://example.com/hd", sha256="hd")
        db.add_unit_price("P", src, category="cảm biến gió", item_name="Cảm biến gió", unit="bộ", price_vnd=144e6,
                          vendor="AWI", model="2041C", evidence="trích", confidence="Cao",
                          year=2024)
        res = hang.compare_type(db, "P", AWI, "cảm biến gió")
        assert res["prices"][VAI] == [] and res["prices"][AWI][0]["model"] == "2041C"
        assert res["prices"][AWI][0]["price"] == "144,000,000 VND" and res["prices"][AWI][0]["date"] == 2024
        assert hang.compare_type(db, "Khác", AWI, "cảm biến gió")["prices"][AWI] == []


def test_maker_site_with_model_is_certain_enough_to_compare():
    with Database(":memory:") as db:
        d = _doc(db, "wmt.pdf", url="https://www.vaisala.com/wmt.pdf")
        _param(db, d, None, "WMT700", "accuracy", "2", "°")
        assert equipment.find(db)[0]["status"] == "DUNG_DUOC"
        assert list(hang._sensors(db)["cảm biến gió"]) == [VAI]


def test_same_value_written_differently_is_not_a_conflict():
    row = lambda i, value, unit: {"id": i, "document_id": i, "vendor": "AWI", "model": "8339", "version": None, "document": f"{i}.pdf",
                                  "name": "operating_temperature", "value": value, "unit": unit, "condition": None, "page": 1,
                                  "vendor_by_doc": False}
    same = equipment.evaluate([row(1, "-40 ... +60", "°C (-40 ... +140 °F)"), row(2, "-40 to +60", "ºC")])
    assert {r["status"] for r in same} == {"DUNG_DUOC"}
    assert {r["status"] for r in equipment.evaluate([row(1, "-40 to +60", "°C"), row(2, "-20 to +60", "°C")])} == {"MAU_THUAN"}


def test_other_model_of_the_same_maker_is_suggested_when_the_chosen_one_fails():
    """Như AWI: 2040 đo tới 65 m/s, 2041C tới 75 m/s."""
    import json

    with Database(":memory:") as db:
        d = _doc(db, "awi.pdf")
        for name, value, unit in (("measurement_range", "0 – 65", "m/s"), ("accuracy", "2", "%"), ("resolution", "0.01", "m/s")):
            _param(db, d, "AWI", "2040", name, value, unit, "wind speed")
        _param(db, d, "AWI", "2041C", "measurement_range", "to 75", "m/s", "wind speed")
        doc = db.conn.execute("INSERT INTO requirement_docs(project,role,title,sha256,file_path,added_at,done) "
                              "VALUES ('P','BCNCKT','bc.pdf','x','bc.pdf','2026-01-01',1)").lastrowid
        need = [{"param": "measurement_range", "op": "range", "value": "0", "value_max": "75", "unit": "m/s", "condition": None}]
        db.conn.execute("INSERT INTO requirements(doc_id,code,item,device_type,requirement,quote,page,logic,conditions) VALUES "
                        "(?,?,?,?,?,?,?,?,?)", (doc, "YC-1", "Tốc độ gió", "cảm biến gió", "0-75 m/s", "0-75 m/s", 3, "VÀ", json.dumps(need)))
        res = hang.compare_type(db, "P", AWI, "cảm biến gió")
        assert res["model"] == "2040" and len(res["weaknesses"]) == 1
        assert "2041C" in res["weaknesses"][0]["action"] and "0 đến 75 m/s" in res["weaknesses"][0]["text"]
        hang.save_model(db, "P", AWI, "cảm biến gió", "2041C")                  # người dùng chọn model khác: màn hình và file cùng đổi
        res = hang.compare_type(db, "P", AWI, "cảm biến gió")
        assert res["model"] == "2041C" and not res["weaknesses"]
        assert hang.compare_type(db, "Khác", AWI, "cảm biến gió")["model"] == "2040"


def test_datasheet_and_price_search_send_only_maker_names(tmp_path):
    from types import SimpleNamespace

    from kaiwos.compete import cli
    from kaiwos.llm import FakeClient

    class Web(FakeClient):
        def complete_json_research(self, prompt, system=""):
            self.calls.append(prompt)
            return {"urls": []}

    paths = SimpleNamespace(kho_thiet_bi=tmp_path / "tb", raw=tmp_path / "raw")
    with Database(":memory:") as db:
        llm = Web([])
        notes, n = cli.find_datasheets(db, llm, paths, ["Vaisala"], "cảm biến gió")
        assert n == 0 and "Vaisala (AviMet" in llm.calls[0] and "Tìm cả hãng khác" not in llm.calls[0]
        notes, n = cli.find_prices(db, llm, paths, "AWOS-04", ["Vaisala WMT700"])
        assert n == 0 and "để trống" in notes[0] and "Vaisala WMT700" in llm.calls[1]
        assert not any("AWOS-04" in c for c in llm.calls)                  # không lộ tên dự án ra ngoài


def test_series_specs_count_for_every_model_listed_in_the_same_datasheet(tmp_path):
    """Datasheet hãng hay ghi thông số chung cho cả dòng (WMT700), chỉ dải đo ghi riêng từng model."""
    import json

    from kaiwos.llm import FakeClient

    f = tmp_path / "wmt.txt"
    f.write_text("Vaisala WMT700 Series\nWMT701: 0 ... 40 m/s\nWMT703: 0 ... 75 m/s\nAccuracy +-2 deg\nWeight 1.8 kg\n", encoding="utf-8")
    p = lambda name, value, quote, model=None, series=None, unit=None, cond=None: {
        "vendor": "Vaisala", "model": model, "series": series, "device_type": "cảm biến gió", "name": name, "value": value, "unit": unit,
        "condition": cond, "quote": quote}
    reply = {"params": [p("measurement_range", "0 ... 40", "WMT701: 0 ... 40 m/s", "WMT701", None, "m/s", "wind speed"),
                        p("measurement_range", "0 ... 75", "WMT703: 0 ... 75 m/s", "WMT703", None, "m/s", "wind speed"),
                        p("accuracy", "±2", "Accuracy +-2 deg", None, "WMT700", "°", "wind direction"),
                        p("weight", "1.8", "Weight 1.8 kg", None, "Dòng bịa", "kg")]}
    with Database(":memory:") as db:
        equipment.ingest(db, FakeClient([json.dumps(reply)]), [tmp_path], tmp_path / "kho")
        rows = {r["name"] + (r["model"] or ""): r for r in equipment.find(db)}
        assert rows["accuracy"]["model"] is None and rows["accuracy"]["series"] == "WMT700" and rows["accuracy"]["status"] == "DUNG_DUOC"
        assert rows["weight"]["series"] is None and rows["weight"]["status"] == "THAM_KHAO"        # tên dòng không có trong tài liệu
        got = hang._sensors(db)["cảm biến gió"][VAI]
        assert set(got) == {"WMT701", "WMT703"} and all({"accuracy", "measurement_range"} == {x["name"] for x in ps} for ps in got.values())


def test_weak_point_names_a_model_that_really_is_as_good():
    with Database(":memory:") as db:
        _kho(db)
        res = hang.compare_type(db, "P", AWI, "cảm biến gió", model="2040")
        weak = next(x for x in res["weaknesses"] if "Dải đo" in x["text"])
        assert "2041C" in weak["action"] and "ngang hoặc hơn" in weak["action"]


def test_short_column_header_and_full_model_name_are_one_model():
    """Bảng trong datasheet ghi đầu cột "703", chỗ khác ghi "WMT703"."""
    with Database(":memory:") as db:
        d, other = _doc(db, "wmt.pdf"), _doc(db, "awi.pdf")
        _param(db, d, "Vaisala", "WMT703", "weight", "1.8", "kg")
        _param(db, _doc(db, "wmt2.pdf"), "Vaisala", "703", "measurement_range", "0 ... 75", "m/s", "wind speed")
        _param(db, d, "Vaisala", "99", "measurement_range", "0 ... 75", "m/s", "wind speed")
        _param(db, other, "AWI", "703", "weight", "2", "kg")
        assert sorted((r["vendor"], r["model"]) for r in equipment.find(db)) == [
            (AWI, "703"), (VAI, "99"), (VAI, "WMT703"), (VAI, "WMT703")]


def test_reseller_price_belongs_to_the_maker_named_in_the_item():
    with Database(":memory:") as db:
        _kho(db)
        src = db.add_source(url="https://example.com/shop", sha256="shop")
        base = dict(category="cảm biến gió", unit="Each", price_orig=2007.05, currency="USD", evidence="trích", confidence="Thấp",
                    price_kind="niem_yet")
        db.add_price("P", src, item_name="Vaisala WMT700 Ultrasonic Wind Sensor", vendor="Selectum", model="WMT700", **base)
        db.add_price("P", src, item_name="Giá đỡ cho cảm biến Vaisala, dùng với AWI", vendor="Selectum", **base)     # hai hãng: không đoán
        res = hang.compare_type(db, "P", AWI, "cảm biến gió")
        got = res["prices"][VAI]
        assert [p["price"] for p in got] == ["2,007.05 USD"] and got[0]["seller"] == "Selectum" and res["prices"][AWI] == []


def test_same_weak_point_from_project_and_standard_is_listed_once():
    with Database(":memory:") as db:
        _kho(db)
        import json
        c = _clause(db, "Dải đo tốc độ gió", "0–75", "m/s", "range 0–75 m/s")
        d = _clause(db, "Dải đo tốc độ gió (bảng khác)", "0–75", "m/s", "range 0–75 m/s")
        for i in (c, d):
            db.conn.execute("UPDATE standard_clauses SET conditions=? WHERE id=?", (json.dumps({"scope": None, "conditions": [
                {"param": "measurement_range", "op": "range", "value": "0", "value_max": "75", "unit": "m/s", "condition": "tốc độ gió"}]}), i))
        res = hang.compare_type(db, "P", AWI, "cảm biến gió", model="2040")
        assert len([w for w in res["weaknesses"] if "Dải đo" in w["text"]]) == 1


def test_source_from_the_web_is_shown_by_site_and_file_name():
    p = {"document": "www_vaisala_com_sites_x_1a2b.pdf", "page": 2, "url": "https://www.vaisala.com/sites/default/WMT700-Datasheet.pdf"}
    assert hang._where(p) == "vaisala.com: WMT700-Datasheet.pdf, trang 2"
    assert hang._where({**p, "url": None}) == "www_vaisala_com_sites_x_1a2b.pdf, trang 2"


def test_any_maker_can_be_ours_or_the_rival_in_another_tender():
    """Không hãng nào mặc định là của mình: gói này chào AWI, gói khác AWI là đối thủ."""
    assert AWI in vendors.rivals(VAI, "cảm biến gió") and VAI not in vendors.rivals(VAI, "cảm biến gió")
    with Database(":memory:") as db:
        a, v = _doc(db, "awi.pdf"), _doc(db, "wmt.pdf")
        _param(db, a, "AWI", "2040", "measurement_range", "0 – 65", "m/s", "wind speed")
        _param(db, v, "Vaisala", "WMT703", "measurement_range", "0 – 75", "m/s", "wind speed")
        hang.save_mine(db, "Gói 1", AWI)
        hang.save_mine(db, "Gói 2", VAI)
        one, two = (hang.overview(db, p)[0] for p in ("Gói 1", "Gói 2"))
        assert (one["mine"], one["rivals"], two["mine"], two["rivals"]) == (AWI, [VAI], VAI, [AWI])
        assert (len(one["weaknesses"]), len(one["strengths"])) == (1, 0) == (len(two["strengths"]), len(two["weaknesses"]))
        assert hang.overview(db, "Gói 3") == []
        hang.save_mine(db, "Gói 1", None)
        assert hang.mine_of(db, "Gói 1") is None and hang.mine_of(db, "Gói 2") == VAI


def test_model_choice_is_kept_per_maker():
    with Database(":memory:") as db:
        a, v = _doc(db, "awi.pdf"), _doc(db, "wmt.pdf")
        for doc, maker, models in ((a, "AWI", ("100", "200")), (v, "Vaisala", ("100", "300"))):
            for m in models:
                _param(db, doc, maker, m, "measurement_range", "0 – 65", "m/s", "wind speed")
        hang.save_model(db, "P", AWI, "cảm biến gió", "200")
        hang.save_model(db, "P", VAI, "cảm biến gió", "300")
        assert [hang.compare_type(db, "P", x, "cảm biến gió")["model"] for x in (AWI, VAI)] == ["200", "300"]


def test_analysis_made_for_one_maker_is_not_reused_for_another(tmp_path):
    from kaiwos.compete import analysis, cli, report
    from kaiwos.llm import FakeClient

    plan = {"tactics": [{"group": "Làm nổi điểm mạnh", "competitor": VAI, "title": "Nêu dải đo (F1, F2)", "basis": ["F1"],
                         "benefit": "Rõ theo F1", "risk": "", "evidence_needed": "", "actions": ""}],
            "groups": [{"device_type": "cảm biến gió", "stronger": "Hơn ở dải đo [F1]", "weaker": "", "competitor_gap": "", "basis": ["F1"]}]}
    with Database(":memory:") as db:
        _kho(db)
        llm = FakeClient([])
        with pytest.raises(ValueError, match="Chưa chọn hãng mình chào"):       # chưa chọn: dừng trước khi tốn token
            cli.analyse(db, llm, None, "P")
        with pytest.raises(ValueError, match="Chưa chọn hãng mình chào"):
            report.write_compare(tmp_path, db, "P")
        hang.save_mine(db, "P", AWI)
        analysis.run(db, FakeClient([json.dumps(plan)]), "P", company="", system="")
        used = [t for t in analysis.tactics(db, "P") if t["usable"]]
        assert [t["title"] for t in used] == ["Nêu dải đo"] and used[0]["benefit"] == "Rõ theo"      # mã chỉ nằm ở cột căn cứ
        assert analysis.notes(db, "P")["groups"][0]["stronger"] == "Hơn ở dải đo" and analysis.outdated(db, "P") is None
        hang.save_mine(db, "P", VAI)
        assert analysis.tactics(db, "P") == [] and analysis.notes(db, "P")["groups"] == [] and analysis.outdated(db, "P") == AWI
        db.conn.execute("DELETE FROM project_settings WHERE key<>'hang_minh'")      # bản cũ, hồi còn coi nhà thầu là đối thủ
        assert analysis.tactics(db, "P") == [] and analysis.outdated(db, "P")
        hang.save_mine(db, "P", None)
        assert analysis.tactics(db, "P") == []
        assert db.conn.execute("SELECT count(*) FROM tactics").fetchone()[0]         # không xoá, chỉ không dùng
        hang.save_setting(db, "P", "hang_phan_tich", AWI)
        hang.save_mine(db, "P", AWI)                                            # đổi lại thì dùng lại được, không tốn token
        assert analysis.tactics(db, "P") and analysis.outdated(db, "P") is None


def test_plans_do_not_pick_the_rivals_device_once_our_maker_is_chosen(tmp_path):
    from kaiwos.plans import data

    with Database(":memory:") as db:
        a, v = _doc(db, "awi.pdf"), _doc(db, "wmt.pdf")
        _param(db, a, "AWI", "2040", "measurement_range", "0 – 65", "m/s", "wind speed")
        _param(db, v, "Vaisala", "WMT703", "measurement_range", "0 – 75", "m/s", "wind speed")
        _param(db, v, "Vaisala", "CL31", "measurement_range", "0 – 7600", "m", device="ceilometer")
        doc = db.conn.execute("INSERT INTO requirement_docs(project,role,title,sha256,file_path,added_at,done) "
                              "VALUES ('P','BCNCKT','bc.pdf','x','bc.pdf','2026-01-01',1)").lastrowid
        for code, device in (("YC-1", "cảm biến gió"), ("YC-2", "ceilometer")):
            db.conn.execute("INSERT INTO requirements(doc_id,code,item,device_type,requirement,quote,page,logic,conditions) VALUES "
                            "(?,?,?,?,?,?,?,?,?)", (doc, code, device, device, "x", "x", 3, "VÀ", "[]"))
        snap = lambda: data.snapshot(db, "P", tmp_path / "khong_co.xlsx", tmp_path / "khong_co.xlsx", {})
        makers = lambda s, t: {c["vendor"] for c in s["candidates"][t]}
        assert makers(snap(), "cảm biến gió") == {AWI, VAI}                      # chưa chọn: xét mọi hãng như nhau
        hang.save_mine(db, "P", AWI)
        got = snap()
        assert makers(got, "cảm biến gió") == {AWI} and makers(got, "ceilometer") == {VAI}
        assert any("ceilometer" in w and "hãng khác" in w for w in got["warnings"])
        hang.save_mine(db, "P", VAI)
        assert makers(snap(), "cảm biến gió") == {VAI}
