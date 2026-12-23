"""Gom dữ liệu cho phương án thành một "ảnh chụp" cố định: bảng kê, model, kết quả đối chiếu, giá, đòn."""
from __future__ import annotations

import json
import re
from pathlib import Path

from kaiwos import config
from kaiwos.agents.agent1 import read_boq_rows
from kaiwos.compete import analysis, facts
from kaiwos.db import Database
from kaiwos.kho import equipment
from kaiwos.match import compare, reviews
from kaiwos.match import report as match_report
from kaiwos.pricing.equipment import has_child_of_same_kind, is_group_header
from kaiwos.pricing import fx, records
from kaiwos.readers import read_any
from kaiwos.plans import vtd
from kaiwos.plans.engine import EQUIPMENT, WEIGHTS

_START = (("cột", "cột"), ("bộ gá", "phụ kiện"), ("vật tư", "phụ kiện"), ("phụ kiện", "phụ kiện"),
          ("kim thu sét", "chống sét"), ("hệ thống chống sét", "chống sét"), ("cáp", "truyền dẫn"),
          ("phần mềm", "phần mềm"), ("* phần mềm", "phần mềm"), ("tủ", "tủ"), ("switch", "truyền dẫn"))
_HAS = ((r"ánh sáng nền|background", "ánh sáng nền"), (r"tầm nhìn|rvr", "tầm nhìn/RVR"),
        (r"đo mây|chân mây|trần mây", "ceilometer"), (r"giông sét|dông sét", "phát hiện giông sét"),
        (r"đo gió|đo hướng", "cảm biến gió"), (r"nhiệt độ|độ ẩm", "nhiệt độ - độ ẩm"), (r"áp suất|khí áp", "khí áp"),
        (r"lượng mưa", "lượng mưa"), (r"thời tiết hiện tại", "present weather"),
        (r"data ?logger|thu thập.*dữ liệu", "bộ thu thập dữ liệu"), (r"máy chủ|máy tính", "máy chủ/máy tính"),
        (r"màn hình", "màn hình hiển thị"), (r"truyền|thu phát|chuyển đổi quang", "truyền dẫn"),
        (r"ups|lưu điện", "UPS"), (r"ắc ?quy|ăc ?quy|bộ sạc", "nguồn/ắc quy"), (r"đào tạo|huấn luyện", "đào tạo"))


def device_type(item: str) -> str:
    s = " ".join(item.lower().split())
    for prefix, kind in _START:
        if s.startswith(prefix):
            return kind
    return next((kind for pattern, kind in _HAS if re.search(pattern, s)), "khác")


def lines(boq_rows: list[dict]) -> list[dict]:
    """Gộp cùng tên + đơn vị của các trạm/sân bay: số lượng cộng lại, không bỏ dòng nào có khối lượng."""
    out: dict[tuple, dict] = {}
    for i, r in enumerate(boq_rows):
        # dòng trạm và dòng cha chỉ là tiêu đề: tính giá ở dòng con (cùng quy tắc với Bảng C của Agent 1)
        if (not r.get("qty") or not r.get("unit") or records.canon(r["unit"]) == "trạm" or is_group_header(r["item"])
                or has_child_of_same_kind(boq_rows, i)):
            continue
        key = (records.canon(r["item"]), records.canon(r["unit"]))
        ln = out.setdefault(key, {"key": "|".join(key), "item": r["item"], "unit": r["unit"], "qty": 0.0,
                                  "device_type": device_type(r["item"])})
        ln["qty"] += r["qty"]
    return list(out.values())


def read_costs(path: Path) -> list[dict]:
    """Giá vốn do người dùng nạp: cột 'Giá vốn' cùng 'Hạng mục' hoặc 'Hãng' + 'Model'."""
    if not Path(path).is_file():
        return []
    out = []
    for t in read_any(path).tables:
        for i, row in enumerate(t.rows):
            head = [c.strip().lower() for c in row]
            cost = next((j for j, h in enumerate(head) if h.startswith("giá vốn")), None)
            if cost is None:
                continue
            col = {name: next((j for j, h in enumerate(head) if h.startswith(name)), None)
                   for name in ("hạng mục", "hãng", "model")}
            for r in t.rows[i + 1:]:
                nums = compare.numbers(r[cost])
                if not nums or nums[0] <= 0:
                    continue
                out.append({"cost": nums[0], **{k: (r[j].strip() if j is not None else "") for k, j in col.items()}})
            break
    return out


def _fill(cfg: dict, item: dict) -> dict:
    """Giá của một mục trong bảng tính lãi (hệ số vận chuyển tính trên cả bảng; theo phương án thì tính lại)."""
    k = vtd.factor(cfg, [(x["exw"], x["qty"], x["imported"]) for x in cfg["items"] if not x["service"]])
    return {"exw": item["exw"], "imported": item["imported"], "service": item["service"],
            "price": vtd.unit_price(cfg, item["exw"], k, item["service"]), "cost": round(item["exw"] * cfg["rate"], 2)}


def apply_vtd(cfg: dict, cand: dict, vendor: str, model: str) -> bool:
    """Ghép theo ký mã hiệu; nhiều hãng cùng ký mã hiệu thì phải trùng cả hãng."""
    hits = [x for x in cfg["items"] if x["model"] and records.canon(x["model"]) == records.canon(model)]
    if len(hits) > 1:
        hits = [x for x in hits if records.canon(x["brand"]) == records.canon(vendor)]
    if not hits:
        return False
    cand.update(_fill(cfg, hits[0]), price_src="giá vốn")
    return True


def line_cost(cfg: dict, item: str) -> dict | None:
    hit = next((x for x in cfg["items"] if records.canon(x["desc"]) == records.canon(item)), None)
    return {**_fill(cfg, hit), "src": "giá vốn"} if hit else None


def _exceeds(requirement: dict, params: list[dict]) -> bool:
    for cond in requirement["conditions"]:
        got = compare.check(cond, params)
        if got["result"] != "DAT" or cond.get("op") not in ("<=", ">=") or not got["params"]:
            continue
        p = got["params"][0]
        need, have = compare.numbers(str(cond.get("value"))), compare.numbers(p["value"])
        if len(need) != 1 or len(have) != 1:
            continue
        _, n = compare._convert(need, compare._unit(cond.get("unit")), cond["param"])
        _, h = compare._convert(have, compare._unit(p["unit"]), cond["param"])
        if (abs(h[0]) < abs(n[0])) if cond["op"] == "<=" else h[0] > n[0]:
            return True
    return False


def _tactics(db: Database, project: str) -> list[dict]:
    """Đòn cạnh tranh kèm nội dung sự kiện làm căn cứ (mã F chỉ có nghĩa trong lần phân tích đó)."""
    known = analysis.notes(db, project)["facts"]
    return [{**t, "basis_text": [known[b][:300] for b in t["basis"] if b in known]} for t in analysis.tactics(db, project)]


def _rivals(db: Database, project: str) -> list[dict]:
    """Đối thủ của dự án: sự kiện, và điểm mạnh yếu nếu đã lập Hồ sơ đối thủ."""
    saved = {r["competitor"]: r for r in db.conn.execute("SELECT * FROM competitor_profiles")}
    out: dict[str, dict] = {}
    for f in facts.all_facts(db, project):
        one = out.setdefault(f["competitor"], {"name": f["competitor"], "facts": [], "strengths": [], "weaknesses": []})
        one["facts"].append(f["content"] + ("" if f["verified"] else " (chưa kiểm chứng)"))
    for name, one in out.items():
        for k in ("strengths", "weaknesses"):
            one[k] = [e["text"] for e in json.loads(saved[name][k])] if name in saved else []
    return sorted(out.values(), key=lambda x: (-len(x["facts"]), x["name"]))


def evaluation_of(cfg: dict, project: str) -> dict | None:
    """Phương pháp đánh giá theo HSMT của ĐÚNG dự án. Khai kiểu cũ (không ghi tên dự án) chỉ tính cho dự án mặc định."""
    declared = (cfg.get("plans") or {}).get("evaluation") or {}
    if "method" in declared or "weights" in declared:
        return declared if config.is_default_project(project) else None
    return next((v for k, v in declared.items() if str(k).strip().casefold() == project.strip().casefold()), None)


def snapshot(db: Database, project: str, boq_path: Path, cost_path: Path, cfg: dict) -> dict:
    pricing, plans_cfg = cfg.get("pricing") or {}, cfg.get("plans") or {}
    margin, min_margin = float(pricing.get("margin", 0.15)), float(pricing.get("min_margin", 0.08))
    doc, reqs, matrix = match_report.matrix(db, project)
    by_type: dict[str, list[dict]] = {}
    for r in reqs:
        by_type.setdefault(r["device_type"], []).append(r)
    company = vtd.load(cost_path)                   # bảng tính lãi của công ty; không phải thì đọc cột "Giá vốn"
    costs = [] if company else read_costs(cost_path)
    market = [p for p in records.evaluate(db.unit_prices(project), fx.rates(db)) if p["status"] == "DUNG_DUOC"]
    rivals = {records.canon(f["content"]) for f in facts.all_facts(db, project) if f["kind"] == "hãng thiết bị"}

    def price_of(vendor: str, model: str):
        same = lambda a, b: records.canon(a or "") == records.canon(b or "")
        hit = next((c for c in costs if c["model"] and same(c["model"], model) and same(c["hãng"], vendor)), None)
        if hit:
            return round(hit["cost"] / (1 - margin), 2), hit["cost"], "giá vốn"
        known = [p["compare_price"] for p in market if same(p["vendor"], vendor) and same(p["model"], model)]
        if known:
            return sorted(known)[len(known) // 2], None, "giá tham khảo thị trường"
        return None, None, ""

    models: dict[tuple, list] = {}
    for p in equipment.find(db):
        if p["vendor"] and p["model"] and p["device_type"] in EQUIPMENT:
            models.setdefault((p["device_type"], p["vendor"], p["model"], p["version"] or ""), []).append(p)
    candidates: dict[str, list] = {}
    checked: dict[tuple, dict] = {}
    settled = reviews.load(db, project)
    for (dtype, vendor, model, version), params in models.items():
        cid = reviews.model_id(vendor, model, version)
        results, evidence, reviewed, exceed = {}, [], [], 0
        for r in by_type.get(dtype, []):
            got = reviews.judge(r, params, cid, settled)
            res = got["result"]
            if res in ("DAT", "CO_DIEU_KIEN"):                  # judge đã đòi trang datasheet hoặc người duyệt
                evidence.append(r["code"])
                reviewed += [r["code"]] if got["review"] else []
                exceed += 0 if got["review"] else _exceeds(r, params)
            results[r["code"]] = res
        price, cost, src = price_of(vendor, model)
        checked[(dtype, cid)] = results
        got = list(results.values())
        candidates.setdefault(dtype, []).append(
            {"id": cid, "vendor": vendor, "model": model, "fail": got.count("KHONG_DAT"),
             "unclear": got.count("CHUA_RO") if got else 0, "passed": len(got) - got.count("KHONG_DAT") - got.count("CHUA_RO"),
             "evidence": evidence, "reviewed": reviewed, "exceed": exceed, "beats": 0, "price": price, "cost": cost, "price_src": src,
             "unclear_reqs": [c for c, x in results.items() if x == "CHUA_RO"]})
        if company:
            apply_vtd(company, candidates[dtype][-1], vendor, model)
    for dtype, cs in candidates.items():          # hơn đối thủ: yêu cầu mình đạt, model của hãng đối thủ không đạt
        rival = [c for c in cs if any(records.canon(c["vendor"]) in x for x in rivals)]
        for c in cs:
            c["beats"] = sum(1 for code in c["evidence"]
                             if any(r is not c and checked[(dtype, r["id"])].get(code) == "KHONG_DAT" for r in rival))

    has_boq = bool(boq_path) and Path(boq_path).is_file()
    if has_boq:
        line_list = lines(read_boq_rows(boq_path))
    else:                                  # không có bảng kê: mỗi loại thiết bị trong yêu cầu là một hạng mục, 1 bộ
        line_list = [{"key": t, "item": t, "unit": "bộ", "qty": 1.0, "device_type": t}
                     for t in sorted(by_type) if t in EQUIPMENT]
    line_price = {}
    for ln in line_list:
        if company:
            if found := line_cost(company, ln["item"]):
                line_price[ln["key"]] = found
            continue
        hit = next((c for c in costs if c["hạng mục"] and records.canon(c["hạng mục"]) == records.canon(ln["item"])), None)
        if hit:
            line_price[ln["key"]] = {"price": round(hit["cost"] / (1 - margin), 2), "cost": hit["cost"], "src": "giá vốn"}
    warnings = []
    if not has_boq:
        warnings.append("Không có bảng kê khối lượng: mỗi loại thiết bị tính 1 bộ, tổng giá chỉ để so sánh các "
                        "phương án với nhau, không dùng làm giá chào.")
    if doc is None:
        warnings.append("Chưa đọc BCNCKT/HSMT (vào tab Thiết bị & tiêu chuẩn, mục Đối chiếu): không xét được đạt kỹ thuật.")
    if not candidates:
        warnings.append("Kho thiết bị chưa có model nào khớp loại thiết bị của bảng kê.")
    if not costs and not company:
        warnings.append(f"Chưa có giá vốn ({Path(cost_path).name}): không tính được giá bán và lợi nhuận.")
    tactics = _tactics(db, project)
    if not tactics:
        warnings.append("Chưa phân tích đối thủ (tab Thiết bị & tiêu chuẩn, mục Đối thủ).")
    mode = doc["role"] if doc else "BCNCKT"
    return {"lines": line_list, "reqs": {t: [r["code"] for r in rs] for t, rs in by_type.items()},
            "req_text": {r["code"]: r["requirement"] for r in reqs}, "candidates": candidates,
            "line_price": line_price, "tactics": tactics, "rivals": _rivals(db, project), "mode": mode,
            "banner": match_report.banner(doc) if doc else match_report.DRAFT, "warnings": warnings,
            "margin": margin, "min_margin": min_margin, "weights": {**WEIGHTS, **(plans_cfg.get("weights") or {})},
            "evaluation": evaluation_of(cfg, project) if mode == "HSMT" else None, "vtd": company}
