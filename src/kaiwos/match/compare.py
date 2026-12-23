"""So một điều kiện yêu cầu với thông số datasheet. Không chắc thì "chưa rõ", không đoán."""
from __future__ import annotations

import re

from kaiwos.kho.documents import squash

RESULT_VI = {"DAT": "Đạt", "KHONG_DAT": "Không đạt", "CO_DIEU_KIEN": "Có điều kiện", "CHUA_RO": "Chưa rõ"}

# đơn vị -> (đại lượng, hệ số, độ lệch) về đơn vị gốc
_UNITS = {
    "m": ("dài", 1.0, 0), "km": ("dài", 1000.0, 0), "cm": ("dài", 0.01, 0), "mm": ("dài", 0.001, 0),
    "ft": ("dài", 0.3048, 0), "nm": ("dài", 1852.0, 0),
    "m/s": ("tốc độ", 1.0, 0), "kt": ("tốc độ", 0.514444, 0), "kts": ("tốc độ", 0.514444, 0),
    "knot": ("tốc độ", 0.514444, 0), "knots": ("tốc độ", 0.514444, 0), "km/h": ("tốc độ", 1 / 3.6, 0),
    "hpa": ("áp suất", 1.0, 0), "mbar": ("áp suất", 1.0, 0), "mb": ("áp suất", 1.0, 0), "kpa": ("áp suất", 10.0, 0),
    "pa": ("áp suất", 0.01, 0),
    "°c": ("nhiệt độ", 1.0, 0), "oc": ("nhiệt độ", 1.0, 0), "c": ("nhiệt độ", 1.0, 0),
    "°f": ("nhiệt độ", 5 / 9, -32),
    "%": ("phần trăm", 1.0, 0), "%rh": ("phần trăm", 1.0, 0),
    "°": ("góc", 1.0, 0), "deg": ("góc", 1.0, 0), "độ": ("góc", 1.0, 0),
    "cd/m2": ("độ chói", 1.0, 0), "mm/h": ("cường độ mưa", 1.0, 0),
}
_DELTA = {"accuracy", "resolution"}          # sai số là độ chênh: không cộng độ lệch của thang đo


def _unit(u: str | None) -> str:
    return squash(u or "").replace(" ", "").replace("²", "2").replace("º", "°")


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


def dimension(unit: str | None) -> str:
    """Đại lượng của đơn vị đã biết; đơn vị lạ hoặc không có thì gộp chung một nhóm."""
    return _UNITS.get(_unit(unit), ("", 1.0, 0))[0]


def condition(text: str | None) -> str:
    """Điều kiện đo viết khác kiểu nhưng cùng nghĩa: '50 m – 1500 m', '50m to 1500m'. Không suy diễn gì thêm."""
    s = re.sub(r"\s(?:to|đến|tới)\s", "-", squash(text or ""))
    return re.sub(r"\s+", "", re.sub(r"[–—−]", "-", s)).replace("²", "2")


def _result(result: str, reason: str, used: list[dict]) -> dict:
    return {"result": result, "reason": reason, "params": used}


def check(cond: dict, params: list[dict]) -> dict:
    """params: mọi dòng thông số của MỘT model. Trả {result, reason, params đã dùng}."""
    name, op = cond.get("param"), cond.get("op")
    rows = [p for p in params if p["name"] == name]
    if not rows:
        return _result("CHUA_RO", f"Datasheet chưa có thông số '{name}'", [])
    if op == "text" or not op:
        return _result("CHUA_RO", "Yêu cầu định tính: cần người đối chiếu", rows)
    unusable = [p for p in rows if p["status"] == "THAM_KHAO" or not p["page"]]
    rows = [p for p in rows if p not in unusable]
    if not rows:
        return _result("CHUA_RO", "Thông số chưa có trang datasheet hoặc thiếu hãng/model", unusable)
    if op == "contains":
        want = squash(str(cond.get("value"))).replace(" ", "").replace("-", "")
        hit = [p for p in rows if want and want in squash(p["value"]).replace(" ", "").replace("-", "")]
        if not hit:
            return _result("CHUA_RO", "Datasheet không nhắc tới; chưa đủ căn cứ kết luận là không có", rows)
        rows, op_ok = hit, True
    unit = _unit(cond.get("unit"))
    if op != "contains":
        need = numbers(str(cond.get("value"))) + numbers(str(cond.get("value_max") or ""))
        if len(need) != (2 if op == "range" else 1):
            return _result("CHUA_RO", "Không đọc được ngưỡng của yêu cầu", rows)
        dim, need = _convert(need, unit, name)
        same = [p for p in rows if _convert([0], _unit(p["unit"]), name)[0] == dim]
        if not same:
            return _result("CHUA_RO", f"Datasheet dùng đơn vị khác loại với '{cond.get('unit')}'", rows)
        rows = same
    want_cond = condition(cond.get("condition"))
    rows = [p for p in rows if want_cond and condition(p["condition"]) == want_cond] or rows      # đúng điều kiện trước
    if len({(squash(p["value"]), _unit(p["unit"]), condition(p["condition"])) for p in rows}) > 1 \
            or any(p["status"] == "MAU_THUAN" for p in rows):
        return _result("CHUA_RO", "Datasheet có nhiều giá trị khác nhau cho thông số này", rows)
    p = rows[0]
    has_cond = condition(p["condition"])
    if want_cond and want_cond != has_cond:
        return _result("CHUA_RO", f"Khác điều kiện đo: yêu cầu '{cond['condition']}', datasheet "
                                  f"'{p['condition'] or 'không nêu'}'", [p])
    if op != "contains":
        have = numbers(p["value"])
        if len(have) != (2 if op == "range" else 1):
            return _result("CHUA_RO", f"Không so được tự động với giá trị '{p['value']}'", [p])
        _, have = _convert(have, _unit(p["unit"]), name)
        if op == "range":
            op_ok = min(have) <= min(need) and max(have) >= max(need)
        else:
            x, n = have[0], need[0]
            if name == "accuracy":
                x, n = abs(x), abs(n)
            op_ok = {"<=": x <= n + 1e-9, ">=": x >= n - 1e-9, "=": abs(x - n) < 1e-9}.get(op)
            if op_ok is None:
                return _result("CHUA_RO", f"Dấu so sánh lạ: {op}", [p])
    shown = f"{p['value']} {p['unit'] or ''}".strip()
    if op == "=" and not op_ok:            # khác số "bằng" chưa chắc là kém hơn: để người quyết
        return _result("CHUA_RO", f"Datasheet: {shown}, khác giá trị yêu cầu; cần người xét có đáp ứng không", [p])
    if has_cond and not want_cond:
        if op_ok:
            return _result("CO_DIEU_KIEN", f"{shown} – chỉ công bố ở điều kiện '{p['condition']}'", [p])
        return _result("CHUA_RO", f"{shown} ở điều kiện '{p['condition']}', yêu cầu không nêu điều kiện này", [p])
    return _result("DAT" if op_ok else "KHONG_DAT", f"Datasheet: {shown}", [p])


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
