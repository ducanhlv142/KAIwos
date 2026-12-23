"""Lập phương án, chấm điểm và chọn baseline. Thuần Python, chạy lại cùng dữ liệu cho cùng kết quả."""
from __future__ import annotations

import itertools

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
    """Khác nhau thật là khác thiết bị hoặc khác tư cách dự thầu; chỉ khác lời viết thì vẫn là một phương án."""
    return tuple(sorted((k, v or "") for k, v in p["config"].items())), p["participation"]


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


def _tactics(snap: dict, *groups: str) -> list[int]:
    return [i for i, t in enumerate(snap["tactics"]) if t["usable"] and t["grp"] in groups]


# (tên khi đúng là nhất, tên khi phải lấy lựa chọn kế tiếp, cách xếp hạng, nhóm đòn cạnh tranh đi kèm)
SURVEY = (("Kỹ thuật cao nhất", "Kỹ thuật cao", "ky_thuat", ("Làm nổi điểm mạnh",)),
          ("Chi phí thấp nhất", "Chi phí thấp", "chi_phi", ("Giá",)),
          ("Lợi thế cạnh tranh", "Lợi thế cạnh tranh", "canh_tranh", ("Đánh vào điểm yếu đối thủ", "Cấu hình")),
          ("Rủi ro thấp nhất", "Rủi ro thấp", "rui_ro", ("Dịch vụ",)))


def _swaps(snap: dict, config: dict, depth: int = 1) -> list[tuple[str, dict]]:
    """Mọi cấu hình khác `config` ở đúng `depth` loại thiết bị: [(mô tả thay đổi, cấu hình)], thứ tự cố định."""
    kind_of = {ln["key"]: ln["device_type"] for ln in snap["lines"]}
    options = {}
    for t in _types(snap):
        now = next((config[k] for k in sorted(config) if kind_of[k] == t), None)
        options[t] = (now, [c["id"] for c in sorted(_usable(snap, t), key=lambda c: c["id"]) if c["id"] != now])
    out = []
    for chosen in itertools.combinations(options, depth):
        for ids in itertools.product(*(options[t][1] for t in chosen)):
            new = dict(zip(chosen, ids))
            text = "; ".join(f"{t}: {options[t][0] or 'chưa có'} → {i}" for t, i in new.items())
            out.append((text, {k: new.get(kind_of[k], v) for k, v in config.items()}))
    return out


def _next_choice(snap: dict, config: dict, kind: str, taken: set) -> tuple[str, dict] | None:
    """Hướng khảo sát ra trùng cấu hình đã có: lấy lựa chọn gần nhất theo chính hướng đó."""
    rank = {c["id"]: i for t in _types(snap)
            for i, c in enumerate(sorted(_usable(snap, t), key=lambda c: _order(kind, c)))}

    def loss(option):
        m = measure(snap, {"config": option[1], "participation": "Độc lập"})
        price = (len(m["no_price"]), m["total"])
        moved = max(rank[v] for k, v in option[1].items() if v != config[k])
        return price if kind == "chi_phi" else (moved, *price)

    free = [o for o in _swaps(snap, config) if signature({"config": o[1], "participation": "Độc lập"}) not in taken]
    return min(free, key=loss) if free else None


def _tactics_of_change(snap: dict, base: dict, config: dict) -> list[int]:
    """Giữ đòn của baseline, thêm nhóm đòn mà thay đổi này làm cho có lý."""
    old, new = (measure(snap, {**base, "config": c}) for c in (base["config"], config))
    groups = ["Giá"] if new["total"] < old["total"] else []
    if (new["advantage_raw"] or 0) > (old["advantage_raw"] or 0):
        groups += ["Làm nổi điểm mạnh", "Đánh vào điểm yếu đối thủ"]
    return sorted({*base["tactics"], *_tactics(snap, *groups)})


def build_plans(snap: dict, n: int) -> tuple[list[dict], str]:
    """40% đầu là khảo sát theo các hướng khác nhau, chọn baseline; mỗi phương án sau là baseline đang giữ được cải tiến
    ở chỗ có lợi nhất, tốt hơn thì thành baseline mới. Không lập hai phương án cùng thiết bị."""
    plans: list[dict] = []
    taken: set = set()

    def add(name, direction, config, tactics, participation="Độc lập", parent=None, change=""):
        p = {"name": name, "direction": direction, "config": config, "tactics": tactics, "participation": participation,
             "parent": parent, "change": change, "code": f"PA{len(plans) + 1:02d}"}
        plans.append(p)
        taken.add(signature(p))
        return p

    k = min(survey_size(n), len(SURVEY))
    for best, close, kind, groups in SURVEY[:k]:
        config = _pick(snap, _by(kind))
        same = next((p["code"] for p in plans if p["config"] == config), None)
        if same is None:
            add(best, "khảo sát", config, _tactics(snap, *groups))
        elif option := _next_choice(snap, config, kind, taken):
            add(f"{close} – lựa chọn kế tiếp", "khảo sát", option[1], _tactics(snap, *groups),
                change=f"{best} trùng cấu hình {same} nên lấy lựa chọn kế tiếp. {option[0]}")

    refs = _references(snap, plans)
    key = lambda p: (lambda r: (r["tier"], r["scores"]["total"]))(_score(snap, p, refs))
    if any(not _score(snap, p, refs)["scores"]["scored"] for p in plans):
        lack = ("chưa khai phương pháp đánh giá theo HSMT" if snap["mode"] == "HSMT" and not snap.get("evaluation")
                else "chưa đủ dữ liệu để chấm điểm")
        return plans, (f"Mới lập {len(plans)}/{n} phương án: {lack} nên chưa có baseline để phát triển tiếp.")

    base = max(plans, key=key)                               # bằng điểm thì giữ phương án trước
    joint = _tactics(snap, "Liên danh, thầu phụ")
    while len(plans) < n - bool(joint):
        free: list = []
        for depth in (1, 2, 3):                              # hết cách đổi một loại thì mới đổi hai, ba loại cùng lúc
            free = free or [o for o in _swaps(snap, base["config"], depth)
                            if signature({"config": o[1], "participation": base["participation"]}) not in taken]
        if not free:
            break
        change, config = max(free, key=lambda o: key({**base, "config": o[1]}))
        p = add(f"Cải tiến từ {base['code']}", "cải tiến", config, _tactics_of_change(snap, base, config),
                base["participation"], base["code"], change)
        base = p if key(p) > key(base) else base
    if joint and len(plans) < n:
        add(f"Liên danh trên nền {base['code']}", "cải tiến", base["config"], sorted({*base["tactics"], *joint}),
            "Liên danh", base["code"], "Giữ thiết bị, đổi tư cách dự thầu sang liên danh để bù năng lực")
    why = ""
    if len(plans) < n:
        why = (f"Chỉ lập được {len(plans)}/{n} phương án khác nhau thật: kho thiết bị mới có "
               f"{sum(len(_usable(snap, t)) for t in _types(snap))} model dùng được cho {len(_types(snap))} loại thiết bị. "
               "Nạp thêm datasheet để có thêm lựa chọn.")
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


def _references(snap: dict, survey: list[dict]) -> dict:
    """Mốc chấm điểm, chốt một lần theo các phương án khảo sát để mọi phương án sau so trên cùng thước."""
    measured = [measure(snap, p) for p in survey]
    basket = [ln["key"] for ln in snap["lines"] if all(ln["key"] in m["prices"] for m in measured)]
    totals = [sum(m["prices"][x] for x in basket) for m in measured if basket]
    method = snap.get("evaluation")
    weights = dict(snap["weights"])
    if method and method.get("method") == "gia_thap_nhat":
        weights = {"gia": 100, "bang_chung": 0, "loi_the": 0, "rui_ro": 0}
    elif method and method.get("weights"):
        weights = {k: method["weights"].get(k, 0) for k in WEIGHTS}
    return {"basket": basket, "g_ref": min(totals) if totals else None, "weights": weights,
            "top_adv": max((m["advantage_raw"] or 0 for m in measured), default=0),
            "usable_scale": snap["mode"] != "HSMT" or bool(method)}


def _score(snap: dict, plan: dict, refs: dict) -> dict:
    m, basket, weights, top = measure(snap, plan), refs["basket"], refs["weights"], refs["top_adv"]
    comparable = bool(refs["g_ref"]) and all(x in m["prices"] for x in basket)
    price = 100 * refs["g_ref"] / sum(m["prices"][x] for x in basket) if comparable else None
    scores = {"gia": round(price, 2) if price is not None else None,
              "bang_chung": round(m["evidence"], 2) if m["evidence"] is not None else None,
              "loi_the": round(min(100.0, 100 * (m["advantage_raw"] or 0) / top), 2) if top else None,
              "rui_ro": round(m["risk"], 2) if m["risk"] is not None else None}
    scores["scored"] = refs["usable_scale"] and any(v is not None for v in scores.values())
    scores["total"] = _total(scores, weights) if scores["scored"] else None
    unscored = [NAMES[x] for x in WEIGHTS if weights[x] and scores[x] is None]
    reasons = list(m["reasons"])
    if unscored:
        reasons.append("Chưa chấm: " + ", ".join(unscored))
    if not refs["usable_scale"]:
        reasons.append("Đã có HSMT: cần khai phương pháp đánh giá theo HSMT (kèm trang) trong config/settings.yaml, mục plans.evaluation, ghi đúng tên dự án")
    return {"code": plan.get("code"), "tier": 0 if m["failed"] else 2 if not reasons else 1, "scores": scores,
            "total": m["total"], "no_price": m["no_price"], "reasons": reasons, "comparable": comparable}


def evaluate(snap: dict, plans: list[dict]) -> dict:
    k = sum(p["direction"] == "khảo sát" for p in plans) or min(len(SURVEY), len(plans))
    refs = _references(snap, plans[:k])
    weights, method = refs["weights"], snap.get("evaluation")
    results = [_score(snap, p, refs) for p in plans]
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
    return {"results": results, "best": best, "log": log, "k": k, "basket": refs["basket"], "g_ref": refs["g_ref"],
            "weights": weights, "sensitivity": sensitivity, "price_rank": price_rank, "quotes_needed": needed,
            "provisional": not any(r["tier"] == 2 for r in results)}
