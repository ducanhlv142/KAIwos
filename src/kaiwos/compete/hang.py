"""So kỹ thuật hãng mình chào với các hãng sản xuất đối thủ. Code so từ số liệu datasheet đã lưu, không gọi LLM.

Ba nguồn để so: yêu cầu BCNCKT/HSMT của dự án, ngưỡng trong tiêu chuẩn đã nạp, và so thẳng thông số hai hãng.
Luôn lấy giá trị bất lợi cho mình và có lợi cho đối thủ; không chắc thì "Chưa rõ".
"""
from __future__ import annotations

from urllib.parse import urlparse

from kaiwos.agents.extract import CATEGORIES
from kaiwos.db import Database
from kaiwos.kho import equipment, standards, vendors
from kaiwos.match import compare
from kaiwos.match import report as match_report
from kaiwos.match import requirements as rq
from kaiwos.plans.engine import EQUIPMENT
from kaiwos.pricing import fx, records

SPECS = ("measurement_range", "accuracy", "resolution", "operating_temperature", "protection_rating", "power_supply",
         "communication_interface", "output")
_SMALLER, _WIDER = {"accuracy", "resolution"}, {"measurement_range", "operating_temperature"}
VERDICT = {1: "Mình hơn", 0: "Ngang nhau", -1: "Mình kém", None: "Chưa rõ"}
_KEY = "hang_minh"
NOT_CHOSEN = "Chưa chọn hãng mình chào cho gói này (tab Thiết bị & tiêu chuẩn, mục Đối thủ)"


# ---------- hãng mình chào ----------
def save_setting(db: Database, project: str, key: str, value: str | None) -> None:
    with db._tx() as c:
        if not value:
            c.execute("DELETE FROM project_settings WHERE project=? AND key=?", (project, key))
            return
        c.execute("INSERT OR REPLACE INTO project_settings(project,key,value) VALUES (?,?,?)", (project, key, value))


def setting(db: Database, project: str, key: str) -> str | None:
    row = db.conn.execute("SELECT value FROM project_settings WHERE project=? AND key=?", (project, key)).fetchone()
    return row[0] if row else None


def save_mine(db: Database, project: str, vendor: str | None) -> None:
    save_setting(db, project, _KEY, vendor)


def save_model(db: Database, project: str, vendor: str, device_type: str, model: str) -> None:
    """Model mình chào cho loại thiết bị này: màn hình và file xuất cùng dùng."""
    save_setting(db, project, f"model:{vendor}:{device_type}", model)


def _sensors(db: Database) -> dict[str, dict[str, dict[str, list[dict]]]]:
    """{loại thiết bị: {hãng: {model: thông số}}}; bỏ dòng chưa biết hãng, model."""
    out: dict = {}
    for p in equipment.per_model(equipment.find(db)):
        if p["device_type"] in EQUIPMENT and p["vendor"] and p["model"] and not p["vendor_by_doc"]:
            out.setdefault(p["device_type"], {}).setdefault(p["vendor"], {}).setdefault(p["model"], []).append(p)
    return out


def mine_of(db: Database, project: str) -> str | None:
    """Hãng người dùng đã chọn cho dự án, chưa chọn thì None. Không đoán:
    một hãng có thể là hãng mình chào ở gói này và là đối thủ ở gói khác."""
    return setting(db, project, _KEY)


# ---------- so thẳng thông số ----------
def _pair(name: str, a: dict, b: dict) -> int | None:
    """1: a tốt hơn b; -1: kém hơn; 0: bằng; None: không so được."""
    if name == "protection_rating":
        x, y = compare.ips(a["row"]["value"]), compare.ips(b["row"]["value"])
        return compare.ip_order(x, y) if x and y else None
    if name == "accuracy" and a["band"] and b["band"] and (a["band"][3] or b["band"][3]):     # "0,1 m/s hoặc 2%, lấy số lớn"
        gaps = [0 if abs(x - y) <= 0.005 * max(x, y) else 1 if x < y else -1 for x, y in zip(a["band"][1:3], b["band"][1:3])]
        return None if 1 in gaps and -1 in gaps else sum(gaps) and max(-1, min(1, sum(gaps)))
    if a["dim"] != b["dim"] or not a["values"] or not b["values"]:
        return None
    if name in _SMALLER:
        if len(a["values"]) != 1 or len(b["values"]) != 1:
            return None
        x, y = abs(a["values"][0]), abs(b["values"][0])
        return 0 if abs(x - y) <= 0.005 * max(x, y) else 1 if x < y else -1
    spans = []
    for s in (a, b):
        if len(s["values"]) == 2:
            spans.append((min(s["values"]), max(s["values"])))
        elif len(s["values"]) == 1 and s["up_to"]:
            spans.append((None, s["values"][0]))
        else:
            return None
    (lo_a, hi_a), (lo_b, hi_b) = spans
    near = lambda x, y: abs(x - y) <= 0.005 * max(abs(x), abs(y), 1e-9)
    top = 0 if near(hi_a, hi_b) else 1 if hi_a > hi_b else -1
    low = 0 if lo_a is None or lo_b is None or near(lo_a, lo_b) else 1 if lo_a < lo_b else -1
    return None if top * low < 0 else top or low


def _where(p: dict) -> str:
    url = urlparse(p.get("url") or "")
    name = f"{(url.hostname or '').removeprefix('www.')}: {url.path.rsplit('/', 1)[-1]}" if url.path.strip("/") else p["document"]
    return f"{name}, trang {p['page']}"


def _show(p: dict) -> str:
    text, unit = p["value"], p["unit"] or ""
    text += "" if not unit or unit.lower() in text.lower() else f" {unit}"
    return text + (f" [{p['condition']}]" if p["condition"] else "")


def _cell(rows: list[dict], result: str | None = None, reason: str = "") -> dict:
    """Ô của một hãng: giá trị, model, kết quả, nơi trích."""
    same = lambda r: (r["model"], _show(r).replace("…", "...").lower())            # hai bản tài liệu ghi cùng một giá trị
    rows = list({same(r): r for r in reversed(rows)}.values())[::-1][:3]
    return {"text": "; ".join(dict.fromkeys(_show(r) for r in rows)), "model": ", ".join(dict.fromkeys(r["model"] for r in rows)),
            "where": "; ".join(dict.fromkeys(_where(r) for r in rows)), "result": result, "reason": reason}


def _readable(x: dict) -> bool:
    return bool(x["values"] or x["band"])


def _usable(params: list[dict], name: str) -> list[dict]:
    return [compare.read(p, name) for p in params if p["name"] == name and p["page"] and p["status"] != "THAM_KHAO"]


def _groups(name: str, reads: dict[str, list[dict]]) -> list[tuple[str, str]]:
    """(đại lượng, thứ nguyên) có số liệu; dòng không ghi đại lượng nhập vào đại lượng duy nhất cùng thứ nguyên."""
    every = [x for xs in reads.values() for x in xs]
    if name not in _SMALLER | _WIDER:
        return [("", "")] if every else []
    known: dict[str, set] = {}
    for x in every:
        if x["quantity"]:
            known.setdefault(x["dim"], set()).add(x["quantity"])
    for x in every:
        if not x["quantity"] and len(known.get(x["dim"], ())) == 1:
            x["quantity"] = next(iter(known[x["dim"]]))
    two = {x["quantity"] for x in every if x["band"] and x["band"][3]}
    for x in every:                          # có hãng ghi "0,1 m/s hoặc 2%": mức cố định và mức % của đại lượng đó so chung
        if x["quantity"] in two and x["band"]:
            x["dim"] = "sai số"
    found = {(x["quantity"], x["dim"]) for x in every if _readable(x)}
    return sorted(found) or ([("", every[0]["dim"])] if every else [])


def _same_group(name: str, reads: list[dict], what: str, dim: str) -> list[dict]:
    if name not in _SMALLER | _WIDER:
        return reads
    if dim == "sai số":
        return [x for x in reads if x["quantity"] == what and x["band"]]
    return [x for x in reads if x["quantity"] in (what, "") and x["dim"] == dim]


def _direct(name: str, mine: list[dict], rival: list[dict]) -> tuple[int | None, str, dict | None, dict | None]:
    """(kết luận, lý do, dòng của mình, dòng của đối thủ) – giá trị bất lợi nhất cho mình."""
    if not mine or not rival:
        return None, "Cần datasheet của " + ("mình" if not mine else "đối thủ"), None, None
    if name not in _SMALLER | _WIDER | {"protection_rating"}:
        return None, "Khác nhau về lựa chọn, người xem tự đánh giá", None, None
    pairs = [(r, a, b) for a in mine for b in rival if (r := _pair(name, a, b)) is not None]
    if not pairs:
        return None, "Cách ghi số liệu khác nhau, không so tự động được", None, None
    if name in _SMALLER:
        same = [x for x in pairs if x[1]["condition"] == x[2]["condition"]]
        if not same:
            return None, "Hai hãng công bố ở điều kiện đo khác nhau, cần người xem", None, None
        pairs = same
    r, a, b = min(pairs, key=lambda x: x[0])
    if name == "protection_rating" or r != 1:
        return r, "", a["row"], b["row"]
    if any(not _readable(x) for x in rival):           # có thể đối thủ công bố mức tốt hơn ở dòng chưa đọc được
        return None, "Đối thủ còn số liệu ghi nhiều mức, cần người xem trước khi nói mình hơn", a["row"], b["row"]
    return r, "Mình còn dòng ghi nhiều mức, kiểm lại datasheet" if any(not _readable(x) for x in mine) else "", a["row"], b["row"]


# ---------- so theo yêu cầu và tiêu chuẩn ----------
def _needs(db: Database, project: str, device_type: str) -> list[dict]:
    """Ngưỡng đo được: của dự án trước, của tiêu chuẩn sau. Yêu cầu nhiều ý (VÀ) tách từng ý để chỉ đúng chỗ hơn kém."""
    out = []
    for r in (x for x in rq.active(db, project)[1] if x["device_type"] == device_type):
        conds = [c for c in r["conditions"] if c.get("op") not in ("text", None)
                 and not (c["param"] == "output" and c["op"] == "=")]           # đơn vị hiển thị: việc của phần mềm
        for part in ([[c] for c in conds] if r["logic"] == "VÀ" else [conds] if len(conds) == len(r["conditions"]) else []):
            if part:
                out.append({"source": "Yêu cầu dự án", "code": r["code"], "about": r["item"] or "", "scope": None,
                            "conditions": part, "logic": r["logic"], "where": f"{r['doc_title']}, {match_report._where(r)}"})
    for c in (x for x in standards.clauses(db) if x["device_type"] == device_type and x["page"]):
        got = standards.limits(c)
        out += [{"source": "Tiêu chuẩn", "code": c["number"], "about": "", "scope": got["scope"], "conditions": [y],
                 "logic": "VÀ", "where": f"{c['number']} {c['clause'] or ''}, trang {c['page']}"} for y in got["conditions"]]
    return out


def _title(need: dict) -> str:
    names = dict.fromkeys(compare.label(c["param"]) for c in need["conditions"])
    return ", ".join(names) + (f" – {need['about']}" if need["about"] else "")


def _best(need: dict, models: dict[str, list[dict]]) -> dict:
    """Kết quả tốt nhất trong các model của một hãng (đối thủ có thể chào model khác)."""
    order = {"DAT": 0, "CO_DIEU_KIEN": 1, "CHUA_RO": 2, "KHONG_DAT": 3}
    best = None
    for params in models.values():
        parts = [compare.check(c, params, need["about"]) for c in need["conditions"]]
        result, used = compare.combine(need["logic"], parts), [p for x in parts if x["related"] for p in x["params"] if p["page"]]
        reason = "; ".join(dict.fromkeys(x["reason"] for x in parts))
        if result == "DAT" and not used:
            result = "CHUA_RO"
        if need["scope"] and result in ("DAT", "KHONG_DAT"):
            result = "CO_DIEU_KIEN" if result == "DAT" else "CHUA_RO"
            reason += f" – điều khoản chỉ áp dụng cho {need['scope']}"
        cell = _cell(used, result, reason)
        if best is None or order[result] < order[best["result"]]:
            best = cell
    return best or _cell([], "CHUA_RO", "Kho chưa có datasheet")


def _judge(mine: str, rival: str) -> tuple[int | None, str]:
    if mine == "DAT" and rival == "KHONG_DAT":
        return 1, ""
    if mine == "KHONG_DAT" and rival in ("DAT", "CO_DIEU_KIEN"):
        return -1, ""
    if mine == rival and mine in ("DAT", "KHONG_DAT"):
        return 0, "" if mine == "DAT" else "Cả hai đều chưa đạt"
    if mine == "CHUA_RO":
        return None, "Cần thêm số liệu của mình"
    return None, "Cần thêm số liệu của đối thủ" if rival == "CHUA_RO" else "Chỉ đạt trong điều kiện datasheet nêu"


def pick_model(models: dict[str, list[dict]]) -> str | None:
    """Model đủ thông số chính nhất."""
    return max(sorted(models), key=lambda m: (len({p["name"] for p in models[m] if p["name"] in SPECS}), len(models[m])),
               default=None)


def compare_type(db: Database, project: str, mine: str, device_type: str, *, model: str | None = None,
                 rivals: list[str] | None = None) -> dict:
    """rows: mỗi dòng một thông số/ngưỡng, có ô của mình, ô từng đối thủ và nhận xét; kèm điểm mạnh, điểm yếu, giá."""
    have = _sensors(db).get(device_type, {})
    own = have.get(mine, {})
    model = next((m for m in (model, setting(db, project, f"model:{mine}:{device_type}")) if m in own), None) or pick_model(own)
    ours = {model: own[model]} if model else {}
    names = [v for v in (sorted(have) if rivals is None else rivals) if vendors.company(v) != vendors.company(mine)]
    rows, skipped = [], 0

    def add(source, code, title, need, where, cell, against, about):
        """against: {hãng: (ô, kết luận, lý do)}"""
        rows.append({"about": about, "device_type": device_type, "source": source, "code": code, "title": title, "need": need,
                     "where": where, "mine": cell, "rivals": {v: x[0] for v, x in against.items()},
                     "verdicts": {v: x[1] for v, x in against.items()}, "reasons": {v: x[2] for v, x in against.items()}})

    every = [p for ms in have.values() for ps in ms.values() for p in ps]
    published = {compare.canon(p["name"]) for p in every}
    for need in _needs(db, project, device_type):
        if not any(compare.canon(c["param"]) in published or c["param"] in SPECS for c in need["conditions"]):
            skipped += 1                            # VD vị trí lắp, số lượng: không phải thông số datasheet
            continue
        cell = _best(need, ours)
        if cell["result"] == "KHONG_DAT":           # model khác của chính hãng mình có đạt không
            cell["instead"] = [m for m, ps in sorted(own.items())
                               if m != model and _best(need, {m: ps})["result"] in ("DAT", "CO_DIEU_KIEN")]
        against = {v: (x := _best(need, have.get(v, {})), *_judge(cell["result"], x["result"])) for v in names}
        text = f" {need['logic']} ".join(compare.need_text(c, named=False) for c in need["conditions"])
        add(need["source"], need["code"], _title(need), text + (f" (chỉ {need['scope']})" if need["scope"] else ""),
            need["where"], cell, against,
            {(c["param"], (compare.quantity(c.get("condition"))[0] or compare.quantity(need["about"])[0])
              if c["param"] in ("measurement_range", "accuracy", "resolution") else "") for c in need["conditions"]})

    for name in SPECS:
        reads = {v: _usable([p for ps in (ours if v == mine else have.get(v, {})).values() for p in ps], name)
                 for v in [mine, *names]}
        for what, dim in _groups(name, reads):
            part = {v: [x for x in xs if (name not in _SMALLER | _WIDER) or (x["quantity"], x["dim"]) == (what, dim)]
                    for v, xs in reads.items()}
            against, worst, better = {}, None, {}
            for v in names:
                r, why, a, b = _direct(name, part[mine], part[v])
                worst = worst or a
                if r == -1:
                    better.setdefault(v, [m for m, ps in sorted(own.items()) if m != model
                                          and _direct(name, _same_group(name, _usable(ps, name), what, dim), part[v])[0] in (0, 1)])
                against[v] = (_cell([b] if b else [x["row"] for x in part[v]]), r, why)
            cell = _cell([worst] if worst else [x["row"] for x in part[mine]])
            cell["better"] = better                 # model khác của hãng mình không thua hãng đó
            add("So thẳng thông số", "", compare.label(name) + (f" – {what}" if what else ""), "", "", cell, against, {(name, what)})

    return {"device_type": device_type, "mine": mine, "model": model, "models": sorted(own), "rivals": names, "rows": rows,
            "skipped": skipped, "no_data": [v for v in names if v not in have], **_points(rows, mine, own, model),
            "prices": {v: prices(db, project, v, device_type) for v in [mine, *names]}}


def _points(rows: list[dict], mine: str, own: dict, model: str | None) -> dict:
    """Điểm mạnh để nêu trong hồ sơ, điểm yếu cần khắc phục; mỗi điểm có nơi trích."""
    strong, weak, listed = [], [], {}
    passed = {k for r in rows if r["source"] == "Yêu cầu dự án" and r["mine"]["result"] == "DAT" for k in r["about"]}
    failed = {k for r in rows if r["mine"]["result"] == "KHONG_DAT" for k in r["about"]}
    for r in rows:
        if r["mine"]["result"] == "KHONG_DAT":
            same = listed.get((frozenset(r["about"]), r["mine"]["text"]))
            if same:                                   # tiêu chuẩn nhắc lại đúng điểm này: thêm căn cứ, không lặp dòng
                same["basis"] += f" | {r['where']} (cần {r['need']})"
                continue
            pass_ = [v for v, x in r["verdicts"].items() if x == -1]
            weak.append({"device_type": r["device_type"], "vendor": ", ".join(pass_), "text": f"{r['title']}: cần {r['need']}, "
                         f"{mine} {model} có {r['mine']['text']}"
                         + "".join(f"; {v} {r['rivals'][v]['model']} đạt ({r['rivals'][v]['text']})" for v in pass_),
                         "basis": " | ".join([r["where"], r["mine"]["where"], *(r["rivals"][v]["where"] for v in pass_)]),
                         "action": f"Chưa đạt yêu cầu: xem {mine} {', '.join(r['mine']['instead'][:4])} (datasheet ghi đạt mức này)"
                         if r["mine"].get("instead") else
                         "Chưa đạt yêu cầu: đổi model, thêm phụ kiện hoặc xin hãng xác nhận bằng văn bản"})
            listed[(frozenset(r["about"]), r["mine"]["text"])] = weak[-1]
        for v, verdict in r["verdicts"].items():
            if verdict not in (1, -1) or (verdict == -1 and r["about"] <= failed):       # đã nêu ở dòng không đạt yêu cầu
                continue
            other = r["rivals"][v]
            need = f" (cần {r['need']})" if r["need"] else ""
            item = {"device_type": r["device_type"], "vendor": v,
                    "text": f"{r['title']}{need}: {mine} {model} {r['mine']['text']}; {v} {other['model']} {other['text']}",
                    "basis": f"{r['mine']['where']} | {other['where']}"}
            if verdict == 1:
                strong.append({**item, "action": "Nêu trong hồ sơ, kèm trang datasheet"})
            else:
                more = r["mine"].get("better", {}).get(v) or []
                action = (f"Xem {mine} {', '.join(more[:4])}: ngang hoặc hơn ở thông số này" if more
                          else "Hỏi hãng mình model hoặc phụ kiện khắc phục")
                if r["about"] <= passed:
                    action = "Vẫn đạt yêu cầu dự án, chỉ kém khi so thẳng. " + action
                weak.append({**item, "action": action})
    return {"strengths": strong, "weaknesses": weak}


# ---------- giá ----------
def prices(db: Database, project: str, vendor: str, device_type: str) -> list[dict]:
    """Giá đã thu thập của hãng cho loại thiết bị này trong dự án; không có thì rỗng (không bao giờ là 0)."""
    out = []
    for p in records.evaluate(db.unit_prices(project), fx.rates(db)):
        if p["category"] != device_type or not p["price_orig"]:
            continue
        maker = vendors.in_text(p["item_name"]) or vendors.name(p["vendor"])      # trang bán hàng ghi tên người bán vào ô hãng
        if maker != vendor:
            continue
        cur = p["currency"] or "(chưa rõ tiền tệ)"
        out.append({"vendor": vendor, "model": vendors.model(p["model"], vendor) or "chưa rõ model", "item": p["item_name"],
                    "price": f"{p['price_orig']:,.{0 if cur == 'VND' else 2}f} {cur}",
                    "seller": None if vendors.same(p["vendor"], vendor) else p["vendor"], "price_vnd": p["price_vnd"],
                    "date": p["price_date"] or p["year"], "kind": records.PRICE_KINDS.get(p["price_kind"], "chưa rõ loại giá"),
                    "status": records.STATUS_VI[p["status"]], "missing": "; ".join(q for _, q in p["missing"]),
                    "source": p["source_url"] or p["source_file"] or ""})
    seen: dict = {}
    for x in out:
        seen.setdefault((x["model"], x["price"], x["date"]), x)
    return list(seen.values())


def types(db: Database, project: str) -> list[str]:
    """Loại cảm biến có trong kho hoặc trong yêu cầu của dự án."""
    found = set(_sensors(db)) | {r["device_type"] for r in rq.active(db, project)[1]}
    return [t for t in CATEGORIES if t in found and t in EQUIPMENT]              # cảm biến gió đứng đầu


def models(db: Database, vendor: str, device_type: str) -> list[str]:
    own = _sensors(db).get(device_type, {}).get(vendor, {})
    return sorted(own, key=lambda m: -len(own[m]))


def makers(db: Database) -> list[str]:
    """Hãng để chọn: hãng đã có datasheet trước, rồi danh sách hãng AWOS."""
    have = sorted({v for by_vendor in _sensors(db).values() for v in by_vendor})
    return list(dict.fromkeys([*have, *(v["ten"] for v in vendors.ALL if v["nhom"] in (1, 2))]))


def overview(db: Database, project: str, mine: str | None = None) -> list[dict]:
    mine = mine or mine_of(db, project)
    if not mine:
        return []
    have = _sensors(db)
    rivals = sorted({v for by_vendor in have.values() for v in by_vendor})
    return [compare_type(db, project, mine, t, rivals=[v for v in rivals if v in have.get(t, {})])
            for t in types(db, project)]
