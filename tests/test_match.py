"""Giai đoạn 3: trích yêu cầu, so ngưỡng bằng code, khác biệt BCNCKT – HSMT (tài liệu GIẢ LẬP)."""
import json

import docx
import openpyxl
import pytest

from kaiwos.agents.agent2 import extract_requirements
from kaiwos.db import Database
from kaiwos.kho.documents import page_texts
from kaiwos.llm import FakeClient
from kaiwos.match import compare, report, requirements as rq
from kaiwos.readers import read_any


def _cond(param, op, value, unit=None, condition=None, value_max=None):
    return {"param": param, "op": op, "value": value, "value_max": value_max, "unit": unit, "condition": condition}


def _req(text, quote, *conds, logic="VÀ", device="cảm biến gió"):
    return {"item": "Cảm biến gió", "device_type": device, "requirement": text, "quote": quote, "logic": logic,
            "conditions": list(conds)}


def _reply(*reqs):
    return json.dumps({"requirements": list(reqs)})


def _param(name, value, unit, condition=None, page=1, status="DUNG_DUOC", model="WS100"):
    return {"vendor": "Acme", "model": model, "version": None, "device_type": "cảm biến gió", "name": name,
            "value": value, "unit": unit, "condition": condition, "page": page, "status": status,
            "document": "d.pdf", "file_path": "d.pdf", "url": None}


@pytest.mark.parametrize("cond, param, want", [
    (_cond("measurement_range", "range", "0", "m/s", value_max="75"), _param("measurement_range", "0 to 90", "m/s"), "DAT"),
    (_cond("measurement_range", "range", "0", "kt", value_max="150"), _param("measurement_range", "0…75", "m/s"), "KHONG_DAT"),
    (_cond("measurement_range", "range", "0", "kt", value_max="150"), _param("measurement_range", "0-90", "m/s"), "DAT"),
    (_cond("measurement_range", "range", "4", "cd/m2", value_max="30,000"),
     _param("measurement_range", "4 - 40 000", "cd/m²"), "DAT"),
    (_cond("accuracy", "<=", "±0,5", "m/s"), _param("accuracy", "±0.3", "m/s"), "DAT"),
    (_cond("accuracy", "<=", "0.5", "m/s"), _param("accuracy", "1.0", "m/s"), "KHONG_DAT"),
    (_cond("accuracy", "<=", "0.5", "m/s"), _param("accuracy", "±0.3 m/s or 3%", "m/s"), "CHUA_RO"),
    (_cond("accuracy", "<=", "0.5", "m/s"), _param("accuracy", "0.3", "m/s", condition="at 0-35 m/s"), "CO_DIEU_KIEN"),
    (_cond("accuracy", "<=", "0.5", "m/s"), _param("accuracy", "1.0", "m/s", condition="at 0-35 m/s"), "CHUA_RO"),
    (_cond("accuracy", "<=", "15", "%", "toàn dải đo"), _param("accuracy", "10", "%"), "CHUA_RO"),
    (_cond("output", "contains", "RS-485"), _param("output", "RS-485, SDI-12", None), "DAT"),
    (_cond("output", "contains", "Ethernet"), _param("output", "RS-485", None), "CHUA_RO"),
    (_cond("accuracy", "<=", "0.5", "m/s"), _param("accuracy", "0.3", "m/s", page=None, status="THAM_KHAO"), "CHUA_RO"),
    # khác giá trị "bằng": có thể tốt hơn yêu cầu, code không tự kết luận trượt
    (_cond("start_threshold", "=", "0,1", "m/s"), _param("start_threshold", "0.01", "m/s"), "CHUA_RO"),
    (_cond("start_threshold", "=", "0,1", "m/s"), _param("start_threshold", "0.1", "m/s"), "DAT"),
    # cách ghi hay gặp trong datasheet thật: quy đổi trong ngoặc, đơn vị nằm trong giá trị, tên đại lượng hai thứ tiếng
    (_cond("measurement_range", "range", "0", "m/s", "tốc độ gió", value_max="60"),
     _param("measurement_range", "0 – 65 m/s (0–145 mph)", "m/s", "wind speed"), "DAT"),
    (_cond("measurement_range", "range", "0", "m/s", value_max="60"),
     _param("measurement_range", "0 – 65 m/s", "m/s", "wind speed"), "CO_DIEU_KIEN"),
    (_cond("measurement_range", "range", "0", "m", value_max="7600"),
     _param("measurement_range", "0... 7.6 km (0... 25 000 ft)", "km (ft)"), "DAT"),
    (_cond("accuracy", "<=", "3", "độ", "hướng gió"), _param("accuracy", "± 2", "degrees", "wind direction"), "DAT"),
    (_cond("accuracy", "<=", "3", "độ", "hướng gió"), _param("accuracy", "± 2", "°", "wind speed"), "CHUA_RO"),
    (_cond("accuracy", "<=", "3", "%", "tốc độ gió"), _param("accuracy", "±2%", "%", "wind speed @ 12 m/s"), "CO_DIEU_KIEN"),
    (_cond("measurement_range", "range", "0", "m/s", value_max="75"), _param("measurement_range", "to 75", "m/s"), "CO_DIEU_KIEN"),
    (_cond("measurement_range", "range", "0", "m/s", value_max="75"), _param("measurement_range", "up to 60", "m/s"), "KHONG_DAT"),
    # hai mức để chọn không phải một dải đo
    (_cond("measurement_range", "range", "0", "ft", value_max="20000"),
     _param("measurement_range", "to 25,000 ft. or to 12,500 ft (selectable)", "ft"), "CHUA_RO"),
    (_cond("power_supply", "range", "120", "V", value_max="200"), _param("power_supply", "115 / 230", "V"), "CHUA_RO"),
    # hai tài liệu gọi một thông số bằng hai tên
    (_cond("start_threshold", "<=", "0.3", "m/s"), _param("starting_threshold", "0.01", "m/s"), "DAT"),
    # độ phân giải "=": càng nhỏ càng tốt, nhỏ hơn mức yêu cầu là đạt
    (_cond("resolution", "=", "1", "độ", "hướng gió"), _param("resolution", "0.01", "°", "wind direction"), "DAT"),
    (_cond("resolution", "=", "0.1", "m/s"), _param("resolution", "0.5", "m/s"), "KHONG_DAT"),
    # gặp trên datasheet thật của AWOS-04
    (_cond("measurement_range", "range", "0", "độ", "hướng gió", value_max="360"),
     _param("measurement_range", "0 – 359", "°", "wind direction"), "DAT"),                       # đủ vòng tròn
    (_cond("measurement_range", "range", "0", "độ", "hướng gió", value_max="360"),
     _param("measurement_range", "0 – 355", "°", "wind direction"), "KHONG_DAT"),
    (_cond("measurement_range", "range", "0", "m/s", "tương đương 0 đến 150KT", value_max="75"),
     _param("measurement_range", "0 – 65", "m/s"), "KHONG_DAT"),                                   # quy đổi không phải điều kiện đo
    (_cond("resolution", "<=", "1", None, "hướng gió"), _param("resolution", "1", "°", "wind direction"), "DAT"),
    (_cond("protection_rating", "=", "IP65", None), _param("protection_rating", "IP66 (NEMA 4X)", None), "DAT"),
    (_cond("protection_rating", "=", "IP65", None), _param("protection_rating", "IP54", None), "KHONG_DAT"),
    (_cond("protection_rating", "=", "IP65", None), _param("protection_rating", "IP67", None), "CHUA_RO"),  # ngâm nước khác phun nước
    (_cond("protection_rating", "=", "IP65", None), _param("protection_rating", "NEMA 4X", None), "CHUA_RO"),
    (_cond("protection_rating", "=", "IP67", None), _param("protection_rating", "IP66 and IP67", None), "DAT"),
    (_cond("power_supply", "=", "12", "VDC"), _param("power_supply", "9 to 30 V DC", None), "DAT"),
    (_cond("power_supply", "=", "12", "VDC"), _param("power_supply", "18 to 30 V DC", None), "CHUA_RO"),
    (_cond("power_supply", "contains", "12 VDC/220VAC", None), _param("power_supply", "100/115/230 VAC ± 10 %", None), "CO_DIEU_KIEN"),
    (_cond("power_supply", "contains", "12 VDC/220VAC", None), _param("power_supply", "12 VDC or 220 VAC", None), "DAT"),
    (_cond("power_supply", "contains", "220VAC", None), _param("power_supply", "115 VAC", None), "CHUA_RO"),
    (_cond("communication_interface", "contains", "Serial/Ethernet"),
     _param("communication_interface", "RS-232, RS-485, Ethernet", None), "DAT"),
    (_cond("communication_interface", "contains", "Serial/Ethernet"),
     _param("communication_interface", "RS-422", None), "CO_DIEU_KIEN"),
])
def test_compare_is_done_by_code(cond, param, want):
    assert compare.check(cond, [param])["result"] == want


def test_item_name_tells_which_quantity_is_required():
    need = _cond("measurement_range", "range", "0", "m/s", value_max="60")
    ds = _param("measurement_range", "0 – 65 m/s", "m/s", "wind speed")
    assert compare.check(need, [ds], "Thiết bị đo gió - tốc độ gió")["result"] == "DAT"
    assert compare.check(need, [ds], "Thiết bị đo gió - hướng gió")["result"] == "CHUA_RO"


def test_and_or_and_conflicting_datasheets():
    ds = [_param("accuracy", "0.3", "m/s"), _param("measurement_range", "0-60", "m/s")]
    acc = _cond("accuracy", "<=", "0.5", "m/s")
    rng = _cond("measurement_range", "range", "0", "m/s", value_max="75")
    assert compare.combine("VÀ", [compare.check(acc, ds), compare.check(rng, ds)]) == "KHONG_DAT"
    assert compare.combine("HOẶC", [compare.check(acc, ds), compare.check(rng, ds)]) == "DAT"
    clash = ds + [{**_param("accuracy", "1.0", "m/s"), "status": "MAU_THUAN"}]
    assert compare.check(acc, clash)["result"] == "CHUA_RO"


def test_requirement_on_last_page_of_long_document_and_resume(tmp_path):
    body = "\n".join(f"đoạn mô tả chung số {i}" for i in range(3000))
    f = tmp_path / "bc.txt"
    f.write_text(body + "\nPhụ lục: độ chính xác gió không quá 0,5 m/s\n", encoding="utf-8")

    class Reader(FakeClient):
        def complete(self, prompt, system="", max_tokens=8000):
            self.calls.append(prompt)
            if "Phụ lục: độ chính xác" in prompt:
                return _reply(_req("Độ chính xác gió", "độ chính xác gió không quá 0,5 m/s",
                                   _cond("accuracy", "<=", "0,5", "m/s")))
            return _reply()

    with Database(":memory:") as db:
        rep = rq.read(db, Reader([]), "P", f, max_chunks=1, chunk_chars=9000)
        assert rep.pending and "dòng" in rep.pending and rep.added == 0
        rep = rq.read(db, Reader([]), "P", f, chunk_chars=9000)
        assert not rep.pending and rep.added == 1
        r = rq.active(db, "P")[1][0]
        assert r["line"] == 3001 and r["page"] is None and r["code"].startswith("YC-")


def test_docx_tables_are_read(tmp_path):
    d = docx.Document()
    d.add_paragraph("Phụ lục")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Độ chính xác", "0,5 m/s"
    d.save(tmp_path / "a.docx")
    assert "0,5 m/s" in "".join(text for _, text in page_texts(read_any(tmp_path / "a.docx")))


def test_agent2_reads_every_chunk():
    class Many(FakeClient):
        def complete(self, prompt, system="", max_tokens=8000):
            self.calls.append(prompt)
            return _reply()

    llm = Many([])
    extract_requirements(llm, ("x" * 1000 + "\n") * 500, "f", "")
    assert len(llm.calls) > 12


def test_bcnckt_then_hsmt_diff(tmp_path):
    def acc(v):
        return _req(f"Độ chính xác gió {v} m/s", f"chính xác {v} m/s", _cond("accuracy", "<=", v, "m/s"))

    a, a2 = acc("0.5"), acc("0.3")
    c = _req("Độ phân giải 0.1 m/s", "phân giải 0.1 m/s", _cond("resolution", "<=", "0.1", "m/s"))
    b = _req("Nguồn ra RS-485", "ngõ ra RS-485", _cond("output", "contains", "RS-485"))
    old, new = tmp_path / "bcnckt.txt", tmp_path / "hsmt.txt"
    old.write_text("chính xác 0.5 m/s\nphân giải 0.1 m/s\n", encoding="utf-8")
    new.write_text("chính xác 0.3 m/s\nngõ ra RS-485\n", encoding="utf-8")
    with Database(":memory:") as db:
        rq.read(db, FakeClient([_reply(a, c)]), "P", old)
        rq.read(db, FakeClient([_reply(a2, b)]), "P", new, role="HSMT")
        assert rq.active(db, "P")[0]["role"] == "BCNCKT"          # chưa xác nhận thì chưa chuyển chế độ
        files = report.write_all(tmp_path / "out", db, "P")
        assert [f.name for f in files] == ["Ma_tran_dap_ung_ky_thuat.xlsx"]
        text = " ".join(str(x.value) for ws in openpyxl.load_workbook(files[0]) for row in ws.iter_rows() for x in row)
        assert "Phân tích sơ bộ theo BCNCKT, chưa phải HSMT chính thức" in text and "CHUA_RO" not in text

        rq.confirm(db, "P", "hsmt.txt")
        diff = {d["change"]: d for d in rq.diff(db, "P")}
        assert set(diff) == {"Sửa", "Thêm", "Bỏ"}
        assert "0.5" in diff["Sửa"]["old"] and "0.3" in diff["Sửa"]["new"] and "RS-485" in diff["Thêm"]["new"]
        files = report.write_all(tmp_path / "out", db, "P")
        assert [f.name for f in files] == ["Ma_tran_dap_ung_ky_thuat.xlsx", "Khac_biet_BCNCKT_HSMT.xlsx"]
        assert rq.active(db, "P")[0]["role"] == "HSMT" and rq.active(db, "Khac")[0] is None


def test_unit_is_not_a_condition_and_file_can_be_read_again(tmp_path):
    f = tmp_path / "bc.txt"
    f.write_text("đo gió đơn vị m/s, chính xác 0.5\n", encoding="utf-8")
    reply = _reply(_req("Đo gió", "đo gió đơn vị m/s", _cond("unit", "=", "m/s"), _cond("accuracy", "<=", "0.5", "m/s")))
    with Database(":memory:") as db:
        rq.read(db, FakeClient([reply]), "P", f)
        assert [c["param"] for c in rq.active(db, "P")[1][0]["conditions"]] == ["accuracy"]
        assert rq.read(db, FakeClient([]), "P", f).added == 0
        assert rq.read(db, FakeClient([reply]), "P", f, again=True).added == 1
        assert len(rq.active(db, "P")[1]) == 1


def _hsmt(db, tmp_path, name, text, device="cảm biến gió", role="HSMT"):
    f = tmp_path / name
    f.write_text(text, encoding="utf-8")
    rq.read(db, FakeClient([_reply(_req(text, text, _cond("accuracy", "<=", "0,5", "m/s"), device=device))]),
            "P", f, role=role)


def test_hsmt_split_into_several_files_keeps_all_requirements(tmp_path):
    with Database(":memory:") as db:
        _hsmt(db, tmp_path, "chuong3.txt", "Sai số gió không quá 0,5 m/s")
        _hsmt(db, tmp_path, "chuong5.txt", "Sai số mưa không quá 0,5 mm", device="lượng mưa")
        rq.confirm(db, "P", "chuong3.txt")
        rq.confirm(db, "P", "chuong5.txt")
        doc, reqs = rq.active(db, "P")
        assert doc["title"] == "chuong3.txt + chuong5.txt" and len(reqs) == 2
        assert [r["doc_title"] for r in reqs] == ["chuong3.txt", "chuong5.txt"]
        assert len({r["code"] for r in reqs}) == 2
        rows = report.matrix(db, "P")[2]
        assert rows[0]["req_where"].startswith("chuong3.txt, ")


def test_new_version_of_same_hsmt_file_replaces_old_one(tmp_path):
    with Database(":memory:") as db:
        _hsmt(db, tmp_path, "c5.txt", "Sai số gió không quá 0,5 m/s")
        rq.confirm(db, "P", "c5.txt")
        _hsmt(db, tmp_path, "c5.txt", "Sai số gió không quá 0,3 m/s")
        rq.confirm(db, "P", "c5.txt")
        assert [r["quote"] for r in rq.active(db, "P")[1]] == ["Sai số gió không quá 0,3 m/s"]


def test_remove_wrongly_read_file_restores_previous_basis(tmp_path):
    with Database(":memory:") as db:
        _hsmt(db, tmp_path, "bcnckt.txt", "Sai số gió không quá 0,5 m/s", role="BCNCKT")
        _hsmt(db, tmp_path, "nham.txt", "Sai số mưa không quá 0,5 mm", role="BCNCKT")
        assert rq.active(db, "P")[0]["title"] == "nham.txt"
        with pytest.raises(ValueError):
            rq.remove(db, "P", "khong_co.txt")
        assert rq.remove(db, "P", "nham.txt") == 1
        assert rq.active(db, "P")[0]["title"] == "bcnckt.txt" and len(rq.docs(db, "P")) == 1


def test_many_values_are_judged_one_by_one():
    need = _cond("operating_temperature", "range", "-10", "°C", value_max="49")
    same = [_param("operating_temperature", "-40 ... +60", "°C"), _param("operating_temperature", "-55 to +70", "°C")]
    assert compare.check(need, same)["result"] == "DAT"                       # số khác nhau nhưng số nào cũng đạt
    assert len(compare.check(need, same)["params"]) == 2                      # vẫn đưa đủ nguồn
    mixed = [same[0], _param("operating_temperature", "0 to +40", "°C")]
    assert compare.check(need, mixed)["result"] == "CHUA_RO"
    unread = [same[0], _param("operating_temperature", "-40 to 60 or 0 to 40 (option)", "°C")]
    assert compare.check(need, unread)["result"] == "CO_DIEU_KIEN"            # còn mức khác phải chọn đúng cấu hình
    fail = [_param("operating_temperature", "0 to +40", "°C"), unread[1]]
    assert compare.check(need, fail)["result"] == "CHUA_RO"
    assert compare.check(need, [{**p, "status": "MAU_THUAN"} for p in same])["result"] == "CHUA_RO"


_TWO = "hoặc ±2% giá trị đo, tùy theo giá trị nào lớn hơn, trong dải 0 ÷ 75 m/s"


@pytest.mark.parametrize("value, unit, cond, want", [
    ("±0.1 m/s or 2 % of reading, whichever is greater", None, "wind speed 0 … 75 m/s", "DAT"),
    ("±0,1 m/s oder 2 % v.Mw. (der größere Wert gilt)", None, "Windgeschwindigkeit 0 … 75 m/s", "DAT"),
    ("±0.3 m/s or 3 % of reading, whichever is greater", None, "wind speed 0 … 75 m/s", "KHONG_DAT"),
    ("±0.1 m/s or 2 % of reading, whichever is greater", None, "wind speed 0 … 60 m/s", "CO_DIEU_KIEN"),     # chưa phủ hết dải
    ("±2%", "%", "wind speed @ 12 m/s", "CO_DIEU_KIEN"),                                                    # như AWI 2040
    ("±5 % of reading", None, "wind speed 75 … 90 m/s", "CHUA_RO"),                                         # ngoài khoảng yêu cầu
    ("±0.1 m/s or 2 %", None, "wind speed 0 … 75 m/s", "CHUA_RO"),                                          # không nói lấy số nào
    ("2% FS", None, "wind speed", "CHUA_RO"),                                                               # % toàn thang
    ("± 2", "°", "wind direction", "CHUA_RO"),
])
def test_accuracy_with_fixed_and_percent_levels(value, unit, cond, want):
    need = _cond("accuracy", "<=", "0,1", "m/s", _TWO)
    assert compare.check(need, [_param("accuracy", value, unit, cond)], "Thiết bị đo gió - tốc độ gió")["result"] == want


def test_out_of_range_accuracy_row_does_not_hide_the_good_one():
    need = _cond("accuracy", "<=", "0,1", "m/s", _TWO)
    rows = [_param("accuracy", "±0.1 m/s or 2 %, whichever is greater", None, "wind speed 0 … 75 m/s"),
            _param("accuracy", "±5 % of reading", None, "wind speed 75 … 90 m/s"), _param("accuracy", "±2", "°", "wind direction")]
    assert compare.check(need, rows, "tốc độ gió")["result"] == "DAT"
    cloud = _cond("accuracy", "<=", "10 m (33ft) hoặc 2% giá trị đo", None, "so với mục tiêu cố định, tùy theo giá trị nào lớn hơn")
    assert compare.check(cloud, [_param("accuracy", "Greater of ±1 % or ±4 m (12 ft)", "% / m (ft)")])["result"] == "CO_DIEU_KIEN"
