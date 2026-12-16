"""Một mức giá = một bản ghi đủ lớp thông tin. Trạng thái và nhóm tương đương do CODE quyết định, không để LLM tự chấm."""
from __future__ import annotations

import json
import re
import unicodedata

from kaiwos.pricing.equipment import equipment_key
from kaiwos.pricing.fx import currency_code

EXTRACT_VERSION = 2      # bản ghi cũ hơn thiếu trường: cần bóc lại

INCLUDE_KEYS = {"phu_kien": "phụ kiện/cột/tủ", "phan_mem": "phần mềm", "license": "license", "lap_dat": "lắp đặt",
                "dao_tao": "đào tạo", "bao_hanh": "bảo hành"}
SCOPE_LEVELS = {"cam_bien": "cảm biến đơn lẻ", "bo": "một bộ", "tram": "một trạm", "he_thong": "cả hệ thống"}
PRICE_KINDS = {"goi_thau": "giá gói thầu", "trung_thau": "giá trúng thầu", "hop_dong": "giá hợp đồng",
               "bao_gia": "báo giá", "niem_yet": "giá niêm yết"}
STATUS_VI = {"DUNG_DUOC": "Dùng được", "THAM_KHAO": "Tham khảo", "MAU_THUAN": "Mâu thuẫn"}
TEXT_FIELDS = ("vendor", "model", "part_number", "version", "delivery_terms", "location", "notes")


def canon(name: str) -> str:
    s = unicodedata.normalize("NFC", name or "").lower()
    return re.sub(r"[^\w]+", " ", s).strip()


def object_key(item_name: str) -> str:
    """Cùng loại thiết bị: theo mẫu nhận diện; không nhận diện được thì chỉ trùng khi tên y hệt."""
    return equipment_key(item_name) or canon(item_name)


def _number(v) -> float | None:
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v or "").strip().replace(" ", "")
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s):
        s = re.sub(r"[.,]", "", s)
    try:
        return float(s)
    except ValueError:
        return None


def _flag(v) -> bool | None:
    return v if isinstance(v, bool) else None


def from_llm(r: dict) -> dict:
    """Bản ghi LLM trả về -> trường lưu CSDL. Thiếu gì để trống, không suy diễn."""
    inc = r.get("includes") if isinstance(r.get("includes"), dict) else {}
    year = r.get("year") if isinstance(r.get("year"), int) else None
    day = r.get("price_date") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(r.get("price_date") or "")) else None
    currency = currency_code(r.get("currency"))
    price = _number(r.get("price", r.get("price_vnd")))
    vat = _flag(r.get("vat_included"))
    rate = _number(r.get("vat_rate"))
    if rate is not None and rate > 1:
        rate = rate / 100
    out = {k: (str(r[k]).strip() or None) if r.get(k) not in (None, "") else None for k in TEXT_FIELDS}
    out.update(category=r.get("category") or "khác", item_name=(r.get("item_name") or "").strip(),
               unit=(r.get("unit") or "").strip(), price_orig=price, currency=currency,
               vat_included=None if vat is None else int(vat), vat_rate=rate,
               scope_level=r.get("scope_level") if r.get("scope_level") in SCOPE_LEVELS else None,
               includes={k: _flag(inc.get(k)) for k in INCLUDE_KEYS},
               price_kind=r.get("price_kind") if r.get("price_kind") in PRICE_KINDS else None,
               price_date=day, year=year or (int(day[:4]) if day else None), quantity=_number(r.get("quantity")),
               evidence=r.get("evidence"), confidence=r.get("confidence"))
    return out


def includes_of(p: dict) -> dict:
    v = p.get("includes")
    if isinstance(v, str):
        v = json.loads(v or "{}")
    v = v or {}
    return {k: v.get(k) for k in INCLUDE_KEYS}


def missing_fields(p: dict, rates: dict) -> list[tuple[str, str]]:
    """Trường còn thiếu để được tính: [(mã, câu hỏi)]. Rỗng = đủ."""
    inc, out = includes_of(p), []
    add = lambda code, q: out.append((code, q))
    if not p.get("price_orig") or p["price_orig"] <= 0:
        add("gia", "Giá là bao nhiêu?")
    if not p.get("currency"):
        add("tien_te", "Giá tính bằng loại tiền nào?")
    elif p["currency"] != "VND" and p["currency"] not in rates:
        add("ty_gia", f"Tỷ giá {p['currency']}/VND là bao nhiêu? (nhập bằng 'kaiwos price rate set')")
    if not (p.get("vendor") or p.get("model")):
        add("hang_model", "Thiết bị của hãng nào, model gì?")
    if not p.get("unit"):
        add("don_vi", "Đơn giá tính theo đơn vị nào?")
    if not p.get("scope_level"):
        add("pham_vi", "Giá là của cảm biến đơn lẻ, một bộ, một trạm hay cả hệ thống?")
    for k in ("phu_kien", "lap_dat"):
        if inc[k] is None:
            add(k, f"Giá có gồm {INCLUDE_KEYS[k]} không?")
    if p.get("vat_included") is None:
        add("vat", "Giá đã gồm VAT chưa, thuế suất bao nhiêu?")
    if not (p.get("price_date") or p.get("year")):
        add("ngay", "Giá tại thời điểm nào?")
    return out


def conflict_reason(p: dict) -> str | None:
    """Mâu thuẫn trong chính một bản ghi: trích dẫn nêu ngoại tệ mà bản ghi ghi VNĐ."""
    ev = (p.get("evidence") or "").upper()
    if p.get("currency") == "VND" and re.search(r"\bUSD\b|US\$|\$|€|\bEUR", ev):
        return "Trích dẫn nêu ngoại tệ nhưng bản ghi ghi VNĐ"
    return None


def vat_basis(p: dict) -> tuple[str, float]:
    """(cơ sở VAT, hệ số nhân vào giá). Chỉ quy đổi khi nguồn nêu thuế suất."""
    if p.get("vat_included") == 0:
        return "chưa VAT", 1.0
    if p.get("vat_included") == 1:
        if p.get("vat_rate"):
            return "chưa VAT", 1 / (1 + p["vat_rate"])
        return "đã gồm VAT", 1.0
    return "chưa rõ VAT", 1.0


def group_key(p: dict) -> tuple:
    """Nhóm tương đương: cùng loại thiết bị, cùng phạm vi cung cấp, cùng đơn vị, cùng cơ sở VAT."""
    inc = includes_of(p)
    return (object_key(p["item_name"]), p.get("scope_level"), tuple(inc[k] for k in INCLUDE_KEYS),
            canon(p.get("unit")), vat_basis(p)[0])


def scope_text(p: dict) -> str:
    inc = includes_of(p)
    words = {True: "có", False: "không", None: "chưa rõ"}
    return "; ".join([SCOPE_LEVELS.get(p.get("scope_level"), "phạm vi chưa rõ")]
                     + [f"{label}: {words[inc[k]]}" for k, label in INCLUDE_KEYS.items()])


def evaluate(prices: list[dict], rates: dict) -> list[dict]:
    """Gắn giá quy đổi, giá dùng để so sánh và trạng thái cho từng bản ghi."""
    out = []
    for p in prices:
        p = dict(p)
        cur = p.get("currency")
        rate = 1.0 if cur == "VND" else (rates.get(cur) or {}).get("rate") if cur else None
        p["fx_rate"] = None if cur in (None, "VND") else rate
        p["price_vnd"] = p["price_orig"] * rate if rate and p.get("price_orig") else None
        basis, factor = vat_basis(p)
        p["vat_basis"], p["compare_price"] = basis, p["price_vnd"] * factor if p["price_vnd"] else None
        p["missing"] = missing_fields(p, rates)
        reason = conflict_reason(p)
        p["conflict_note"] = reason or ""
        p["status"] = "MAU_THUAN" if reason else "THAM_KHAO" if p["missing"] or p.get("confidence") == "Thấp" \
            else "DUNG_DUOC"
        out.append(p)
    # hai nguồn khác nhau nêu hai giá cho cùng một đối tượng, cùng ngày, cùng số lượng -> chờ người quyết
    seen: dict[tuple, list[dict]] = {}
    for p in out:
        if p["status"] == "DUNG_DUOC" and p.get("vendor") and p.get("model") and p.get("price_date"):
            key = (canon(p["vendor"]), canon(p["model"]), group_key(p), p["price_date"], p.get("quantity"),
                   p.get("price_kind"))
            seen.setdefault(key, []).append(p)
    for group in seen.values():
        if len({round(x["compare_price"]) for x in group}) > 1 and len({x["source_id"] for x in group}) > 1:
            for x in group:
                x["status"], x["conflict_note"] = "MAU_THUAN", "Các nguồn nêu giá khác nhau cho cùng một đối tượng"
    return out


def samples(group: list[dict]) -> list[float]:
    """Một mức giá lặp lại (chép cùng tài liệu, thiết bị chính và dự phòng) chỉ là một mẫu."""
    seen = {(round(p["compare_price"]), canon(p.get("vendor")), canon(p.get("model")), p.get("price_date")):
            p["compare_price"] for p in group}
    return sorted(seen.values())
