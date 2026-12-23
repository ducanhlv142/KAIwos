"""File ra của B3: so sánh phương án, hồ sơ phương án, giá cho Sales, nháp yêu cầu báo giá, báo cáo giá."""
from __future__ import annotations

import re
from pathlib import Path

import docx
from docx.shared import Pt

import openpyxl

from kaiwos.plans import vtd
from kaiwos.plans.engine import ADVANTAGE_ANCHORS, EQUIPMENT, NAMES, RISK_ANCHORS, WEIGHTS, sources, unit_prices
from kaiwos.writers import Col, Meta, SheetSpec, write_docx, write_xlsx

_VERSION = "phuong_an v2"
_NOT_CHOSEN = {True: "", False: " (chưa phải phương án được chọn, chỉ để xem số)"}
_TIER = {2: "Hợp lệ", 1: "Tạm tính", 0: "Không hợp lệ"}


def _money(v) -> str:
    return "chưa có" if v is None else f"{v:,.0f}".replace(",", ".") + "\u00a0₫"


def _cands(snap: dict) -> dict:
    return {c["id"]: c for cs in snap["candidates"].values() for c in cs}


def _proof(c: dict, total: int) -> str:
    by_person = len(c.get("reviewed") or [])
    return (f"{len(c['evidence']) - by_person}/{total} yêu cầu có trang datasheet"
            + (f", {by_person} do người duyệt" if by_person else ""))


def _config_rows(snap: dict, plan: dict) -> list[dict]:
    cands, out = _cands(snap), []
    unit, src = unit_prices(snap, plan), sources(snap, plan)
    for ln in snap["lines"]:
        c = cands.get(plan["config"].get(ln["key"])) if ln["device_type"] in EQUIPMENT else None
        lp = snap["line_price"].get(ln["key"]) or {}
        price, cost = (c["price"], c["cost"]) if c else (lp.get("price"), lp.get("cost"))
        if ln["device_type"] not in EQUIPMENT:
            price, cost = lp.get("price"), lp.get("cost")
        proof = _proof(c, len(snap["reqs"].get(ln["device_type"], []))) if c else ""
        price = unit.get(ln["key"])
        basis = src.get(ln["key"]) or {}
        out.append({"exw": basis.get("exw"), "imported": basis.get("imported"), "service": basis.get("service"),
                    "key": ln["key"], "item": ln["item"], "unit": ln["unit"], "qty": ln["qty"],
                    "vendor": c["vendor"] if c else "", "model": c["model"] if c else
                    ("(chưa chọn được)" if ln["device_type"] in EQUIPMENT else ""), "proof": proof, "price": price,
                    "cost": cost, "src": c["price_src"] if c else lp.get("src", ""), "device_type": ln["device_type"]})
    return out


def _tactic_lines(snap: dict, plan: dict) -> list[str]:
    return [f"{snap['tactics'][i]['grp']}: {snap['tactics'][i]['title']} (đối thủ: {snap['tactics'][i]['competitor']})"
            for i in plan["tactics"]] or ["Chưa có đòn nào có căn cứ cho phương án này"]


def _rival_table(narrative: dict) -> list[tuple]:
    rows = [[str(x.get(k) or "chưa rõ") for k in ("competitor", "their_strength", "their_weakness", "our_answer")]
            for x in narrative.get("rivals") or [] if isinstance(x, dict) and x.get("competitor")]
    return [("p", "Theo từng đối thủ (nội bộ, không đưa vào hồ sơ nộp; do AI viết, cần rà soát):"),
            ("table", ["Đối thủ", "Họ mạnh ở", "Họ yếu ở", "Hồ sơ của ta làm nổi"], rows)] if rows else []


def _writing(snap: dict, plan: dict, narrative: dict) -> list[str]:
    n = narrative.get(plan["code"], {})
    proofs = sum(bool(r["proof"]) for r in _config_rows(snap, plan))
    return [f"Tư cách dự thầu: {plan['participation']}",
            f"Trọng tâm: {n.get('focus') or plan['name']}",
            f"Bố cục: {n.get('outline') or 'Tư cách và năng lực; giải pháp kỹ thuật và bảng đáp ứng; tiến độ, bảo hành, đào tạo; giá'}",
            f"Bằng chứng cần nộp: datasheet có số trang cho {proofs} hạng mục đã chọn model; hồ sơ năng lực; "
            + ("thoả thuận liên danh" if plan["participation"] == "Liên danh" else "giấy phép, hỗ trợ của hãng")]


def _why(res: dict, code: str) -> str:
    r = next(x for x in res["results"] if x["code"] == code)
    if code == res["best"]:
        return "Được chọn: điểm cao nhất theo cách so lần lượt, giữ baseline khi bằng điểm."
    return "Không được chọn: " + ("; ".join(r["reasons"]) or "điểm không cao hơn baseline")


def _shift_text(res: dict, changed: list[str]) -> str:
    if not res["best"]:
        return "Chưa thử: chưa có phương án thắng"
    if not res["sensitivity"]:
        return "Không áp dụng: HSMT đánh giá theo giá thấp nhất"
    return "Phương án thắng đổi khi: " + ", ".join(changed) if changed else "Không đổi phương án thắng"


def _summary(snap: dict, plans: list[dict], res: dict, why_fewer: str) -> list[tuple[str, str]]:
    best = next((p for p in plans if p["code"] == res["best"]), None)
    r = next((x for x in res["results"] if x["code"] == res["best"]), None)
    label = "Baseline tạm (chưa kết luận được)" if res["provisional"] else "Phương án nên chọn"
    changed = [f"{s['criterion']} {s['delta']:+d}" for s in res["sensitivity"] if s["changed"]]
    unscored = not any(x["scores"]["scored"] for x in res["results"])
    none = ("Chưa chọn được: chưa khai phương pháp đánh giá theo HSMT" if unscored and snap["mode"] == "HSMT" else
            "Chưa chọn được: chưa đủ dữ liệu để chấm điểm" if unscored else "Không phương án nào hợp lệ")
    out = [("Căn cứ", snap["banner"]), (label, f"{best['code']} – {best['name']}" if best else none),
           ("Điểm / giá", f"{r['scores']['total']} điểm; {_money(r['total'])}" if r else "chưa có"),
           ("Số phương án", f"{len(plans)} (khảo sát {res['k']}, phát triển từ baseline {len(res['log'])})"),
           ("Đổi trọng số ±10", _shift_text(res, changed)),
           ("Báo giá cần xin trước", f"{len(res['quotes_needed'])} hạng mục"),
           ("Độ tin cậy", "Thấp: còn thiếu dữ liệu" if res["provisional"] else "Trung bình: cần người rà soát")]
    if why_fewer:
        out.append(("Vì sao ít hơn", why_fewer))
    return out + [("Cần bổ sung", w) for w in snap["warnings"]]


def _comparison(path: Path, project: str, snap, plans, res, why_fewer) -> Path:
    by = {r["code"]: r for r in res["results"]}
    rows = [{**p, "parent": p.get("parent") or "", "change": p.get("change") or "", **{k: by[p["code"]]["scores"][k] if by[p["code"]]["scores"][k] is not None else "chưa chấm"
                     for k in WEIGHTS}, "total_score": by[p["code"]]["scores"]["total"], "money": by[p["code"]]["total"],
             "tier": _TIER[by[p["code"]]["tier"]], "why": "; ".join(by[p["code"]]["reasons"]),
             "tactics_n": len(p["tactics"])} for p in plans]
    sheets = [
        SheetSpec("Tom_tat", [Col("Mục", "k", width=34), Col("Kết quả", "v", width=100)],
                  [{"k": k, "v": v} for k, v in _summary(snap, plans, res, why_fewer)], title=snap["banner"]),
        SheetSpec("Diem", [Col("Mã", "code", width=7), Col("Phương án", "name", width=32), Col("Phát triển từ", "parent", width=12),
                           Col("Thay đổi", "change", width=46), Col("Loại", "tier", width=13),
                           *[Col(f"{NAMES[k]} ({res['weights'][k]:g})", k, width=18) for k in WEIGHTS],
                           Col("Điểm tổng", "total_score", "num", 11), Col("Giá các mục đã có (₫)", "money", "vnd", 20),
                           Col("Số đòn", "tactics_n", "int", 8), Col("Tư cách", "participation", width=12),
                           Col("Còn thiếu / lý do", "why", width=70)], rows, title="Điểm từng phương án",
                  note=f"{ADVANTAGE_ANCHORS} {RISK_ANCHORS}"),
        SheetSpec("Nhat_ky", [Col("Baseline trước", "before", width=15), Col("Điểm trước", "before_score", "num", 12),
                              Col("Phương án mới", "new", width=15), Col("Điểm mới", "new_score", "num", 12),
                              Col("Quyết định", "decision", width=40)],
                  [{**x, "decision": "Đổi baseline" if x["replaced"] else "Giữ baseline cũ"} for x in res["log"]],
                  title="Nhật ký so sánh"),
        SheetSpec("Do_nhay", [Col("Tiêu chí", "criterion", width=34), Col("Đổi trọng số", "delta", "int", 14),
                              Col("Phương án thắng", "winner", width=18), Col("Có đổi không", "yn", width=14)],
                  [{**s, "yn": "Có" if s["changed"] else "Không"} for s in res["sensitivity"]], title="Độ nhạy trọng số"),
        SheetSpec("Chi_theo_gia", [Col("Hạng", "i", "int", 7), Col("Mã", "code", width=8),
                                   Col("Giá (₫)", "total", "vnd", 20), Col("Loại", "tier", width=14)],
                  [{"i": i, "code": r["code"], "total": r["total"], "tier": _TIER[r["tier"]]}
                   for i, r in enumerate(res["price_rank"], 1)], title="Xếp hạng chỉ theo giá")]
    return write_xlsx(path, sheets, Meta(project=project, prompt_version=_VERSION))


def _dossier(path: Path, project: str, snap, plans, res, why_fewer, narrative) -> Path:
    blocks = [("p", snap["banner"]), ("h", 1, "Kết luận"),
              ("ul", [f"{k}: {v}" for k, v in _summary(snap, plans, res, why_fewer)[1:]])]
    ordered = sorted(plans, key=lambda p: p["code"] != res["best"])
    for p in ordered:
        r = next(x for x in res["results"] if x["code"] == p["code"])
        n = narrative.get(p["code"], {})
        rows = _config_rows(snap, p)
        priced = [x for x in rows if x["price"] is not None]
        blocks += [("pagebreak",), ("h", 1, f"{p['code']} – {p['name']}"),
                   ("p", f"{_TIER[r['tier']]}. {_why(res, p['code'])}"),
                   *([("p", (f"Phát triển từ {p['parent']}. " if p.get("parent") else "") + p["change"])] if p.get("change") else []),
                   ("h", 2, "1. Cấu hình thiết bị"),
                   ("table", ["Hạng mục", "SL", "Hãng", "Model", "Bằng chứng"],
                    [[x["item"][:90], f"{x['qty']:g}", x["vendor"], x["model"], x["proof"]] for x in rows]),
                   ("h", 2, "2. Giá chào"),
                   ("p", f"Tổng các hạng mục đã có giá: {_money(sum(x['price'] * x['qty'] for x in priced))} "
                         f"({len(priced)}/{len(rows)} hạng mục). "
                         + ("" if len(priced) == len(rows) else "Chưa phải giá chào đầy đủ.")),
                   ("h", 2, "3. Cách cạnh tranh"), ("ul", _tactic_lines(snap, p)), *_rival_table(n),
                   ("h", 2, "4. Cách viết hồ sơ"), ("ul", _writing(snap, p, narrative)),
                   ("h", 2, "Ưu và nhược điểm"),
                   ("ul", [f"Ưu: {n.get('pros') or 'chưa đánh giá'}",
                           f"Nhược: {n.get('cons') or '; '.join(r['reasons']) or 'chưa đánh giá'}"])]
    return write_docx(path, "Hồ sơ các phương án dự thầu", Meta(project=project, prompt_version=_VERSION), blocks)


def _sales(path: Path, project: str, snap, plan, chosen: bool = True) -> Path:
    rows = _config_rows(snap, plan)
    if snap.get("vtd"):
        return _sales_company(path, project, snap, plan, rows, chosen)
    for r in rows:
        r["note"] = ("Không được cắt: có yêu cầu kỹ thuật bắt buộc" if snap["reqs"].get(r["device_type"])
                     else "Có thể xem xét giảm nếu HSMT không yêu cầu")
    full = all(r["cost"] is not None for r in rows)
    cols = [Col("Hạng mục", "item", width=55), Col("ĐVT", "unit", width=7), Col("Số lượng", "qty", "num", 9),
            Col("Hãng", "vendor", width=16), Col("Model", "model", width=18), Col("Giá vốn (₫)", "cost", "vnd", 17),
            Col("Biên lợi nhuận", "margin", "pct", 13),
            Col("Giá chào đề xuất (₫)", "sell", "vnd", 19, formula='=IF(ISNUMBER({cost}),{cost}/(1-{margin}),"")'),
            Col("Giá sàn thương lượng (₫)", "floor", "vnd", 19,
                formula='=IF(ISNUMBER({cost}),{cost}/(1-%s),"")' % snap["min_margin"]),
            Col("Thành tiền chào (₫)", "amount", "vnd", 19, formula='=IF(ISNUMBER({sell}),{sell}*{qty},"")', total=True),
            Col("Giảm được không", "note", width=44)]
    info = [("Căn cứ", snap["banner"]), ("Phương án", f"{plan['code']} – {plan['name']}" + _NOT_CHOSEN[bool(chosen)]),
            ("Hạng mục có giá vốn", f"{sum(r['cost'] is not None for r in rows)}/{len(rows)}"),
            ("Lợi nhuận", f"Biên đề xuất {snap['margin']:.0%}, sàn {snap['min_margin']:.0%}" if full else
             "Chưa tính: còn thiếu giá vốn, dòng tổng chỉ là tạm tính")]
    return write_xlsx(path, [
        SheetSpec("Tom_tat", [Col("Mục", "k", width=30), Col("Kết quả", "v", width=80)],
                  [{"k": k, "v": v} for k, v in info], title="Giá cho Sales – nội bộ"),
        SheetSpec("Gia_ban", cols, [{**r, "margin": snap["margin"]} for r in rows],
                  title="Giá bán = giá vốn / (1 − biên lợi nhuận)",
                  total_label="TỔNG CỘNG" if full else "TỔNG TẠM TÍNH")], Meta(project=project, prompt_version=_VERSION))


def _sales_company(path: Path, project: str, snap, plan, rows: list[dict], chosen: bool = True) -> Path:
    """Giá cho Sales theo đúng bảng tính lãi của công ty: sheet Cal và P&L, công thức sống."""
    cfg = snap["vtd"]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Tom_tat"
    missing = sum(r["exw"] is None for r in rows)
    info = [("Tài liệu nội bộ.", ""), ("Dự án", project), ("Căn cứ", snap["banner"]),
            ("Phương án", f"{plan['code']} – {plan['name']}" + _NOT_CHOSEN[bool(chosen)]), ("Cách tính", f"Theo bảng tính lãi {cfg['file']}"),
            ("Hạng mục chưa có giá vốn", f"{missing}/{len(rows)}" + (" – tổng chỉ là tạm tính" if missing else "")),
            ("Cần nhập cho gói này", "; ".join(cfg["pnl"]["fixed"]) or "không có"),
            ("Lưu ý", "Tỷ lệ chi phí lấy từ hợp đồng mẫu: người làm giá kiểm lại cho gói này")]
    for r, (k, v) in enumerate(info, 1):
        ws.cell(r, 1, k).font = openpyxl.styles.Font(bold=True)
        ws.cell(r, 2, v)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 30, 100
    vtd.write_sheets(wb, cfg, rows, f"{project} – {plan['code']}")
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def _rfq(folder: Path, snap, plan) -> list[Path]:
    """Mỗi hãng một file, chỉ có việc của hãng đó: không tên dự án, không giá, không giá vốn, không hãng khác."""
    cands = _cands(snap)
    by_vendor: dict[str, list] = {}
    for ln in snap["lines"]:
        c = cands.get(plan["config"].get(ln["key"]))
        if c:
            by_vendor.setdefault(c["vendor"], []).append((ln, c))
    others = {c["vendor"] for c in cands.values()}
    files = []
    for vendor, items in by_vendor.items():
        d = docx.Document()
        d.styles["Normal"].font.name, d.styles["Normal"].font.size = "Times New Roman", Pt(12)
        d.add_heading(f"Request for quotation / Yêu cầu báo giá – {vendor}", 1)
        d.add_paragraph("Kính đề nghị Quý công ty báo giá và xác nhận thông số cho các thiết bị sau.")
        t = d.add_table(rows=1, cols=4)
        t.style = "Table Grid"
        for i, h in enumerate(("Model", "Hạng mục", "Đơn vị", "Số lượng")):
            t.rows[0].cells[i].text = h
        for ln, c in items:
            cells = t.add_row().cells
            for i, v in enumerate((c["model"], ln["item"], ln["unit"], f"{ln['qty']:g}")):
                cells[i].text = v
        d.add_heading("Đề nghị ghi rõ trong báo giá", 2)
        for q in ("Phụ kiện kèm theo và phần nào tính riêng", "Phạm vi: cảm biến, bộ hay trạm hoàn chỉnh",
                  "Lắp đặt, đào tạo, bảo hành, phụ tùng: có hay không", "Loại tiền, thuế, điều kiện giao hàng, hiệu lực",
                  "Thời gian giao hàng"):
            d.add_paragraph(q, style="List Bullet")
        ask = sorted({snap["req_text"][code] for _, c in items for code in c.get("unclear_reqs", [])
                      if code in snap.get("req_text", {})})
        if ask:
            d.add_heading("Thông số cần xác nhận (kèm tài liệu)", 2)
            for q in ask:
                # nội dung yêu cầu có thể nhắc hãng khác: che tên
                for other in others - {vendor}:
                    q = re.sub(re.escape(other), "(hãng khác)", q, flags=re.I)
                d.add_paragraph(q, style="List Bullet")
        safe = re.sub(r"[^\w\-]+", "_", vendor).strip("_")
        name = "Yeu_cau_bao_gia_NSX_NHAP.docx" if len(by_vendor) == 1 else f"Yeu_cau_bao_gia_NSX_{safe}_NHAP.docx"
        folder.mkdir(parents=True, exist_ok=True)
        d.save(folder / name)
        files.append(folder / name)
    return files


def _item_table(snap: dict, base: dict, cheap: dict) -> list[tuple]:
    """Từng hạng mục: baseline chọn gì, phương án rẻ nhất chọn gì, chênh bao nhiêu."""
    rows, sums = [], [0.0, 0.0]
    for a, b in zip(_config_rows(snap, base), _config_rows(snap, cheap)):
        both = [None if x["price"] is None else x["price"] * x["qty"] for x in (a, b)]
        sums = [s + (v or 0) for s, v in zip(sums, both)]
        name = lambda x: " ".join(filter(None, (x["vendor"], x["model"]))) or "–"
        rows.append([a["item"][:80], f"{a['qty']:g} {a['unit']}", name(a), _money(both[0]), name(b), _money(both[1]),
                     _money(both[0] - both[1]) if None not in both else "chưa có"])
    rows.append(["Tổng cộng", "", "", _money(sums[0]), "", _money(sums[1]), _money(sums[0] - sums[1])])
    return [("table", ["Hạng mục", "Số lượng", f"{base['code']} (baseline)", "Thành tiền", f"{cheap['code']} (rẻ nhất)",
                       "Thành tiền", "Chênh lệch"], rows, (3.0, 1.5, 2.1, 2.5, 2.1, 2.5, 2.3))]


def _verdict(c: dict, now: dict | None) -> str:
    if now and c["id"] == now["id"]:
        return "Đang chọn" + (f"; còn {c['unclear']} yêu cầu chưa rõ" if c["unclear"] else "")
    if c["fail"]:
        return f"Loại: {c['fail']} yêu cầu không đạt, rẻ cũng không dùng"
    if c["price"] is None:
        return "Chưa có giá: cần xin báo giá mới so được"
    out = "Dùng được" if not c["unclear"] else f"Còn {c['unclear']} yêu cầu chưa rõ, phải hỏi hãng trước"
    if now and now["price"] is not None:
        gap = c["price"] - now["price"]
        out += "; bằng giá" if not gap else f"; {'đắt' if gap > 0 else 'rẻ'} hơn {_money(abs(gap))} mỗi đơn vị"
    return out


def _option_table(snap: dict, base: dict) -> list[tuple]:
    """Mọi model đã xét của từng loại thiết bị, kể cả model rẻ nhưng bị loại, để biết vì sao không chọn."""
    cands, rows = _cands(snap), []
    for dtype in sorted({ln["device_type"] for ln in snap["lines"] if ln["device_type"] in EQUIPMENT}):
        now = next((cands[v] for ln in snap["lines"] if ln["device_type"] == dtype
                    and (v := base["config"].get(ln["key"])) in cands), None)
        found = sorted(snap["candidates"].get(dtype, []), key=lambda c: (c["price"] is None, c["price"] or 0, c["id"]))
        for c in found:
            total = c["passed"] + c["unclear"] + c["fail"]
            rows.append([dtype, c["id"], _money(c["price"]), c["price_src"] or "–", f"{c['passed']}/{total}", _verdict(c, now)])
        if not found:
            rows.append([dtype, "(kho chưa có model nào)", "chưa có", "–", "–", "Cần nạp datasheet"])
    return [("table", ["Loại thiết bị", "Model", "Đơn giá", "Nguồn giá", "Đạt yêu cầu", "Nhận xét"], rows,
             (2.3, 2.7, 2.5, 1.9, 1.6, 5.0))] if rows else []


def _profit_table(snap: dict, plan: dict) -> list[tuple]:
    if snap.get("vtd"):
        return [("p", "Tính theo bảng tính lãi của công ty: xem sheet P&L trong Gia_cho_Sales.xlsx.")]
    rows, total, missing = [], [0.0, 0.0, 0.0], 0
    for x in _config_rows(snap, plan):
        if x["cost"] is None or x["price"] is None:
            missing += 1
            rows.append([x["item"][:80], "chưa có", _money(None if x["price"] is None else x["price"] * x["qty"]), "chưa tính", "chưa tính"])
            continue
        cost, sell, floor = (v * x["qty"] for v in (x["cost"], x["price"], x["cost"] / (1 - snap["min_margin"])))
        total = [a + b for a, b in zip(total, (cost, sell, floor))]
        rows.append([x["item"][:80], _money(cost), _money(sell), _money(floor), _money(sell - cost)])
    rows.append(["Tổng các mục có giá vốn", *(_money(v) for v in total), _money(total[1] - total[0])])
    note = [("p", f"{missing} hạng mục chưa có giá vốn nên chưa nằm trong tổng: đây chưa phải lợi nhuận của cả gói.")] if missing else []
    return [("table", ["Hạng mục", "Giá vốn", "Giá chào", "Giá sàn thương lượng", "Lợi nhuận gộp"], rows,
             (4.4, 2.9, 2.9, 2.9, 2.9)), *note]


def _rank_table(plans: list[dict], res: dict) -> list[tuple]:
    names = {p["code"]: p["name"] for p in plans}
    rows = [[i, r["code"], names[r["code"]], _money(r["total"]), "chưa chấm" if r["scores"]["total"] is None else
             r["scores"]["total"], _TIER[r["tier"]]] for i, r in enumerate(res["price_rank"], 1)]
    return [("table", ["Hạng", "Mã", "Phương án", "Tổng giá", "Điểm", "Loại"], rows, (1.3, 1.5, 5.8, 3.0, 1.8, 2.6))] if rows else \
        [("p", "Chưa có phương án nào đủ giá để xếp hạng.")]


def _price_report(path: Path, project: str, snap, plans, res) -> Path:
    base = next((p for p in plans if p["code"] == res["best"]), None)
    cheap = res["price_rank"][0] if res["price_rank"] else None
    by = {r["code"]: r for r in res["results"]}
    blocks = [("p", snap["banner"]), ("h", 1, "Tóm tắt")]
    lines = [f"Baseline: {base['code']} – {base['name']}, {_money(by[base['code']]['total'])}" if base else
             "Chưa có phương án nào hợp lệ để làm baseline"]
    if cheap and base:
        lost = by[base["code"]]["scores"]["loi_the"], cheap["scores"]["loi_the"]
        lines.append(f"Tối ưu về giá: {cheap['code']}, {_money(cheap['total'])}; chênh "
                     f"{_money(by[base['code']]['total'] - cheap['total'])} so với baseline. Đổi lại: điểm lợi thế "
                     f"{lost[1] if lost[1] is not None else 'chưa chấm'} so với {lost[0] if lost[0] is not None else 'chưa chấm'}, "
                     f"điểm tổng {cheap['scores']['total']} so với {by[base['code']]['scores']['total']}.")
    else:
        lines.append("Chưa xác định được tổ hợp rẻ nhất hợp lệ vì thiếu giá")
    blocks.append(("ul", lines))
    shown = base or cheap and next(p for p in plans if p["code"] == cheap["code"]) or (plans[0] if plans else None)
    if cheap and base and cheap["code"] != base["code"]:
        blocks += [("h", 1, "So từng hạng mục: baseline và phương án rẻ nhất"),
                   *_item_table(snap, base, next(p for p in plans if p["code"] == cheap["code"]))]
    elif cheap and base:
        blocks += [("h", 1, "So từng hạng mục"), ("p", "Baseline cũng là phương án rẻ nhất, không có chênh lệch.")]
    if shown:
        blocks += [("h", 1, "Các lựa chọn cho từng loại thiết bị"), *_option_table(snap, shown),
                   ("h", 1, f"Giá vốn và lợi nhuận của {shown['code']} (nội bộ)"), *_profit_table(snap, shown)]
    blocks += [("h", 1, "Xếp hạng các phương án theo giá"), *_rank_table(plans, res), ("h", 1, "Báo giá cần xin trước")]
    items = {ln["key"]: ln for ln in snap["lines"]}
    need = sorted((items[k] for k in res["quotes_needed"]), key=lambda x: (x["device_type"] not in EQUIPMENT, -x["qty"]))
    blocks.append(("table", ["Hạng mục", "Đơn vị", "Số lượng", "Loại"],
                   [[x["item"][:100], x["unit"], f"{x['qty']:g}", x["device_type"]] for x in need]) if need
                  else ("p", "Không còn hạng mục thiếu giá."))
    if base:
        cands = _cands(snap)
        used = sorted({cands[v]["vendor"] for v in base["config"].values() if v})
        blocks += [("h", 1, "Truy vết yêu cầu báo giá"),
                   ("p", f"Bản nháp gửi hãng lập từ phương án {base['code']}; chưa gửi. Hãng: {', '.join(used) or 'chưa có'}.")]
    return write_docx(path, "Báo cáo phương án giá", Meta(project=project, prompt_version=_VERSION), blocks, toc=False)


def write_all(out_dir: Path, project: str, snap: dict, plans: list[dict], res: dict, why_fewer: str,
              narrative: dict) -> list[Path]:
    dossier, price = Path(out_dir) / "Phuong_an_ho_so", Path(out_dir) / "B3_gia"
    files = [_comparison(dossier / "So_sanh_10_phuong_an.xlsx", project, snap, plans, res, why_fewer),
             _dossier(dossier / "Ho_so_10_phuong_an.docx", project, snap, plans, res, why_fewer, narrative)]
    base = next((p for p in plans if p["code"] == res["best"]), plans[0] if plans else None)
    if base:
        files.append(_sales(price / "Gia_cho_Sales.xlsx", project, snap, base, bool(res["best"])))
        for old in price.glob("Yeu_cau_bao_gia_NSX*.docx"):     # bản nháp của phương án cũ không được để lại
            old.unlink()
        files += _rfq(price, snap, base)
    files.append(_price_report(price / "Bao_cao_phuong_an_gia.docx", project, snap, plans, res))
    return files
