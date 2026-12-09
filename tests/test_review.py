import json
from datetime import date

import openpyxl
import pytest

from kaiwos.agents.orchestrator import Orchestrator, pick_project_files
from kaiwos.db import Database
from kaiwos.llm import FakeClient
from kaiwos.review import (apply, build_review, bump_version, import_feedback, load_cases, propose, revert,
                           run_golden, save_case)
from kaiwos.review.prompt_update import agent_of

TODAY = date.today()


def _db_with_data():
    db = Database(":memory:")
    s = db.add_source(url="http://a")
    db.add_tender("TEST", s, package_name="Gói A", award_price=9e8, winner="ABC", evidence="e", confidence="Cao")
    db.add_tender("TEST", s, package_name="Gói B", evidence="e", confidence="Thấp", notes="Bằng chứng không khớp nguyên văn tài liệu")
    db.add_unit_price("TEST", s, category="cảm biến gió", item_name="x", unit="bộ", price_vnd=1, evidence="e", confidence="Cao")
    sid = db.start_session("TEST", "agent1", "v0.1")
    db.end_session(sid, done="ok", errors="1 lỗi giả lập")
    db.log_inaccessible("http://captcha", "captcha", "TEST")
    return db


def test_build_review_sheets_and_autofill(tmp_path):
    p = build_review(_db_with_data(), TODAY, "TEST", tmp_path, out_dir=tmp_path / "r")
    wb = openpyxl.load_workbook(p)
    assert wb.sheetnames == ["1_Agent1", "2_Agent2", "3_Loi_han_che", "4_Chinh_prompt", "5_Viec_ngay_mai",
                             "Ket_qua_ra_soat", "Nhat_ky_phien_ban_prompt"]
    txt = "\n".join(str(c.value) for row in wb["3_Loi_han_che"].iter_rows() for c in row if c.value)
    assert "Bằng chứng không khớp nguyên văn" in txt and "captcha" in txt and "1 lỗi giả lập" in txt
    rs = wb["Ket_qua_ra_soat"]
    assert sum(1 for r in rs.iter_rows(values_only=True) if r[0] and str(r[0]).startswith("A1:")) == 3


def test_feedback_roundtrip(tmp_path):
    db = _db_with_data()
    p = build_review(db, TODAY, "TEST", tmp_path, out_dir=tmp_path / "r")
    wb = openpyxl.load_workbook(p)
    ws = wb["Ket_qua_ra_soat"]
    hdr = next(r for r in range(1, 12) if ws.cell(r, 1).value == "Tham chiếu")
    ws.cell(hdr + 1, 3, "Đúng")
    ws.cell(hdr + 2, 3, "SAI"); ws.cell(hdr + 2, 4, "giá lệch"); ws.cell(hdr + 2, 5, "Yêu cầu ghi VAT")
    ws.cell(hdr + 3, 3, "không rõ")                              # không hợp lệ -> bỏ qua có báo
    p4 = wb["4_Chinh_prompt"]
    h4 = next(r for r in range(1, 12) if p4.cell(r, 1).value == "Agent")
    for col, v in enumerate(["Agent 1", "đoạn VAT", "Luôn ghi VAT", "x"], 1):
        p4.cell(h4 + 1, col, v)
    p4.cell(h4 + 2, 2, "chưa duyệt"); p4.cell(h4 + 2, 3, "bỏ qua")   # không có x -> không nạp
    wb.save(p)
    r = import_feedback(db, p, TODAY.isoformat())
    assert r["feedback"] == 2 and r["prompt_edits"] == 1 and len(r["skipped"]) == 1
    fb = db.feedback()
    assert {f["verdict"] for f in fb} == {"đúng", "sai", "thiếu"} and any(f["output_ref"] == "prompt:agent1" for f in fb)


def test_agent_of_and_bump():
    assert agent_of("A1:Bang_A:#3") == "agent1" and agent_of("A2:out:#1") == "agent2" and agent_of("prompt:agent2") == "agent2"
    assert bump_version("<!-- prompt_version: v0.1 -->\nx")[1:] == ("v0.1", "v0.2")


PROMPT = "<!-- prompt_version: v0.1 -->\nKHÔNG bịa số liệu. Trích nguyên văn.\n"


def _prompts(tmp_path):
    d = tmp_path / "prompts"; d.mkdir()
    (d / "agent1_gia_hop_dong.md").write_text(PROMPT, encoding="utf-8")
    (d / "CHANGELOG.md").write_text("# Lịch sử\n", encoding="utf-8")
    return d


def test_prompt_propose_apply_changelog(tmp_path):
    d, db = _prompts(tmp_path), Database(":memory:")
    db.add_feedback(review_date="2026-12-09", output_ref="A1:Bang_A:#1", verdict="sai", comment="thiếu VAT")
    new = "<!-- prompt_version: v0.1 -->\nKHÔNG bịa số liệu. Trích nguyên văn. Luôn ghi VAT.\n"
    p = propose(db, FakeClient([new]), "agent1", d)
    assert p.changed and p.new_version == "v0.2" and "+Luôn ghi VAT" in p.diff.replace("+KHÔNG bịa số liệu. Trích nguyên văn. ", "+")
    assert (d / "agent1_gia_hop_dong.md").read_text(encoding="utf-8") == PROMPT        # chưa duyệt -> chưa ghi
    apply(db, p, "Anh Tùng", d)
    assert "v0.2" in (d / "agent1_gia_hop_dong.md").read_text(encoding="utf-8")
    assert "Anh Tùng" in (d / "CHANGELOG.md").read_text(encoding="utf-8")
    assert db.feedback(only_unapplied=True) == []
    revert(p, d)
    assert (d / "agent1_gia_hop_dong.md").read_text(encoding="utf-8") == PROMPT


def test_prompt_update_refuses_dropping_safety_rule(tmp_path):
    d, db = _prompts(tmp_path), Database(":memory:")
    db.add_feedback(review_date="2026-12-09", output_ref="A1:x", verdict="sai", comment="c")
    with pytest.raises(ValueError, match="quy tắc bắt buộc"):
        propose(db, FakeClient(["<!-- prompt_version: v0.1 -->\nHãy ước lượng số liệu nếu thiếu."]), "agent1", d)


def test_no_feedback_no_proposal(tmp_path):
    assert propose(Database(":memory:"), FakeClient([]), "agent1", _prompts(tmp_path)) is None


DOC = "Nhà thầu Công ty ABC trúng gói AWOS Giả Lập với giá 900.000.000 đồng."
GOOD = json.dumps({"tenders": [{"package_name": "Gói AWOS Giả Lập", "award_price": 9e8, "winner": "Công ty ABC",
                                "evidence": "Công ty ABC trúng gói AWOS Giả Lập", "confidence": "Cao"}], "unit_prices": []})


def test_golden_pass_and_detects_regression(tmp_path):
    save_case(tmp_path, "ca1", "agent1", DOC, {"tenders": [{"package_name": "Gói AWOS Giả Lập", "award_price": 9e8,
                                                           "winner": "Công ty ABC"}]})
    cases = load_cases(tmp_path)
    assert run_golden(FakeClient([GOOD]), cases)[0].passed
    bad = json.dumps({"tenders": [{"package_name": "Gói AWOS Giả Lập", "award_price": 8e8, "winner": "Công ty ABC",
                                   "evidence": "Công ty ABC trúng", "confidence": "Cao"},
                                  {"package_name": "Gói bịa", "evidence": "BỊA", "confidence": "Cao"}], "unit_prices": []})
    r = run_golden(FakeClient([bad]), cases)[0]
    assert not r.passed and any("Thừa" in p for p in r.problems) and any("khớp" in p for p in r.problems)


def test_orchestrator_run_all_isolates_failure(tmp_path):
    db = Database(":memory:")
    results, errors = Orchestrator(db, FakeClient([]), {}).run_all(
        "TEST", project_dir=tmp_path / "none", company_dir=tmp_path / "none", manual_dir=tmp_path / "none",
        output_root=tmp_path / "out")
    assert [r.agent for r in results] == ["agent1"] and len(errors) == 1 and "agent2" in errors[0]


def test_pick_project_files_drops_r1_and_duplicate_pdf(tmp_path):
    for n in ("K0_a.md", "K1_b.txt", "BCNCKT.pdf", "R1_mau.md"):
        (tmp_path / n).write_text("x")
    assert [f.name for f in pick_project_files(tmp_path)] == ["K0_a.md", "K1_b.txt"]
