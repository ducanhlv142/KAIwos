"""File tổng hợp: danh mục cảm biến và hồ sơ đối thủ (dữ liệu GIẢ LẬP)."""
import json

import openpyxl

from kaiwos import tong_hop
from kaiwos.db import Database
from kaiwos.llm import FakeClient


def _param(db, doc, vendor, model, name, value, unit="m/s", page=1, device="cảm biến gió"):
    db.conn.execute(
        "INSERT INTO equipment_params(document_id,created_at,vendor,model,device_type,name,value,unit,page,quote) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)", (doc, "2026-01-01", vendor, model, device, name, value, unit, page, "trích"))


def _doc(db):
    src = db.add_source(url="https://example.com/a.pdf", kind="thiet_bi", sha256="x")
    cur = db.conn.execute("INSERT INTO documents(kind,sha256,source_id,title,file_path,pages,warnings,added_at,done) "
                          "VALUES ('thiet_bi','x',?,'a.pdf','a.pdf',2,'','2026-01-01',1)", (src,))
    return cur.lastrowid


def _tender(db, project, winner, **kw):
    src = db.add_source(url=f"https://example.com/{project}{winner}{len(kw)}", sha256=f"{project}{winner}{kw}")
    db.add_tender(project, src, **{"package_name": f"Gói của {project}", "winner": winner, "evidence": "trích",
                                   "confidence": "Cao", "approval_date": "2025-03-01", **kw})


def _sheet(path, name):
    ws = openpyxl.load_workbook(path)[name]
    return [[str(c.value or "") for c in r] for r in ws.iter_rows()]


def test_one_row_per_sensor_model(tmp_path):
    with Database(":memory:") as db:
        d = _doc(db)
        _param(db, d, "Omega", "W-1", "accuracy", "0.5")
        _param(db, d, "Omega", "W-1", "output", "RS485", "")
        _param(db, d, "Omega", "W-1", "resolution", "0.1", page=None)
        _param(db, d, "Omega", None, "accuracy", "1")
        rows = tong_hop.sensor_rows(db)
        assert len(rows) == 1 and rows[0]["model"] == "W-1" and rows[0]["accuracy"] == "0.5 m/s"
        assert "chưa kiểm chứng" in rows[0]["resolution"] and rows[0]["output"] == "RS485"
        cells = _sheet(tong_hop.sensor_book(tmp_path, db), "Danh_muc")
        assert any("W-1" in r and "Omega" in r for r in cells)


def test_competitor_profile_is_analysed_once_and_needs_evidence(tmp_path):
    with Database(":memory:") as db:
        _tender(db, "P1", "Công ty A", equipment_brand="Hãng X")
        _tender(db, "P2", "Công ty B")
        names = tong_hop.competitors(db)
        assert sorted(names) == ["Công ty A", "Công ty B"]
        a, b = names["Công ty A"][0]["id"], names["Công ty B"][0]["id"]
        reply = {"profiles": [
            {"competitor": "Công ty A", "strengths": [{"text": "Từng trúng gói AWOS", "basis": [a]},
                                                      {"text": "Không căn cứ", "basis": []}],
             "weaknesses": [{"text": "Mượn căn cứ của công ty khác", "basis": [b]}]},
            {"competitor": "Công ty B", "strengths": [], "weaknesses": []},
            {"competitor": "Công ty bịa", "strengths": [{"text": "x", "basis": [a]}], "weaknesses": []}]}
        llm = FakeClient([json.dumps(reply)])
        assert tong_hop.analyse_competitors(db, llm) == 2
        assert tong_hop.analyse_competitors(db, FakeClient([])) == 0          # không có gì mới: không tốn token
        cells = _sheet(tong_hop.competitor_book(tmp_path, db), "Doi_thu")
        text = " ".join(" ".join(r) for r in cells)
        assert "Từng trúng gói AWOS" in text and "Không căn cứ" not in text and "Mượn căn cứ" not in text
        assert "Công ty bịa" not in text and "Chưa rõ" in text
        _tender(db, "P2", "Công ty B", equipment_brand="Hãng Y")                # tin mới chỉ về B
        llm = FakeClient([json.dumps({"profiles": []})])
        assert tong_hop.analyse_competitors(db, llm) == 1
        assert "Công ty B" in llm.calls[0] and "Công ty A" not in llm.calls[0]
