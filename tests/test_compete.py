"""Giai đoạn 4: đối thủ và phương án cạnh tranh (dữ liệu GIẢ LẬP)."""
import json

import docx
import openpyxl

import pytest
from kaiwos.compete import analysis, facts, hang, report
from kaiwos.db import Database
from kaiwos.llm import FakeClient


def _tender(db, src, **kw):
    f = {"package_name": "Gói AWOS giả lập", "winner": "Công ty A", "package_price": 1000.0, "award_price": 900.0,
         "equipment_brand": "Hãng X", "approval_date": "2025-03-01", "evidence": "trích", "confidence": "Cao", **kw}
    db.add_tender("P", src, **f)


def test_facts_from_tenders_discount_by_code_and_brand_is_only_possibility():
    with Database(":memory:") as db:
        s = db.add_source(url="https://x.gov.vn/a")
        _tender(db, s, joint_venture="Công ty B")
        fs = facts.all_facts(db, "P")
        text = " | ".join(f["content"] for f in fs)
        assert "giảm 10.0%" in text and {"Công ty A"} <= {f["competitor"] for f in fs}
        brand = next(f for f in fs if f["kind"] == "hãng thiết bị")
        assert brand["content"].startswith("Khả năng dùng Hãng X")
        assert all(f["id"].startswith("F") for f in fs) and facts.all_facts(db, "Khac") == []


def test_ingest_competitor_file_verifies_quotes(tmp_path):
    folder = tmp_path / "competitors"
    folder.mkdir()
    (folder / "b.txt").write_text("Công ty B có 5 kỹ sư bảo hành tại Đà Nẵng.", encoding="utf-8")
    reply = json.dumps({"facts": [
        {"competitor": "Công ty B", "kind": "năng lực", "content": "5 kỹ sư tại Đà Nẵng", "quote": "5 kỹ sư bảo hành"},
        {"competitor": "Công ty B", "kind": "giá", "content": "giảm giá 20%", "quote": "không hề có"}]})
    with Database(":memory:") as db:
        rep = facts.ingest(db, FakeClient([reply]), "P", [folder], tmp_path / "kho")
        assert rep.clauses == 2
        fs = facts.all_facts(db, "P")
        assert [f["verified"] for f in fs] == [True, False]
        assert facts.ingest(db, FakeClient([]), "P", [folder], tmp_path / "kho").skipped == ["b.txt"]


def _plan(tactics=(), criteria=()):
    return json.dumps({"tactics": list(tactics), "criteria": list(criteria), "groups": []})


def test_tactics_need_real_basis_and_all_groups_are_covered(tmp_path):
    with Database(":memory:") as db:
        hang.save_mine(db, "P", "Vaisala")
        s = db.add_source(url="https://x.gov.vn/a")
        _tender(db, s)
        ok = {"group": "Giá", "competitor": "Công ty A", "title": "Chào giá sát lịch sử", "basis": ["F1"],
              "benefit": "b", "risk": "r", "evidence_needed": "e", "actions": "a"}
        bad = {**ok, "group": "Dịch vụ", "title": "Không căn cứ", "basis": ["F999"]}
        analysis.run(db, FakeClient([_plan([ok, bad])]), "P", company="Hồ sơ công ty", system="")
        rows = analysis.tactics(db, "P")
        by = {r["title"]: r for r in rows}
        assert by["Chào giá sát lịch sử"]["usable"] == 1 and by["Không căn cứ"]["usable"] == 0
        assert {r["grp"] for r in rows} == set(analysis.GROUPS)
        # chạy lại thay kết quả cũ, không nhân đôi
        analysis.run(db, FakeClient([_plan([ok])]), "P", company="", system="")
        assert len(analysis.tactics(db, "P")) == len(analysis.GROUPS)


def _kho(db, vendor, value):
    s = db.add_source(file_path=f"{vendor}.pdf", sha256=vendor)
    db.conn.execute("INSERT INTO documents(kind,sha256,source_id,title,file_path,pages,added_at) "
                    "VALUES ('thiet_bi',?,?,?,?,1,'x')", (vendor, s, vendor, vendor + ".pdf"))
    doc = db.conn.execute("SELECT MAX(id) FROM documents").fetchone()[0]
    db.conn.execute("INSERT INTO equipment_params(document_id,vendor,model,device_type,name,value,unit,page,created_at) "
                    "VALUES (?,?,'M1','cảm biến gió','accuracy',?,'m/s',1,'x')", (doc, vendor, value))


def test_criteria_that_only_one_vendor_meets_is_flagged_and_excluded(tmp_path):
    crit = lambda v: {"title": f"Sai số gió {v}", "reason": "an toàn khai thác", "standard": "ICAO Annex 3",
                      "device_type": "cảm biến gió", "conditions": [{"param": "accuracy", "op": "<=", "value": v,
                                                                     "unit": "m/s"}]}
    with Database(":memory:") as db:
        _kho(db, "Một", "0.2")
        _kho(db, "Hai", "0.4")
        hang.save_mine(db, "P", "Một")
        analysis.run(db, FakeClient([_plan(criteria=[crit("0.3"), crit("0.5"), crit("0.1"),
                                                     {**crit("0.5"), "standard": "TC bịa"}])]), "P", company="", system="")
        rows = [r for r in analysis.tactics(db, "P") if r["kind"] == "tieu_chi"]
        one, two, none, fake = rows
        assert one["usable"] == 0 and "hạn chế cạnh tranh" in one["flag"] and one["vendors"] == 1
        assert two["usable"] == 1 and two["vendors"] == 2
        assert none["usable"] == 0 and fake["usable"] == 0 and "tiêu chuẩn" in fake["flag"]

        files = report.write_all(tmp_path / "out", db, "P")
        assert [f.name for f in files] == ["So_sanh_doi_thu.xlsx", "Chien_luoc_canh_tranh.docx"]
        wb = openpyxl.load_workbook(files[0])
        assert wb.sheetnames[0] == "Tom_tat" and "Con_chua_ro" in wb.sheetnames
        text = "\n".join(p.text for p in docx.Document(str(files[1])).paragraphs)
        assert "Tóm tắt" in text and "hạn chế cạnh tranh" in text


def test_search_from_competitor_names_only(tmp_path):
    from kaiwos.compete import facts
    from kaiwos.db import Database
    from kaiwos.llm import FakeClient

    with Database(":memory:") as db:
        class Searcher(FakeClient):
            def complete_json_research(self, prompt, **kw):
                self.calls.append(prompt)
                return {"urls": []}

        llm = Searcher([])
        facts.search(db, llm, "P", tmp_path, names=["Công ty Đối Thủ A", " ", "Công ty B"], delay=0)
        assert "Công ty Đối Thủ A; Công ty B" in llm.calls[0]
        with pytest.raises(ValueError):
            facts.search(db, Searcher([]), "P", tmp_path, names=[], delay=0)
