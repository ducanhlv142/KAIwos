"""File tổng hợp: danh mục cảm biến và giá nhà thầu (dữ liệu GIẢ LẬP)."""
import openpyxl

from kaiwos import tong_hop
from kaiwos.db import Database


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


def test_bidders_are_compared_on_price_only_and_blank_when_unknown(tmp_path):
    from kaiwos.compete import nha_thau

    with Database(":memory:") as db:
        _tender(db, "P1", "Công ty A", package_price=1000.0, award_price=900.0)
        _tender(db, "P2", "Công ty A", package_name="Gói của P1", package_price=1000.0, award_price=900.0)   # trùng gói
        _tender(db, "P2", "Công ty B")
        a, b = nha_thau.summary(nha_thau.packages(db))
        assert a["won"] == 1 and round(a["cut"], 3) == 0.1 and a["low"] == 900.0
        assert b["name"] == "Công ty B" and b["low"] is None and b["cut"] is None                # không có giá: để trống
        assert [r["name"] for r in nha_thau.packages(db, "P2")] == ["Công ty A", "Công ty B"]     # không trộn dự án
        cells = _sheet(nha_thau.book(tmp_path, db), "Nha_thau_gia")
        head = next(r for r in cells if "Nhà thầu" in r)
        assert not any("mạnh" in c.lower() or "yếu" in c.lower() for c in head)
