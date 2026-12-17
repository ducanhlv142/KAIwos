"""Giai đoạn 2: tải PDF từ web, kho thiết bị, kho tiêu chuẩn (tài liệu GIẢ LẬP)."""
import json

import httpx
import openpyxl
import pymupdf
import pytest

from kaiwos.collectors.web import fetch_page
from kaiwos.db import Database
from kaiwos.kho import equipment, report, search, standards
from kaiwos.llm import FakeClient


def _pdf(path, pages):
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_text((50, 72), text, fontsize=10)
    doc.save(path)
    doc.close()
    return path


def _client(body, ctype="application/pdf"):
    def h(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, content=body, headers={"content-type": ctype})
    return httpx.Client(transport=httpx.MockTransport(h))


def test_pdf_is_downloaded_as_bytes_and_read(tmp_path):
    body = _pdf(tmp_path / "a.pdf", ["Accuracy of wind speed sensor is 0.5 m/s " * 3]).read_bytes()
    r = fetch_page("https://x.test/ds.pdf", _client(body), tmp_path / "raw")
    assert r.ok and r.raw_path.suffix == ".pdf" and r.raw_path.read_bytes() == body and "0.5 m/s" in r.text


def test_download_over_size_limit_is_refused(tmp_path):
    r = fetch_page("https://x.test/big.pdf", _client(b"%PDF" + b"0" * 2000), tmp_path, max_bytes=1000)
    assert not r.ok and "dung lượng" in r.reason and not list(tmp_path.glob("*.pdf"))


def _param(value, quote, version="v1", **kw):
    return {"vendor": "Acme", "model": "WS100", "version": version, "device_type": "cảm biến gió",
            "name": "accuracy", "value": value, "unit": "m/s", "quote": quote, **kw}


def _reply(*params):
    return json.dumps({"params": list(params)})


def test_ingest_two_versions_and_a_manual(tmp_path):
    folder = tmp_path / "eq"
    folder.mkdir()
    _pdf(folder / "a_datasheet_v1.pdf", ["Cover", "Accuracy 0.5 m/s for wind speed"])
    _pdf(folder / "b_datasheet_v2.pdf", ["Accuracy 0.3 m/s for wind speed version 2"])
    _pdf(folder / "c_manual_v1.pdf", ["Intro", "Intro", "Accuracy 1.0 m/s for wind speed"])
    llm = FakeClient([_reply(_param("0.5", "Accuracy 0.5 m/s")), _reply(_param("0.3", "Accuracy 0.3 m/s", "v2")),
                      _reply(_param("1.0", "Accuracy 1.0 m/s"), _param("9", "không có trong tài liệu", name="range"))])
    with Database(":memory:") as db:
        rep = equipment.ingest(db, llm, [folder], tmp_path / "kho")
        assert rep.documents == 3 and rep.params == 4 and not rep.errors
        rows = equipment.find(db, vendor="acme", model="ws100", name="accuracy")
        st = {(r["version"], r["value"]): (r["status"], r["page"]) for r in rows}
        assert st[("v2", "0.3")] == ("DUNG_DUOC", 1)                        # phiên bản khác không bị gộp
        assert st[("v1", "0.5")] == ("MAU_THUAN", 2) and st[("v1", "1.0")] == ("MAU_THUAN", 3)
        bad = equipment.find(db, name="range")[0]
        assert bad["status"] == "THAM_KHAO" and bad["page"] is None
        # nạp lại: không gọi LLM, không trùng
        again = equipment.ingest(db, FakeClient([]), [folder], tmp_path / "kho")
        assert again.documents == 0 and len(again.skipped) == 3
        assert db.conn.execute("SELECT COUNT(*) FROM equipment_params").fetchone()[0] == 4
        wb = openpyxl.load_workbook(report.equipment_book(tmp_path / "out", db, "P"))
        assert wb.sheetnames == ["Tom_tat", "Thong_so", "Tai_lieu", "Con_chua_ro"]
        assert "MAU_THUAN" not in " ".join(str(c.value) for r in wb["Con_chua_ro"].iter_rows() for c in r)


def test_long_manual_stops_at_budget_and_resumes(tmp_path):
    folder = tmp_path / "eq"
    folder.mkdir()
    line = "filler text " * 7 + "\n"
    _pdf(folder / "long.pdf", ["\n".join([line] * 40) for _ in range(9)])
    with Database(":memory:") as db:
        rep = equipment.ingest(db, FakeClient([_reply()] * 1), [folder], tmp_path / "kho", max_chunks=1, chunk_chars=9000)
        assert rep.pending and "trang" in rep.pending[0]
        rep = equipment.ingest(db, FakeClient([_reply()] * 9), [folder], tmp_path / "kho", chunk_chars=9000)
        assert not rep.pending and db.conn.execute("SELECT done FROM documents").fetchone()[0] == 1


def test_standards_status_comes_from_registry_not_llm(tmp_path):
    folder = tmp_path / "std"
    folder.mkdir()
    _pdf(folder / "doc.pdf", ["ICAO Doc 9837 second edition", "4.1 Wind speed accuracy shall be 0.5 m/s"])
    reply = json.dumps({"standard": {"number": "Doc 9837", "title": "AWOS manual", "edition": "2nd", "publisher": "ICAO"},
                        "clauses": [{"clause": "4.1", "device_type": "cảm biến gió", "requirement": "độ chính xác gió",
                                     "value": "0.5", "unit": "m/s", "quote": "Wind speed accuracy shall be 0.5 m/s"}]})
    with Database(":memory:") as db:
        rep = standards.ingest(db, FakeClient([reply]), [folder], tmp_path / "kho")
        assert rep.documents == 1 and rep.clauses == 1
        c = standards.clauses(db)[0]
        assert c["page"] == 2 and c["number"] == "Doc 9837"
        books = report.standard_book(tmp_path / "out", db, "P")
        wb = openpyxl.load_workbook(books)
        assert wb.sheetnames == ["Tom_tat", "Van_ban", "Dieu_khoan", "Con_chua_ro"]
        text = " ".join(str(c.value) for r in wb["Van_ban"].iter_rows() for c in r)
        assert "Chưa xác minh" in text and "ICAO Doc 4444" in text      # danh sách khởi đầu vẫn hiện dù chưa có file


def test_search_is_generic_and_only_takes_allowed_sources(tmp_path):
    class Web(FakeClient):
        def research(self, prompt, system=""):
            self.calls.append(prompt)
            return json.dumps({"urls": ["https://www.faa.gov/a.pdf", "https://www.scribd.com/doc/1"]})

    body = _pdf(tmp_path / "a.pdf", ["public document text " * 5]).read_bytes()
    with Database(":memory:") as db:
        llm = Web([])
        got, blocked, where = search.standards(db, llm, tmp_path / "kho", client=_client(body), delay=0)
        assert [p.suffix for p in got] == [".pdf"] and any("scribd" in b for b in blocked)
        assert list(where.values()) == ["https://www.faa.gov/a.pdf"]
        assert "AWOS-04" not in llm.calls[0] and "ICAO Doc 9837" not in llm.calls[0]


def test_concurrent_run_inserting_same_document_does_not_crash(tmp_path, monkeypatch):
    """Hai lượt đọc cùng lúc (bấm nút hai lần): lượt kia ghi tài liệu xen vào giữa thì không được văng lỗi UNIQUE."""
    folder = tmp_path / "eq"
    folder.mkdir()
    _pdf(folder / "a.pdf", ["Accuracy 0.5 m/s for wind speed"])
    with Database(":memory:") as db:
        real = db.add_source

        def add_source_and_race(**kw):
            sid = real(**kw)
            db.conn.execute("INSERT INTO documents(kind,sha256,source_id,title,file_path,pages,done,next_page,added_at) "
                            "VALUES ('thiet_bi',?,?,'a.pdf','a.pdf',1,1,2,'2026-01-01')", (kw["sha256"], sid))
            db.conn.commit()
            return sid

        monkeypatch.setattr(db, "add_source", add_source_and_race)
        rep = equipment.ingest(db, FakeClient([_reply(_param("0.5", "Accuracy 0.5 m/s"))]), [folder], tmp_path / "kho")
        assert not rep.errors and rep.documents == 0
        assert db.conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
