"""Lập phương án, chấm điểm và chọn baseline. Thuần Python, chạy lại cùng dữ liệu cho cùng kết quả."""
from __future__ import annotations

from kaiwos.plans import vtd

WEIGHTS = {"gia": 45, "bang_chung": 25, "loi_the": 20, "rui_ro": 10}
NAMES = {"gia": "Giá", "bang_chung": "Độ chắc của bằng chứng", "loi_the": "Lợi thế kỹ thuật và cạnh tranh",
         "rui_ro": "Rủi ro thực hiện"}
RISK_ANCHORS = ("Rủi ro thực hiện: 100 điểm, trừ 40 × tỷ lệ hạng mục thiết bị chưa chọn được model, trừ 30 × tỷ lệ yêu "
                "cầu còn chưa rõ, trừ 10 nếu dùng từ 4 hãng trở lên (tích hợp), trừ 10 nếu phải liên danh.")
ADVANTAGE_ANCHORS = ("Lợi thế: số điểm vượt yêu cầu hoặc hơn đối thủ có trang datasheet; 100 điểm là mức cao nhất trong "
                     "các phương án khảo sát.")
EQUIPMENT = {"cảm biến gió", "nhiệt độ - độ ẩm", "khí áp", "lượng mưa", "tầm nhìn/RVR", "ánh sáng nền",
             "present weather", "ceilometer", "phát hiện giông sét", "bộ thu thập dữ liệu"}


def survey_size(n: int) -> int:
    return max(1, round(0.4 * n))


def signature(p: dict) -> tuple:
    return (tuple(sorted((k, v or "") for k, v in p["config"].items())), tuple(sorted(p["tactics"])),
            p["participation"])


def _order(kind: str, c: dict) -> tuple:
    price = c["price"] if c["price"] is not None else float("inf")
    return {"ky_thuat": (c["unclear"], -c["passed"], -c["exceed"], price),
            "chi_phi": (price, c["unclear"], -c["passed"]),
            "canh_tranh": (-c["beats"], c["unclear"], -c["exceed"], price),
            "rui_ro": (c["unclear"], -len(c["evidence"]), price)}[kind] + (c["id"],)


def _types(snap: dict) -> list[str]:
    return sorted({ln["device_type"] for ln in snap["lines"] if ln["device_type"] in EQUIPMENT})


def _usable(snap: dict, dtype: str) -> list[dict]:
    """Model có yêu cầu không đạt thì không bao giờ được chọn: giá rẻ không bù được."""
    return [c for c in snap["candidates"].get(dtype, []) if not c["fail"]]


def _pick(snap: dict, choose) -> dict:
    best = {t: choose(t, _usable(snap, t)) if _usable(snap, t) else None for t in _types(snap)}
    return {ln["key"]: (best[ln["device_type"]]["id"] if best.get(ln["device_type"]) else None)
            for ln in snap["lines"] if ln["device_type"] in EQUIPMENT}


def _by(kind: str):
    return lambda t, cs: min(cs, key=lambda c: _order(kind, c))


def _one_vendor(vendor: str):
    return lambda t, cs: min(cs, key=lambda c: (c["vendor"] != vendor,) + _order("ky_thuat", c))


def _tactics(snap: dict, *groups: str) -> list[int]:
    return [i for i, t in enumerate(snap["tactics"]) if t["usable"] and t["grp"] in groups]


def build_plans(snap: dict, n: int) -> tuple[list[dict], str]:
    """4 hướng khảo sát rồi các biến thể. Phương án trùng cấu hình lẫn cách cạnh tranh thì bỏ, không nhân bản."""
    plans: list[dict] = []

    def add(name, direction, config, tactics, participation="Độc lập"):
        p = {"name": name, "direction": direction, "config": config, "tactics": tactics, "participation": participation}
        if len(plans) < n and signature(p) not in {signature(x) for x in plans}:
            p["code"] = f"PA{len(plans) + 1:02d}"
            plans.append(p)

    add("Kỹ thuật cao nhất", "khảo sát", _pick(snap, _by("ky_thuat")), _tactics(snap, "Làm nổi điểm mạnh"))
    add("Chi phí thấp nhất", "khảo sát", _pick(snap, _by("chi_phi")), _tactics(snap, "Giá"))
    add("Lợi thế cạnh tranh", "khảo sát", _pick(snap, _by("canh_tranh")),
        _tactics(snap, "Đánh vào điểm yếu đối thủ", "Cấu hình"))
    add("Rủi ro thấp nhất", "khảo sát", _pick(snap, _by("rui_ro")), _tactics(snap, "Dịch vụ"))

    vendors = sorted({c["vendor"] for t in _types(snap) for c in _usable(snap, t)},
                     key=lambda v: (-sum(any(c["vendor"] == v for c in _usable(snap, t)) for t in _types(snap)), v))
    for v in vendors[:2]:
        add(f"Ưu tiên một hãng: {v}", "biến thể", _pick(snap, _one_vendor(v)),
            _tactics(snap, "Dịch vụ", "Làm nổi điểm mạnh"))
    strength_price = lambda: _tactics(snap, "Làm nổi điểm mạnh", "Giá")
    add("Kỹ thuật cao, chào giá cạnh tranh", "biến thể", _pick(snap, _by("ky_thuat")), strength_price())
    add("Chi phí thấp kèm dịch vụ", "biến thể", _pick(snap, _by("chi_phi")), _tactics(snap, "Giá", "Dịch vụ"))
    jv = _tactics(snap, "Liên danh, thầu phụ")
    if jv:
        add("Liên danh bù năng lực", "biến thể", _pick(snap, _by("ky_thuat")), jv, "Liên danh")
    add("Chủ động làm rõ HSMT", "biến thể", _pick(snap, _by("rui_ro")),
        _tactics(snap, "Góp ý, làm rõ HSMT", "Sau mở thầu"))
    add("Tổng hợp mọi đòn dùng được", "biến thể", _pick(snap, _by("canh_tranh")),
        [i for i, t in enumerate(snap["tactics"]) if t["usable"]])
    why = ""
    if len(plans) < n:
        why = (f"Chỉ lập được {len(plans)}/{n} phương án khác nhau thật: kho thiết bị có "
               f"{sum(len(_usable(snap, t)) for t in _types(snap))} model dùng được và "
               f"{sum(t['usable'] for t in snap['tactics'])} đòn cạnh tranh có căn cứ.")
    return plans, why


def sources(snap: dict, plan: dict) -> dict[str, dict]:
    """Nguồn giá của từng hạng mục trong phương án: model đã chọn, hoặc giá theo tên hạng mục."""
    cands = {c["id"]: c for cs in snap["candidates"].values() for c in cs}
    out = {}
    for ln in snap["lines"]:
        chosen = cands.get(plan["config"].get(ln["key"])) if ln["device_type"] in EQUIPMENT else \
            snap["line_price"].get(ln["key"])
        if chosen:
            out[ln["key"]] = chosen
    return out


def unit_prices(snap: dict, plan: dict) -> dict[str, float]:
    """Đơn giá chào theo phương án. Theo bảng tính lãi thì hệ số vận chuyển phụ thuộc đúng rổ hàng đã chọn."""
    src = sources(snap, plan)
    out = {k: v["price"] for k, v in src.items() if v.get("price") is not None}
    cfg = snap.get("vtd")
    if cfg:
        priced = [(ln, src[ln["key"]]) for ln in snap["lines"] if src.get(ln["key"], {}).get("exw") is not None]
        k = vtd.factor(cfg, [(s["exw"], ln["qty"], s["imported"]) for ln, s in priced if not s["service"]])
        out.update({ln["key"]: vtd.unit_price(cfg, s["exw"], k, s["service"]) for ln, s in priced})
    return out


def measure(snap: dict, plan: dict) -> dict:
    cands = {c["id"]: c for cs in snap["candidates"].values() for c in cs}
    unit = unit_prices(snap, plan)
    prices, chosen, failed, missing_model = {}, [], 0, []
    for ln in snap["lines"]:
        if ln["device_type"] in EQUIPMENT:
            c = cands.get(plan["config"].get(ln["key"]))
            if c is None:
                missing_model.append(ln["key"])
                continue
            chosen.append((ln, c))
            failed += c["fail"]
        if ln["key"] in unit:
            prices[ln["key"]] = unit[ln["key"]] * ln["qty"]
    used = {c["id"]: (ln["device_type"], c) for ln, c in chosen}
    types = _types(snap)
    total_reqs = sum(len(snap["reqs"].get(t, [])) for t in types)
    proven = sum(len(c["evidence"]) for _, c in used.values())
    unclear = sum(c["unclear"] for _, c in used.values()) + sum(
        len(snap["reqs"].get(t, [])) for t in types if t not in {d for d, _ in used.values()})
    equip = sum(ln["device_type"] in EQUIPMENT for ln in snap["lines"])
    risk = 100 - 40 * (len(missing_model) / equip if equip else 0) - 30 * (unclear / total_reqs if total_reqs else 0)
    risk -= 10 * (len({c["vendor"] for _, c in used.values()}) >= 4) + 10 * (plan["participation"] == "Liên danh")
    reasons = []
    if failed:
        reasons.append(f"{failed} yêu cầu bắt buộc không đạt")
    if missing_model:
        reasons.append(f"{len(missing_model)} hạng mục thiết bị chưa chọn được model")
    if unclear:
        reasons.append(f"{unclear} yêu cầu còn chưa rõ")
    no_price = [ln["key"] for ln in snap["lines"] if ln["key"] not in prices]
    if no_price:
        reasons.append(f"{len(no_price)} hạng mục chưa có giá")
    if not total_reqs:
        reasons.append("Chưa có yêu cầu kỹ thuật để xét đạt")
    return {"prices": prices, "no_price": no_price, "total": round(sum(prices.values()), 2),
            "evidence": 100 * proven / total_reqs if total_reqs and used else None,
            "advantage_raw": sum(c["exceed"] + c["beats"] for _, c in used.values()) if used else None,
            "risk": max(0.0, risk) if equip and used else None, "failed": failed, "reasons": reasons}


def _total(scores: dict, weights: dict) -> float:
    """Tiêu chí chưa chấm được tính 0, không bù điểm trung bình."""
    return round(sum(weights[k] * (scores[k] or 0) for k in weights) / sum(weights.values()), 2)


def select(entries: list[tuple], k: int) -> tuple[str | None, list[dict]]:
    """entries: (mã, hạng: 2 hợp lệ / 1 tạm tính / 0 không hợp lệ, điểm). Bằng điểm thì giữ baseline cũ."""
    def key(e):
        return (e[1], e[2])

    valid = [e for e in entries[:k] if e[1] and e[2] is not None]       # chưa chấm điểm thì không làm baseline
    base = max(valid, key=key) if valid else None       # max giữ phần tử đầu khi bằng nhau
    log = []
    for e in entries[k:]:
        replaced = bool(e[1]) and e[2] is not None and (base is None or key(e) > key(base))
        log.append({"before": base[0] if base else None, "before_score": base[2] if base else None, "new": e[0],
                    "new_score": e[2], "replaced": replaced})
        if replaced:
            base = e
    return (base[0] if base else None), log


def _winner(results: list[dict], weights: dict) -> str | None:
    ranked = [r for r in results if r["tier"] and r["scores"]["scored"]]
    return max(ranked, key=lambda r: (r["tier"], _total(r["scores"], weights)))["code"] if ranked else None


def _shift(weights: dict, key: str, delta: int) -> dict:
    new = max(0, weights[key] + delta)
    rest = sum(v for k, v in weights.items() if k != key)
    total = sum(weights.values())
    if not rest:                                   # chỉ có một tiêu chí: không còn gì để bù trừ
        return dict(weights)
    return {k: new if k == key else v * (total - new) / rest for k, v in weights.items()}


def evaluate(snap: dict, plans: list[dict]) -> dict:
    k = survey_size(len(plans))
    measured = [measure(snap, p) for p in plans]
    survey = measured[:min(4, len(measured))]
    k = min(k if len(plans) < 10 else 4, len(plans))
    all_keys = [ln["key"] for ln in snap["lines"]]
    basket = [x for x in all_keys if all(x in m["prices"] for m in survey)]       # chốt một lần
    totals = [sum(m["prices"][x] for x in basket) for m in survey if basket]
    g_ref = min(totals) if totals else None
    top_adv = max((m["advantage_raw"] or 0 for m in survey), default=0)
    default_scale = snap["mode"] != "HSMT"
    method = snap.get("evaluation")
    weights = dict(snap["weights"])
    if method and method.get("method") == "gia_thap_nhat":
        weights = {"gia": 100, "bang_chung": 0, "loi_the": 0, "rui_ro": 0}
    elif method and method.get("weights"):
        weights = {k_: method["weights"].get(k_, 0) for k_ in WEIGHTS}

    results = []
    for p, m in zip(plans, measured):
        comparable = g_ref and all(x in m["prices"] for x in basket)
        price = 100 * g_ref / sum(m["prices"][x] for x in basket) if comparable else None
        scores = {"gia": round(price, 2) if price is not None else None,
                  "bang_chung": round(m["evidence"], 2) if m["evidence"] is not None else None,
                  "loi_the": round(min(100.0, 100 * (m["advantage_raw"] or 0) / top_adv), 2) if top_adv else None,
                  "rui_ro": round(m["risk"], 2) if m["risk"] is not None else None}
        usable_scale = default_scale or bool(method)
        scores["scored"] = usable_scale and any(v is not None for v in scores.values())
        scores["total"] = _total(scores, weights) if scores["scored"] else None
        unscored = [NAMES[x] for x in WEIGHTS if weights[x] and scores[x] is None]
        reasons = list(m["reasons"])
        if unscored:
            reasons.append("Chưa chấm: " + ", ".join(unscored))
        if not usable_scale:
            reasons.append("Đã có HSMT: cần khai báo phương pháp đánh giá theo HSMT (kèm trang) trong settings.yaml")
        tier = 0 if m["failed"] else 2 if not reasons else 1
        results.append({"code": p["code"], "tier": tier, "scores": scores, "total": m["total"],
                        "no_price": m["no_price"], "reasons": reasons, "comparable": bool(comparable)})

    best, log = select([(r["code"], r["tier"], r["scores"]["total"]) for r in results], k)
    sensitivity = []
    fixed = bool(method) and method.get("method") == "gia_thap_nhat"      # HSMT đã chốt cách chấm: không thử đổi
    for key in () if fixed else WEIGHTS:
        for delta in (10, -10):
            w = _winner(results, _shift(weights, key, delta)) if best else None
            sensitivity.append({"criterion": NAMES[key], "delta": delta, "winner": w, "changed": w != _winner(results, weights)})
    price_rank = sorted((r for r in results if r["tier"] and r["comparable"]),
                        key=lambda r: (-r["tier"], r["total"]))
    needed = sorted({x for r in results for x in r["no_price"]})
    return {"results": results, "best": best, "log": log, "k": k, "basket": basket, "g_ref": g_ref,
            "weights": weights, "sensitivity": sensitivity, "price_rank": price_rank, "quotes_needed": needed,
            "provisional": not any(r["tier"] == 2 for r in results)}
