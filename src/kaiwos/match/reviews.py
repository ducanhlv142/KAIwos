"""Người duyệt các dòng mà code không tự kết luận được (yêu cầu định tính, khác điều kiện đo…).

Code vẫn quyết trước: dòng đã "Không đạt" theo datasheet thì người duyệt không lật được, phải sửa dữ liệu nguồn.
Kết quả duyệt gắn với đúng nội dung yêu cầu; BCNCKT/HSMT đổi câu chữ hay ngưỡng thì phải duyệt lại.
"""
from __future__ import annotations

import hashlib
from datetime import datetime

from kaiwos.db import Database
from kaiwos.kho.documents import squash
from kaiwos.match import compare
from kaiwos.match.requirements import signature
from kaiwos.plans.engine import EQUIPMENT

OPEN = ("CHUA_RO", "CO_DIEU_KIEN")
NO_MODEL = ""                     # yêu cầu không gắn thiết bị (bảo hành, đào tạo, cam kết chung)


def key(req: dict) -> str:
    body = "|".join((req["device_type"] or "", squash(req["quote"] or req["requirement"]), signature(req)))
    return hashlib.sha1(body.encode("utf-8")).hexdigest()


def model_id(vendor, model, version) -> str:
    return " ".join(filter(None, (vendor, model, version)))


def save(db: Database, project: str, req: dict, model: str, result: str, *, basis: str, reviewer: str,
         offer: str = "", proof: str = "", current: str = "CHUA_RO") -> None:
    """basis là căn cứ nội bộ; offer và proof mới được ghi vào Tuyên bố đáp ứng."""
    if current not in OPEN:
        raise ValueError(f"Dòng này đã kết luận theo datasheet ({compare.RESULT_VI[current]}): sửa dữ liệu nguồn, không duyệt tay")
    if result not in ("DAT", "KHONG_DAT"):
        raise ValueError("Kết quả duyệt phải là Đạt hoặc Không đạt")
    if not model and req["device_type"] in EQUIPMENT:
        raise ValueError("Yêu cầu về thiết bị phải duyệt cho một model cụ thể: nạp datasheet trước")
    if not basis.strip() or not reviewer.strip():
        raise ValueError("Phải ghi căn cứ và tên người duyệt")
    with db._tx() as c:
        c.execute("INSERT OR REPLACE INTO match_reviews(project,req_key,model,result,basis,offer,proof,reviewer,created_at,"
                  "requirement) VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (project, key(req), model, result, basis.strip(), offer.strip(), proof.strip(), reviewer.strip(),
                   datetime.now().isoformat(timespec="seconds"), req["requirement"]))


def remove(db: Database, project: str, req: dict, model: str) -> None:
    with db._tx() as c:
        c.execute("DELETE FROM match_reviews WHERE project=? AND req_key=? AND model=?", (project, key(req), model))


def load(db: Database, project: str) -> dict[tuple[str, str], dict]:
    return {(r["req_key"], r["model"]): dict(r)
            for r in db.conn.execute("SELECT * FROM match_reviews WHERE project=?", (project,))}


def orphans(db: Database, project: str, reqs: list[dict]) -> list[dict]:
    """Kết quả duyệt không còn khớp yêu cầu nào (đọc lại tài liệu, HSMT thay BCNCKT). Không tự áp lại vì có thể đã là
    yêu cầu khác; chỉ báo để người duyệt lại."""
    now = {key(r) for r in reqs}
    return [r for (k, _), r in load(db, project).items() if k not in now]


def judge(req: dict, params: list[dict], model: str, reviews: dict) -> dict:
    """Kết luận một yêu cầu với một model: {result, reason, parts, used, review}. Dùng chung cho ma trận, phương án
    và Tuyên bố đáp ứng để ba nơi luôn nói giống nhau. "Đạt" phải có trang datasheet hoặc có người duyệt."""
    parts = [compare.check(c, params) for c in req["conditions"]] if model else []
    result = compare.combine(req["logic"], parts) if model else "CHUA_RO"
    used = list({(p["name"], p["value"], p["unit"], p["condition"]): p
                 for x in parts for p in x["params"] if p["page"]}.values())
    if result == "DAT" and not used:
        result = "CHUA_RO"
    reason = "; ".join(dict.fromkeys(x["reason"] for x in parts))
    review = reviews.get((key(req), model)) if result in OPEN else None
    if review:
        result = review["result"]
        reason = f"{review['reviewer']} duyệt ngày {review['created_at'][:10]}: {review['basis']}"
    return {"result": result, "reason": reason, "parts": parts, "used": used, "review": review}
