"""Chuẩn hoá giá & thống kê cho Agent 1 (CLAUDE.md mục 5)."""
from __future__ import annotations

import statistics


def to_vnd(amount: float | None, currency: str = "VND", fx_rate: float | None = None) -> float | None:
    """Quy về VNĐ. Ngoại tệ bắt buộc có tỷ giá (ngày phê duyệt) – không tự đoán."""
    if amount is None:
        return None
    if currency.upper() == "VND":
        return float(amount)
    if not fx_rate:
        raise ValueError(f"Thiếu tỷ giá {currency}->VND (cần tỷ giá ngày phê duyệt kèm nguồn)")
    return float(amount) * fx_rate


def vat_split(price: float | None, included: bool | None, rate: float = 0.08) -> dict:
    """Tách giá trước/sau VAT. included=None (chưa rõ) -> không suy diễn, trả về cả hai là None."""
    if price is None or included is None:
        return {"before_vat": None, "after_vat": None, "estimated": False}
    if included:
        return {"before_vat": price / (1 + rate), "after_vat": price, "estimated": True}
    return {"before_vat": price, "after_vat": price * (1 + rate), "estimated": True}


def per_station(price: float | None, stations: int | None) -> float | None:
    if price is None or not stations:
        return None
    return price / stations


def adjust_index(price: float, index_from: float, index_to: float) -> float:
    """Quy đổi theo chỉ số giá (mặc định tắt trong settings)."""
    return price * index_to / index_from


def describe(values: list[float]) -> dict | None:
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    return {"min": v[0], "median": statistics.median(v), "max": v[-1], "n": len(v)}


def iqr_outliers(values: list[float], k: float = 1.5) -> list[int]:
    """Chỉ số các giá trị ngoại lai theo IQR (cần >=4 mẫu mới đủ tin cậy)."""
    if len(values) < 4:
        return []
    q = statistics.quantiles(values, n=4, method="inclusive")
    lo, hi = q[0] - k * (q[2] - q[0]), q[2] + k * (q[2] - q[0])
    return [i for i, x in enumerate(values) if x < lo or x > hi]


def comparable_group(tenders: list[dict], stations: int | None = None) -> list[dict]:
    """Chỉ giữ gói có phạm vi tương đương. Gói khác phạm vi / chưa rõ phạm vi bị đánh dấu không so sánh."""
    out = []
    for t in tenders:
        t = dict(t)
        s = t.get("scope_stations")
        if stations is not None and s != stations:
            t["comparable"] = 0
            t["comparable_note"] = (f"Không so sánh trực tiếp: phạm vi {s} trạm khác {stations} trạm"
                                    if s else "Không so sánh trực tiếp: chưa rõ số trạm")
        out.append(t)
    return out
