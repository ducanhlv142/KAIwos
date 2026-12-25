"""So một điều kiện yêu cầu với thông số datasheet. Không chắc thì "chưa rõ", không đoán."""
from __future__ import annotations

import re

from kaiwos.kho.documents import squash

LABELS = {"measurement_range": "Dải đo", "accuracy": "Độ chính xác", "resolution": "Độ phân giải",
          "operating_temperature": "Nhiệt độ làm việc", "protection_rating": "Cấp bảo vệ", "power_supply": "Nguồn",
          "communication_interface": "Giao tiếp", "output": "Ngõ ra", "start_threshold": "Ngưỡng khởi động",
          "sampling_interval": "Chu kỳ lấy mẫu", "cloud_layers": "Số lớp mây", "processor": "Bộ xử lý",
          "mounting_height": "Độ cao lắp đặt", "quantity": "Số lượng"}
RESULT_VI = {"DAT": "Đạt", "KHONG_DAT": "Không đạt", "CO_DIEU_KIEN": "Có điều kiện", "CHUA_RO": "Chưa rõ"}

# đơn vị -> (đại lượng, hệ số, độ lệch) về đơn vị gốc
_UNITS = {
    "m": ("dài", 1.0, 0), "km": ("dài", 1000.0, 0), "cm": ("dài", 0.01, 0), "mm": ("dài", 0.001, 0),
    "ft": ("dài", 0.3048, 0), "feet": ("dài", 0.3048, 0), "nm": ("dài", 1852.0, 0), "metres": ("dài", 1.0, 0),
    "meters": ("dài", 1.0, 0),
    "m/s": ("tốc độ", 1.0, 0), "kt": ("tốc độ", 0.514444, 0), "kts": ("tốc độ", 0.514444, 0),
    "knot": ("tốc độ", 0.514444, 0), "knots": ("tốc độ", 0.514444, 0), "km/h": ("tốc độ", 1 / 3.6, 0),
    "hpa": ("áp suất", 1.0, 0), "mbar": ("áp suất", 1.0, 0), "mb": ("áp suất", 1.0, 0), "kpa": ("áp suất", 10.0, 0),
    "pa": ("áp suất", 0.01, 0),
    "°c": ("nhiệt độ", 1.0, 0), "oc": ("nhiệt độ", 1.0, 0), "c": ("nhiệt độ", 1.0, 0),
    "°f": ("nhiệt độ", 5 / 9, -32),
    "%": ("phần trăm", 1.0, 0), "%rh": ("phần trăm", 1.0, 0),
    "°": ("góc", 1.0, 0), "deg": ("góc", 1.0, 0), "độ": ("góc", 1.0, 0), "degree": ("góc", 1.0, 0),
    "degrees": ("góc", 1.0, 0),
    "cd/m2": ("độ chói", 1.0, 0), "mm/h": ("cường độ mưa", 1.0, 0),
    "giây": ("thời gian", 1.0, 0), "s": ("thời gian", 1.0, 0), "sec": ("thời gian", 1.0, 0),
    "second": ("thời gian", 1.0, 0), "seconds": ("thời gian", 1.0, 0), "ms": ("thời gian", 0.001, 0),
    "phút": ("thời gian", 60.0, 0), "min": ("thời gian", 60.0, 0),
}
_DELTA = {"accuracy", "resolution"}          # sai số là độ chênh: không cộng độ lệch của thang đo
# tên đại lượng hay bị ghi nhầm vào "điều kiện đo", bằng tiếng Việt hoặc tiếng Anh
_QUANTITY = {"hướng gió": "hướng gió", "wind direction": "hướng gió", "tốc độ gió": "tốc độ gió",
             "wind speed": "tốc độ gió", "độ ẩm tương đối": "độ ẩm", "relative humidity": "độ ẩm",
             "nhiệt độ không khí": "nhiệt độ", "air temperature": "nhiệt độ", "điểm sương": "điểm sương",
             "dew point": "điểm sương", "dewpoint": "điểm sương", "windgeschwindigkeit": "tốc độ gió",
             "windrichtung": "hướng gió"}
_NATURAL = {"hướng gió": "độ", "độ ẩm": "%rh"}      # yêu cầu quên ghi đơn vị nhưng đại lượng chỉ có một đơn vị
# "(25 000 ft)", "tương đương 0 đến 150KT", "hoặc cao hơn": cách ghi lại ngưỡng, không phải điều kiện đo
_RESTATED = re.compile(r"\(\s*[\d .,]+\s*(?:ft|feet|kt|kts|m|km|mm|°f|°c)\s*\)|tương đương[^,;)]*|equivalent to[^,;)]*"
                       r"|hoặc (?:cao|lớn|tốt) hơn|or (?:higher|better|more)", re.I)
_SERIAL = ("rs232", "rs422", "rs485", "serial")
_WHOLE = {"temperature": "nhiệt độ", "nhiệt độ": "nhiệt độ", "humidity": "độ ẩm", "độ ẩm": "độ ẩm"}
_CHOICE = re.compile(r"\b(?:or|oder)\b|hoặc|;|greater of|\d\s*/\s*[±+-]?\s*\d", re.I)       # nhiều mức, không phải một giá trị
_UP_TO = re.compile(r"^\s*(up to|to|tới|đến|≤|<=?)\s*\d", re.I)


_ALIAS = {"starting_threshold": "start_threshold"}         # LLM đặt hai tên cho cùng một thông số


def canon(name: str | None) -> str:
    return _ALIAS.get(name or "", name or "")


def label(name: str | None) -> str:
    return LABELS.get(canon(name), (name or "").replace("_", " "))


def need_text(c: dict, named: bool = True) -> str:
    """Điều kiện viết cho người đọc: 'Dải đo 0 đến 75 m/s', 'Độ chính xác ≤ 2 độ (hướng gió)'."""
    sign = {"<=": "≤ ", ">=": "≥ ", "contains": "có ", "=": ""}.get(c.get("op"), "")
    value = f"{c.get('value')} đến {c.get('value_max')}" if c.get("op") == "range" else str(c.get("value") or "")
    bits = [label(c.get("param")) if named else "", f"{sign}{value}" if value else "", c.get("unit") or ""]
    return " ".join(b for b in bits if b) + (f" ({c['condition']})" if c.get("condition") else "")


def equal(rows: list[dict], name: str) -> bool:
    """Các dòng datasheet có cùng một giá trị không: '-40 ... +60 °C' và '-40 to +60 ºC' là một; lệch quy đổi 0,5% bỏ qua."""
    got = [read(r, name) for r in rows]
    if any(not x["values"] for x in got):
        return len({squash(f"{r['value']}|{r.get('unit') or ''}") for r in rows}) == 1
    first = got[0]
    return all(x["dim"] == first["dim"] and x["up_to"] == first["up_to"] and len(x["values"]) == len(first["values"])
               and all(abs(a - b) <= 0.005 * max(abs(a), abs(b)) for a, b in zip(x["values"], first["values"])) for x in got)


# "0,1 m/s hoặc 2%, lấy giá trị lớn hơn": sai số cho phép gồm một mức cố định và một mức theo phần trăm giá trị đo
_LARGER = re.compile(r"greater|whichever|larger|lớn hơn|größere", re.I)
_NUM = r"(\d+(?:[.,]\d+)?)"
_FIXED = re.compile(_NUM + r"\s*(m/s|km/h|knots?|kts?|hpa|mbar|kpa|pa|°c|°f|mm/h|mm|cm|km|feet|ft|m)(?![\w/])", re.I)
_SPAN = re.compile(_NUM + r"\s*(?:÷|-|–|đến|to|bis|…|\.\.\.?)\s*" + _NUM + r"\s*(m/s|km/h|knots?|kts?|hpa|°c|km|ft|m)(?![\w/])", re.I)


def _float(s: str) -> float:
    return float(s.replace(",", "."))


def band(value: str, unit: str | None, more: str = "") -> tuple[str, float, float, bool] | None:
    """(thứ nguyên, mức cố định, mức %, có đủ hai mức) của sai số; None nếu không đọc chắc được."""
    text = f"{value} {unit or ''} {more}"
    if re.search(r"\bFS\b|full scale|toàn thang", text, re.I):         # % toàn thang đo khác % giá trị đo
        return None
    pct, fixed = re.search(_NUM + r"\s*%(?!\s*rh)", text, re.I), _FIXED.search(_outside(text))
    if pct and fixed:
        if not _LARGER.search(text):
            return None
        dim, (level,) = _convert([_float(fixed.group(1))], _unit(fixed.group(2)), "accuracy")
        return dim, level, _float(pct.group(1)), True
    dim, got = _convert([] if _CHOICE.search(_outside(value)) else numbers(_outside(value)), _unit(unit), "accuracy")
    if len(got) != 1:
        return None
    return (dim, 0.0, abs(got[0]), False) if dim == "phần trăm" else (dim, abs(got[0]), 0.0, False)


def _span(text: str | None) -> tuple[str, float, float] | None:
    m = _SPAN.search(text or "")
    if not m:
        return None
    dim, (lo, hi) = _convert([_float(m.group(1)), _float(m.group(2))], _unit(m.group(3)), "")
    return dim, lo, hi


def _within_band(cond: dict, x: dict, need: tuple) -> tuple[str, str] | None:
    """So sai số hai mức. None: dòng này nói về khoảng đo ngoài yêu cầu, bỏ qua."""
    p = x["row"]
    have, area, asked = x["band"], _span(p.get("condition")), _span(cond.get("condition"))
    if have is None or have[0] not in (need[0], "phần trăm"):
        return "CHUA_RO", f"Không so được tự động với giá trị '{p['value']}'"
    loose = bool(x["condition"])
    if area and asked and area[0] == asked[0]:
        if area[1] >= asked[2] or area[2] <= asked[1]:
            return None
        loose = area[1] > asked[1] or area[2] < asked[2]
    ok = have[1] <= need[1] + 1e-9 and have[2] <= need[2] + 1e-9
    shown = _shown(p)
    if loose:
        return ("CO_DIEU_KIEN" if ok else "CHUA_RO"), f"{shown} – chỉ công bố ở điều kiện '{p['condition']}'"
    if ok and not asked and quantity(cond.get("condition"))[1]:
        return "CO_DIEU_KIEN", f"{shown} – kiểm lại điều kiện đo: {cond['condition']}"
    return "DAT" if ok else "KHONG_DAT", f"Datasheet: {shown}"


def _outside(text: str | None) -> str:
    """Bỏ phần trong ngoặc (thường là số quy đổi sang đơn vị khác); chỉ có ngoặc thì giữ nguyên."""
    s = re.sub(r"\([^)]*\)", " ", text or "")
    return s if s.strip() else text or ""


def _unit(u: str | None) -> str:
    return squash(_outside(u)).replace(" ", "").replace("²", "2").replace("º", "°")


def quantity(condition: str | None) -> tuple[str, str]:
    """(đại lượng đo, điều kiện còn lại): 'wind speed @ 12 m/s' -> ('tốc độ gió', '12 m/s')."""
    text = " ".join(_RESTATED.sub(" ", squash(condition or "")).split())
    if text in _WHOLE:
        return _WHOLE[text], ""
    for words, name in _QUANTITY.items():
        if words in text:
            return name, " ".join(text.replace(words, " ").split()).strip(" @:,-–")
    return "", text


def read(p: dict, name: str) -> dict:
    """Giá trị datasheet đã quy về đơn vị gốc. values rỗng: không đọc chắc chắn được (nhiều mức, chữ…)."""
    text = _outside(p["value"])
    unit = _unit(p.get("unit"))
    if not unit and (tail := re.search(r"\d\s*([^\d\s.,–-][^\d]*)$", text)) and _unit(tail.group(1)) in _UNITS:
        unit = _unit(tail.group(1))
    what, cond = quantity(p.get("condition"))
    dim, values = _convert([] if _CHOICE.search(text) else numbers(text), unit, name)
    if dim == "góc" and len(values) == 2 and min(values) <= 0 and 359 <= max(values) < 360:
        values = [min(values), 360.0]                  # 0–359° là đủ vòng tròn
    return {"dim": dim, "values": values, "quantity": what, "condition": cond, "up_to": bool(_UP_TO.match(text)), "row": p,
            "band": band(str(p["value"]), p.get("unit")) if name == "accuracy" else None}


def numbers(s: str) -> list[float]:
    """Đọc các số trong chuỗi: '30,000' và '25 000' là hàng nghìn; '0,5' là thập phân."""
    s = (s or "").replace("−", "-").replace("–", "-")
    out = []
    for m in re.finditer(r"(?<![\w.,])([-+±]?)\s?(\d{1,3}(?:[ .,]\d{3})+(?![\d])|\d+(?:[.,]\d+)?)", s):
        sign, body = m.group(1), m.group(2)
        if re.fullmatch(r"[1-9]\d{0,2}(?:[ .,]\d{3})+", body):
            v = float(re.sub(r"[ .,]", "", body))
        else:
            v = float(body.replace(",", ".").replace(" ", ""))
        # dấu '-' ngay sau một số khác là dấu nối khoảng, không phải số âm
        negative = sign == "-" and not (s[:m.start()].rstrip()[-1:].isdigit())
        out.append(-v if negative else v)
    return out


def _convert(values: list[float], unit: str, param: str) -> tuple[str, list[float]]:
    dim, k, offset = _UNITS.get(unit, (f"khác:{unit}", 1.0, 0))
    if param in _DELTA:
        offset = 0
    return dim, [round((v + offset) * k, 6) for v in values]


def _result(result: str, reason: str, used: list[dict], related: bool = True) -> dict:
    """related=False: các dòng chỉ trùng tên thông số, không nói về điều được hỏi (khác đơn vị, khác đại lượng)."""
    return {"result": result, "reason": reason, "params": used, "related": related}


def ips(text: str | None) -> list[tuple[int, int]]:
    """Mọi cấp IP trong chuỗi: 'IP66 and IP67' -> [(6, 6), (6, 7)]."""
    return [(int(a), int(b)) for a, b in re.findall(r"\bIP\s*-?(\d)(\d)", text or "", re.I)]


def ip_order(a: list[tuple[int, int]], b: list[tuple[int, int]]) -> int | None:
    """1: a kín hơn b; 0: bằng; -1: kém hơn; None: không xếp được (chịu ngâm IPx7/8 không bao gồm chịu phun IPx5/6)."""
    covers = lambda x, y: x[0] >= y[0] and (x[1] == y[1] or x[1] >= y[1] and not (x[1] >= 7 and y[1] in (5, 6)))
    up = all(any(covers(x, y) for x in a) for y in b)
    down = all(any(covers(y, x) for y in b) for x in a)
    return 0 if up and down else 1 if up else -1 if down else None


def _volts(text: str) -> list[tuple[float, float, str]]:
    """Điện áp trong chuỗi: '9 to 30 V DC' -> (9, 30, DC); '100/115/230 VAC ± 10 %' -> ba mức kèm dung sai."""
    s, out = text.upper().replace("–", "-").replace("−", "-"), []
    joint = r"(?:TO|OR|HOẶC|\.\.\.|…|[-/,])"
    for m in re.finditer(rf"(\d+(?:\.\d+)?(?:\s*{joint}\s*\d+(?:\.\d+)?)*)\s*V?\s*(AC|DC)\b(?:\s*(?:±|\+/-)\s*(\d+)\s*%)?", s):
        got, slack = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", m.group(1))], int(m.group(3) or 0) / 100
        if len(got) == 2 and re.search(r"TO|\.\.\.|…|-", m.group(1)):
            got = [tuple(got)]
        else:
            got = [(x, x) for x in got]
        out += [(min(x) * (1 - slack), max(x) * (1 + slack), m.group(2)) for x in got]
    return out


def _mentions(want: str, p: dict, power: bool) -> bool:
    """Datasheet có nêu lựa chọn này không: điện áp nằm trong dải cấp, 'Serial' gồm RS-232/422/485."""
    if power and (need := _volts(want)):
        return any(lo <= x <= hi and kind == k for x, _, k in need[:1] for lo, hi, kind in _volts(f"{p['value']} {p['unit'] or ''}"))
    flat = lambda t: squash(t).replace(" ", "").replace("-", "")
    words = _SERIAL if flat(want) == "serial" else (flat(want),)
    return any(w and w in flat(p["value"]) for w in words)


def _choices(cond: dict, rows: list[dict]) -> dict:
    """Yêu cầu phải có các lựa chọn nêu tên. Không thấy thì "chưa rõ", vì datasheet có thể chỉ quên ghi."""
    power = cond["param"] == "power_supply"
    wants = [w.strip() for w in re.split(r"/|hoặc", f"{cond.get('value') or ''} {cond.get('unit') or ''}") if w.strip()]
    hits = {w: [p for p in rows if _mentions(w, p, power)] for w in wants}
    used = list({id(p): p for ps in hits.values() for p in ps}.values())
    if not used:
        return _result("CHUA_RO", "Datasheet không nhắc tới; chưa đủ căn cứ kết luận là không có", rows)
    shown = "; ".join(dict.fromkeys(_shown(p) for p in used[:2]))
    lost = [w for w in wants if not hits[w]]
    if lost:
        return _result("CO_DIEU_KIEN", f"{shown} – không thấy nêu {', '.join(lost)}", used)
    if all(all(quantity(p.get("condition"))[1] for p in ps) for ps in hits.values()):
        return _result("CO_DIEU_KIEN", f"{shown} – chỉ công bố ở điều kiện '{used[0]['condition']}'", used)
    return _result("DAT", f"Datasheet: {shown}", used)


def _shown(p: dict) -> str:
    return f"{p['value']} {p['unit'] or ''}".strip()


def _one(cond: dict, x: dict, need: list[float], what: str, want_cond: str) -> tuple[str, str]:
    """So một dòng datasheet với ngưỡng."""
    p, op, has_cond, have = x["row"], cond["op"], x["condition"], x["values"]
    if not what and not want_cond:         # yêu cầu không nói rõ đại lượng nào: tên đại lượng cũng là một điều kiện
        has_cond = has_cond or x["quantity"]
    if want_cond and want_cond != has_cond:
        return "CHUA_RO", f"Khác điều kiện đo: yêu cầu '{cond['condition']}', datasheet '{p['condition'] or 'không nêu'}'"
    only_top = op == "range" and len(have) == 1 and x["up_to"]
    if len(have) != (2 if op == "range" else 1) and not only_top:
        return "CHUA_RO", f"Không so được tự động với giá trị '{p['value']}'"
    if only_top:
        ok = have[0] >= max(need)
    elif op == "range":
        ok = min(have) <= min(need) and max(have) >= max(need)
    else:
        v, n = have[0], need[0]
        if cond["param"] == "accuracy":
            v, n = abs(v), abs(n)
        ok = {"<=": v <= n + 1e-9, ">=": v >= n - 1e-9, "=": abs(v - n) < 1e-9}.get(op)
        if ok is None:
            return "CHUA_RO", f"Dấu so sánh lạ: {op}"
    if op == "=" and not ok:               # khác số "bằng" chưa chắc là kém hơn: để người quyết
        return "CHUA_RO", f"Datasheet: {_shown(p)}, khác giá trị yêu cầu; cần người xét có đáp ứng không"
    if only_top and ok:
        return "CO_DIEU_KIEN", f"{_shown(p)} – datasheet không nêu cận dưới"
    if has_cond and not want_cond:
        if ok:
            return "CO_DIEU_KIEN", f"{_shown(p)} – chỉ công bố ở điều kiện '{p['condition']}'"
        return "CHUA_RO", f"{_shown(p)} ở điều kiện '{p['condition']}', yêu cầu không nêu điều kiện này"
    return "DAT" if ok else "KHONG_DAT", f"Datasheet: {_shown(p)}"


def _merge(found: list[tuple[str, str, dict]]) -> dict:
    """Gộp các dòng của cùng thông số: cùng kết luận thì lấy, đạt mà còn dòng chưa đọc được thì "có điều kiện"."""
    rows, kinds = [p for *_, p in found], {r for r, *_ in found}
    if any(p["status"] == "MAU_THUAN" for p in rows):
        return _result("CHUA_RO", "Datasheet có nhiều giá trị khác nhau cho thông số này", rows)
    if len(kinds) == 1 or kinds == {"DAT", "CO_DIEU_KIEN"}:
        pick = "CO_DIEU_KIEN" if "CO_DIEU_KIEN" in kinds else found[0][0]
        return _result(pick, "; ".join(dict.fromkeys(why for r, why, _ in found if r == pick)), rows)
    if "KHONG_DAT" in kinds:
        return _result("CHUA_RO", "Datasheet có nhiều giá trị khác nhau cho thông số này", rows)
    good = next(why for r, why, _ in found if r != "CHUA_RO")
    other = "; ".join(dict.fromkeys(_shown(p) for r, _, p in found if r == "CHUA_RO"))
    return _result("CO_DIEU_KIEN", f"{good} – datasheet còn ghi mức khác: {other}", rows)


def check(cond: dict, params: list[dict], about: str = "") -> dict:
    """params: mọi dòng thông số của MỘT model; about: tên hạng mục của yêu cầu ("Thiết bị đo gió - hướng gió").
    Trả {result, reason, params đã dùng}. Số mượn của model gốc: không đạt thì biến thể cũng không đạt, còn đạt thì
    mới là có điều kiện, vì datasheet chưa ghi riêng cho biến thể."""
    got = _check(cond, params, about)
    if not any(p.get("from_base") for p in got["params"]):
        return got
    met = got["result"] == "DAT"
    return {**got, "result": "CO_DIEU_KIEN" if met else got["result"],
            "reason": got["reason"] + " (số của model gốc" + (", cần hãng xác nhận cho đúng phiên bản)" if met else ")")}


def _check(cond: dict, params: list[dict], about: str) -> dict:
    name, op = cond.get("param"), cond.get("op")
    rows = [p for p in params if canon(p["name"]) == canon(name)]
    if not rows:
        return _result("CHUA_RO", f"Datasheet chưa có thông số '{label(name)}'", [])
    if op == "text" or not op:
        return _result("CHUA_RO", "Yêu cầu định tính: cần người đối chiếu", rows)
    if op == "=" and name in _DELTA:             # sai số, độ phân giải: càng nhỏ càng tốt
        cond = {**cond, "op": (op := "<=")}
    unusable = [p for p in rows if p["status"] == "THAM_KHAO" or not p["page"]]
    rows = [p for p in rows if p not in unusable]
    if not rows:
        return _result("CHUA_RO", "Thông số chưa có trang datasheet hoặc thiếu hãng/model", unusable)
    if name == "protection_rating" and op in ("=", ">=", "contains") and (need_ip := ips(str(cond.get("value")))):
        order = [(ip_order(got, need_ip), p) for p in rows if (got := ips(p["value"]))]
        if not order:
            return _result("CHUA_RO", "Datasheet không ghi cấp IP", rows)
        return _merge([("CHUA_RO" if r is None else "DAT" if r >= 0 else "KHONG_DAT", f"Datasheet: {_shown(p)}", p)
                       for r, p in order])
    if op == "contains" or (name == "power_supply" and op == "=" and _volts(f"{cond.get('value')} {cond.get('unit') or ''}")):
        return _choices(cond, rows)
    what, want_cond = quantity(cond.get("condition"))
    what = what or quantity(about)[0]
    two = band(str(cond.get("value")), cond.get("unit"), cond.get("condition") or "") if name == "accuracy" and op == "<=" else None
    if two and two[3]:
        got = [x for x in (read(p, name) for p in rows) if x["quantity"] in ("", what) or not what]
        got = [x for x in got if x["band"] is None or x["band"][0] in (two[0], "phần trăm")]
        found = [(*r, x["row"]) for x in got if (r := _within_band(cond, x, two))]
        return _merge(found) if found else _result("CHUA_RO", "Datasheet chưa nêu sai số trong khoảng đo yêu cầu", rows, False)
    unit = _unit(cond.get("unit") or _NATURAL.get(what))
    need = numbers(str(cond.get("value"))) + numbers(str(cond.get("value_max") or ""))
    if len(need) != (2 if op == "range" else 1):
        return _result("CHUA_RO", "Không đọc được ngưỡng của yêu cầu", rows)
    dim, need = _convert(need, unit, name)
    got = [x for x in (read(p, name) for p in rows) if x["dim"] == dim]
    if not got:
        return _result("CHUA_RO", f"Datasheet dùng đơn vị khác loại với '{cond['unit']}'" if cond.get("unit")
                       else "Yêu cầu không ghi đơn vị", rows, False)
    if what:
        same = [x for x in got if x["quantity"] == what] or [x for x in got if not x["quantity"]]
        if not same:
            return _result("CHUA_RO", f"Datasheet chỉ nêu cho {got[0]['quantity']}, yêu cầu là {what}",
                           [x["row"] for x in got], False)
        got = same
    return _merge([(*_one(cond, x, need, what, want_cond), x["row"]) for x in got])


def combine(logic: str, parts: list) -> str:
    got = [p["result"] if isinstance(p, dict) else p for p in parts]
    if not got:
        return "CHUA_RO"
    if logic == "HOẶC":
        for r in ("DAT", "CO_DIEU_KIEN"):
            if r in got:
                return r
        return "KHONG_DAT" if set(got) == {"KHONG_DAT"} else "CHUA_RO"
    for r in ("KHONG_DAT", "CHUA_RO", "CO_DIEU_KIEN"):
        if r in got:
            return r
    return "DAT"
