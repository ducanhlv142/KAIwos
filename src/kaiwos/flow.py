"""Luồng làm việc B1 → B2 → B3 → Phương án hồ sơ → Tuyên bố đáp ứng: trạng thái từng bước, chế độ, baseline, token.

Chỉ đọc dữ liệu đã có; không gọi LLM, không ghi gì.
"""
from __future__ import annotations

import json
from pathlib import Path

from kaiwos.config import ROOT
from kaiwos.compete import hang
from kaiwos.db import Database
from kaiwos.match import report as match_report
from kaiwos.match import requirements as rq
from kaiwos.plans import engine
from kaiwos.pricing import fx, records
from kaiwos.statement import build

TITLES = {"b1": "B1 – Giá và dữ liệu thiết bị", "b2": "B2 – Chiến lược và hãng đối thủ", "b3": "B3 – Bản chào đa phương án",
          "plans": "Phương án hồ sơ thầu và giá", "statement": "Tuyên bố đáp ứng"}


def mode(db: Database, project: str) -> tuple[str | None, str]:
    """Đang làm theo BCNCKT hay HSMT; HSMT chỉ tính khi người dùng đã xác nhận."""
    doc, _ = rq.active(db, project)
    return (doc["role"], doc["title"] if doc["role"] == "HSMT" else "") if doc else (None, "")


def _last_run(db: Database, project: str):
    return db.conn.execute("SELECT * FROM plan_runs WHERE project=? AND done=1 ORDER BY id DESC LIMIT 1",
                           (project,)).fetchone()


def baseline(db: Database, project: str) -> tuple[str, str, bool] | None:
    """(mã, tên, là baseline tạm) của lượt so phương án mới nhất; tính lại từ dữ liệu đã khoá."""
    run = _last_run(db, project)
    if run is None:
        return None
    snap, plans = json.loads(run["snapshot"]), json.loads(run["plans"])
    res = engine.evaluate(snap, plans)
    if not res["best"]:
        return None
    return res["best"], next(p["name"] for p in plans if p["code"] == res["best"]), res["provisional"]


def tokens(db: Database, project: str) -> dict:
    """Token đã dùng của dự án, tính cả đọc/ghi cache; 'không rõ' (NULL) coi là 0 và nằm ngoài tổng."""
    by_step: dict[str, int] = {}
    calls = 0
    for r in db.conn.execute("SELECT step, input_tokens i, output_tokens o, cache_read_tokens r, cache_write_tokens w "
                             "FROM llm_usage WHERE project=?", (project,)):
        calls += 1
        by_step[r["step"] or "(không rõ)"] = by_step.get(r["step"] or "(không rõ)", 0) + sum(
            r[k] or 0 for k in ("i", "o", "r", "w"))
    return {"calls": calls, "total": sum(by_step.values()), "by_step": dict(sorted(by_step.items(),
                                                                                 key=lambda kv: -kv[1]))}


def _latest(folder: Path, suffix: str) -> list[Path]:
    dirs = sorted(d for d in folder.glob(f"*_{suffix}") if d.is_dir())
    return sorted(f for f in dirs[-1].iterdir() if f.is_file()) if dirs else []


def _files(folder: Path, *names: str) -> list[Path]:
    return sorted((f for n in names for f in (folder / n).glob("*") if f.is_file() and not f.name.startswith("~$")),
                  key=lambda f: f.name)


def _price_gaps(db: Database, project: str) -> list[str]:
    rows = records.evaluate(db.unit_prices(project), fx.rates(db))
    weak = [p for p in rows if p["status"] != "DUNG_DUOC"]
    return [f"{len(weak)}/{len(rows)} mức giá chưa đủ thông tin để dùng trong phép tính (xem Chi_tiet_gia.xlsx)"] if weak else []


def _match_gaps(db: Database, project: str) -> list[str]:
    doc, reqs, rows = match_report.matrix(db, project)
    if doc is None:
        return ["Chưa đọc BCNCKT/HSMT (vào tab Thiết bị & tiêu chuẩn, mục Đối chiếu)"]
    out = []
    unclear = sum(r["result"] == "CHUA_RO" for r in rows)
    if unclear:
        out.append(f"{unclear} lượt đối chiếu kỹ thuật còn chưa rõ: cần nạp datasheet thiết bị")
    lost = sum(not r["line"] and not r["page"] for r in reqs)
    if lost:
        out.append(f"{lost} yêu cầu có trích dẫn không khớp nguyên văn với tài liệu")
    if not doc["done"]:
        out.append("Chưa đọc hết tài liệu yêu cầu")
    return out


def _rival_gaps(db: Database, project: str) -> list[str]:
    if not hang.mine_of(db, project):
        return [hang.NOT_CHOSEN]
    compared = hang.overview(db, project)
    if not compared:
        return ["Kho chưa có cảm biến nào để so với hãng đối thủ"]
    lacking = [res["device_type"] for res in compared if not res["rivals"]]
    return [f"Chưa có datasheet hãng đối thủ cho: {', '.join(lacking)} (tab Thiết bị & tiêu chuẩn, mục Đối thủ)"] if lacking else []


def steps(db: Database, project: str, out_dir: Path) -> list[dict]:
    """Mỗi bước: tên, trạng thái, file đã có, danh sách còn chưa rõ."""
    out_dir = Path(out_dir)
    run = _last_run(db, project)
    plan_gaps = list(json.loads(run["snapshot"])["warnings"]) if run else []
    if run:
        res = engine.evaluate(json.loads(run["snapshot"]), json.loads(run["plans"]))
        if res["quotes_needed"]:
            plan_gaps.append(f"{len(res['quotes_needed'])} hạng mục cần xin báo giá trước khi kết luận")
    statement_files = _files(out_dir, "Tuyen_bo_dap_ung")
    spec = {"b1": (_files(out_dir, "B1_du_lieu"), _price_gaps(db, project) + _match_gaps(db, project)),
            "b2": (_latest(out_dir, "agent2") + _files(out_dir, "B2_chien_luoc"), _rival_gaps(db, project)),
            "b3": (_latest(out_dir, "agent3"), []),
            "plans": (_files(out_dir, "B3_gia", "Phuong_an_ho_so"), plan_gaps),
            "statement": (statement_files, build.missing(db, project, ROOT / "input" / "templates"))}
    spec["b1"] = (_latest(out_dir, "agent1") + spec["b1"][0], spec["b1"][1])
    spec["b1"] = (sorted(spec["b1"][0], key=lambda f: f.name), spec["b1"][1])
    out = []
    for key, (files, gaps) in spec.items():
        done = bool(run) if key == "plans" else bool(files)
        status = ("Có bản nháp" if any("_NHAP" in f.name for f in files) else "Đã có kết quả") if (
            key == "statement" and files) else "Đã có kết quả" if done else "Chưa làm"
        out.append({"key": key, "title": TITLES[key], "status": status, "files": files, "unclear": gaps})
    return out
