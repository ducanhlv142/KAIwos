"""B1_du_lieu/Ma_tran_dap_ung_ky_thuat.xlsx và Khac_biet_BCNCKT_HSMT.xlsx."""
from __future__ import annotations

from pathlib import Path

from kaiwos.db import Database
from kaiwos.kho import equipment
from kaiwos.match import compare, reviews
from kaiwos.match import requirements as rq
from kaiwos.writers import Col, Meta, SheetSpec, write_xlsx

_VERSION = "doi_chieu v1"
DRAFT = "Phân tích sơ bộ theo BCNCKT, chưa phải HSMT chính thức"


def banner(doc: dict) -> str:
    return DRAFT if doc["role"] == "BCNCKT" else f"Theo HSMT: {doc['title']}"


def _where(r: dict) -> str:
    return f"trang {r['page']}" if r["page"] else f"dòng {r['line']}" if r["line"] else "không khớp nguyên văn"


def _ask(c: dict) -> str:
    bits = [c.get("param"), c.get("op"), c.get("value"), c.get("value_max"), c.get("unit")]
    return " ".join(str(b) for b in bits if b) + (f" ({c['condition']})" if c.get("condition") else "")


def matrix(db: Database, project: str) -> tuple[dict | None, list[dict], list[dict]]:
    """(tài liệu đang dùng, yêu cầu, dòng ma trận). Tính lại từ kho mỗi lần, không dùng lại kết quả cũ."""
    doc, reqs = rq.active(db, project)
    models: dict[tuple, list[dict]] = {}
    for p in equipment.find(db):
        if p["vendor"] and p["model"]:
            models.setdefault((p["device_type"], p["vendor"], p["model"], p["version"]), []).append(p)
    several = len({r["doc_title"] for r in reqs}) > 1
    for r in reqs:
        r["where"] = (f"{r['doc_title']}, " if several else "") + _where(r)      # số trang chỉ có nghĩa kèm tên file
    rows, settled = [], reviews.load(db, project)
    for r in reqs:
        base = {"code": r["code"], "device_type": r["device_type"], "requirement": r["requirement"],
                "need": f" {r['logic']} ".join(_ask(c) for c in r["conditions"]), "req_where": r["where"]}
        found = [(k, v) for k, v in models.items() if k[0] == r["device_type"]]
        if not found:
            got = reviews.judge(r, [], reviews.NO_MODEL, settled)
            rows.append({**base, "model": "(chưa có trong kho)", "model_id": reviews.NO_MODEL, "result": got["result"],
                         "reason": got["reason"] or "Kho chưa có model thuộc loại thiết bị này", "page": None,
                         "link": None, "reviewer": (got["review"] or {}).get("reviewer", ""), "req": r})
        for (_, vendor, model, version), params in found:
            name = reviews.model_id(vendor, model, version)
            got = reviews.judge(r, params, name, settled)
            src = got["used"][0] if got["used"] else None
            link = None
            if src:
                path = Path(src["file_path"])
                link = src["url"] or (path.resolve().as_uri() if path.exists() else str(path))
            rows.append({**base, "model": name, "model_id": name, "result": got["result"],
                         "reason": got["reason"], "reviewer": (got["review"] or {}).get("reviewer", ""), "req": r,
                         "page": src["page"] if src else None, "link": link})
    for row in rows:
        row["result_vi"] = compare.RESULT_VI[row["result"]]
    return doc, reqs, rows


def write_matrix(out_dir: Path, db: Database, project: str) -> Path:
    doc, reqs, rows = matrix(db, project)
    if doc is None:
        raise ValueError(f"Dự án {project} chưa đọc BCNCKT/HSMT nào (vào tab Thiết bị & tiêu chuẩn, mục Đối chiếu)")
    title = banner(doc)
    count = lambda res: sum(r["result"] == res for r in rows)
    unclear = [r for r in rows if r["result"] == "CHUA_RO"]
    lost = [r for r in reqs if not r["line"] and not r["page"]]
    summary = [("Căn cứ", title), ("Tài liệu", doc["title"]),
               ("Đã đọc hết tài liệu", "Có" if doc["done"] else "CHƯA – bấm trích yêu cầu lần nữa để đọc tiếp"),
               ("Số yêu cầu kỹ thuật", len(reqs)), ("Lượt đối chiếu: Đạt", count("DAT")),
               ("Không đạt", count("KHONG_DAT")), ("Có điều kiện", count("CO_DIEU_KIEN")), ("Chưa rõ", len(unclear)),
               ("Dòng do người duyệt", sum(bool(r["reviewer"]) for r in rows)),
               ("Yêu cầu có trích dẫn không khớp nguyên văn", len(lost)),
               ("Việc cần làm tiếp", "Nạp datasheet thiết bị định chào, rồi duyệt các dòng ở sheet Con_chua_ro (tab Thiết bị & tiêu chuẩn, mục Đối chiếu)" if unclear
                else "Rà soát các dòng Không đạt và Có điều kiện")]
    sheets = [
        SheetSpec("Tom_tat", [Col("Mục", "k", width=48), Col("Kết quả", "v", width=80)],
                  [{"k": k, "v": v} for k, v in summary], title=title),
        SheetSpec("Ma_tran", [
            Col("Mã yêu cầu", "code", width=13), Col("Loại thiết bị", "device_type", width=18),
            Col("Yêu cầu", "requirement", width=50), Col("Ngưỡng", "need", width=36), Col("Model", "model", width=28),
            Col("Kết quả", "result_vi", width=14), Col("Lý do", "reason", width=60), Col("Người duyệt", "reviewer", width=16),
            Col("Trang datasheet", "page", "int", 10),
            Col("Nguồn", "link", "link", 45)], rows, title=title),
        SheetSpec("Yeu_cau", [
            Col("Mã", "code", width=13), Col("Hạng mục", "item", width=28), Col("Loại thiết bị", "device_type", width=18),
            Col("Yêu cầu", "requirement", width=60), Col("Các ý", "logic", width=8), Col("Vị trí", "where", width=18),
            Col("Trích nguyên văn", "quote", width=70)], reqs, title=title),
        SheetSpec("Con_chua_ro", [
            Col("Mã", "code", width=13), Col("Model", "model", width=28), Col("Thiếu gì", "reason", width=70),
            Col("Đã tìm ở đâu", "where", width=24), Col("Ảnh hưởng", "impact", width=40), Col("Cần hỏi ai", "who", width=30)],
            [{**r, "where": "Kho thiết bị", "impact": "Chưa kết luận được đáp ứng",
              "who": "Hãng sản xuất / kỹ thuật"} for r in unclear], title=title)]
    return write_xlsx(Path(out_dir) / "Ma_tran_dap_ung_ky_thuat.xlsx", sheets,
                      Meta(project=project, prompt_version=_VERSION))


def write_diff(out_dir: Path, db: Database, project: str) -> Path | None:
    rows = rq.diff(db, project)
    if not rows:
        return None
    count = lambda c: sum(r["change"] == c for r in rows)
    _, _, checked = matrix(db, project)
    results: dict[str, list[str]] = {}
    for r in checked:
        results.setdefault(r["code"], []).append(f"{r['model']}: {r['result_vi']}")
    for r in rows:
        r["now"] = "" if r["change"] == "Bỏ" else "; ".join(results.get(r["code"], []))
    sheets = [
        SheetSpec("Tom_tat", [Col("Mục", "k", width=40), Col("Số yêu cầu", "v", "int", 14)],
                  [{"k": c, "v": count(c)} for c in ("Giữ nguyên", "Sửa", "Thêm", "Bỏ")],
                  title="Khác biệt giữa BCNCKT và HSMT"),
        SheetSpec("Khac_biet", [
            Col("Thay đổi", "change", width=12), Col("Mã (HSMT)", "code", width=13),
            Col("Loại thiết bị", "device_type", width=18), Col("BCNCKT", "old", width=50), Col("HSMT", "new", width=50),
            Col("Trích BCNCKT", "old_quote", width=50), Col("Trích HSMT", "new_quote", width=50),
            Col("Đối chiếu theo HSMT", "now", width=50)], rows, title="Khác biệt giữa BCNCKT và HSMT")]
    return write_xlsx(Path(out_dir) / "Khac_biet_BCNCKT_HSMT.xlsx", sheets,
                      Meta(project=project, prompt_version=_VERSION))


def write_all(out_dir: Path, db: Database, project: str) -> list[Path]:
    return [p for p in (write_matrix(out_dir, db, project), write_diff(out_dir, db, project)) if p]
