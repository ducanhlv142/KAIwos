"""Giai đoạn 7: trạng thái từng bước của luồng làm việc, baseline, chế độ, token (dữ liệu GIẢ LẬP)."""
import json

from kaiwos import flow
from kaiwos.db import Database
from kaiwos.llm import FakeClient
from kaiwos.match import requirements as rq


def _snap():
    cand = {"id": "Acme W1", "vendor": "Acme", "model": "W1", "fail": 0, "unclear": 0, "passed": 1, "evidence": ["YC-1"],
            "exceed": 1, "beats": 0, "price": 100.0, "cost": 80.0, "price_src": "giá vốn", "unclear_reqs": []}
    return {"lines": [{"key": "g", "item": "Đo gió", "unit": "bộ", "qty": 1.0, "device_type": "cảm biến gió"}],
            "reqs": {"cảm biến gió": ["YC-1"]}, "candidates": {"cảm biến gió": [cand]}, "line_price": {},
            "tactics": [], "mode": "BCNCKT", "banner": "x", "warnings": ["Chưa phân tích đối thủ (kaiwos compete run)."],
            "margin": 0.2, "min_margin": 0.1, "evaluation": None, "weights": {"gia": 45, "bang_chung": 25, "loi_the": 20, "rui_ro": 10}}


def test_empty_project_every_step_not_started(tmp_path):
    with Database(":memory:") as db:
        got = flow.steps(db, "P", tmp_path)
        assert [s["key"] for s in got] == ["b1", "b2", "b3", "plans", "statement"]
        assert all(s["status"] == "Chưa làm" and not s["files"] for s in got)
        assert flow.mode(db, "P") == (None, "")
        assert flow.baseline(db, "P") is None and flow.tokens(db, "P")["calls"] == 0


def test_mode_baseline_tokens_and_unclear(tmp_path):
    from kaiwos.plans import engine

    with Database(":memory:") as db:
        h = tmp_path / "hsmt.txt"
        h.write_text("1. Sai số gió không quá 0,5 m/s", encoding="utf-8")
        reply = {"requirements": [{"item": "Gió", "device_type": "cảm biến gió", "requirement": "Sai số gió",
                                   "quote": "Sai số gió không quá 0,5 m/s", "logic": "VÀ",
                                   "conditions": [{"param": "accuracy", "op": "<=", "value": "0,5", "unit": "m/s"}]}]}
        rq.read(db, FakeClient([json.dumps(reply)]), "P", h, role="HSMT")
        assert flow.mode(db, "P") == (None, "")             # HSMT chưa xác nhận thì chưa tính
        rq.confirm(db, "P", "hsmt.txt")
        assert flow.mode(db, "P") == ("HSMT", "hsmt.txt")
        snap = _snap()
        plans, _ = engine.build_plans(snap, 10)
        db.conn.execute("INSERT INTO plan_runs(project,snapshot,plans,narrative,done,created_at) VALUES "
                        "('P',?,?,'{}',1,'2026-01-01')", (json.dumps(snap), json.dumps(plans)))
        db.conn.commit()
        code, name, provisional = flow.baseline(db, "P")
        assert code == "PA01" and name and provisional is False
        db.add_llm_usage({"project": "P", "step": "match_read", "input_tokens": 5, "output_tokens": 70,
                          "cache_read_tokens": 10, "cache_write_tokens": 20})
        db.add_llm_usage({"project": "Q", "step": "match_read", "input_tokens": 1, "output_tokens": 1})
        t = flow.tokens(db, "P")
        assert t["calls"] == 1 and t["total"] == 105 and t["by_step"] == {"match_read": 105}
        got = {s["key"]: s for s in flow.steps(db, "P", tmp_path)}
        assert got["plans"]["status"] == "Đã có kết quả" and "Chưa phân tích đối thủ" in " ".join(got["plans"]["unclear"])
        assert got["statement"]["status"] == "Chưa làm" and got["statement"]["unclear"]


def test_files_of_each_step_are_found(tmp_path):
    for rel in ("2026-12-01_1000_agent1/A1_Bang_gia.xlsx", "2026-12-02_1000_agent1/A1_Bang_gia_moi.xlsx",
                "2026-12-01_1100_agent2/A2_Danh_gia.docx", "B1_du_lieu/Ma_tran.xlsx", "B3_gia/Gia_cho_Sales.xlsx",
                "Phuong_an_ho_so/So_sanh.xlsx", "Tuyen_bo_dap_ung/Tuyen_bo_dap_ung_P_v01_NHAP.docx",
                "Tuyen_bo_dap_ung/Tuyen_bo_dap_ung_P_v01_NHAP_truy_vet.xlsx"):
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
    with Database(":memory:") as db:
        got = {s["key"]: s for s in flow.steps(db, "P", tmp_path)}
    assert [f.name for f in got["b1"]["files"]] == ["A1_Bang_gia_moi.xlsx", "Ma_tran.xlsx"]
    assert [f.name for f in got["b2"]["files"]] == ["A2_Danh_gia.docx"]
    assert [f.name for f in got["plans"]["files"]] == ["Gia_cho_Sales.xlsx", "So_sanh.xlsx"]
    assert [f.name for f in got["statement"]["files"]] == ["Tuyen_bo_dap_ung_P_v01_NHAP.docx",
                                                           "Tuyen_bo_dap_ung_P_v01_NHAP_truy_vet.xlsx"]
    assert got["statement"]["status"] == "Có bản nháp"
