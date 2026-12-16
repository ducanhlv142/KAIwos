"""Tỷ giá: lấy giá bán ra của Vietcombank tại thời điểm chạy; người dùng sửa tay được và bản sửa được giữ.

Giá trong CSDL luôn là GIÁ GỐC kèm loại tiền; giá quy đổi tính lúc xuất file theo bảng tỷ giá hiện hành.
"""
from __future__ import annotations

from datetime import date, datetime

VCB_URL = "https://www.vietcombank.com.vn/api/exchangerates?date={day}"
_ALIASES = {"VNĐ": "VND", "VND": "VND", "ĐỒNG": "VND", "DONG": "VND", "Đ": "VND", "₫": "VND",
            "USD": "USD", "US$": "USD", "$": "USD", "EUR": "EUR", "EURO": "EUR", "€": "EUR"}


def currency_code(value) -> str | None:
    """Chuẩn hoá mã tiền tệ; không nêu -> None (không được tự coi là VNĐ)."""
    s = str(value or "").strip().upper()
    if not s:
        return None
    return _ALIASES.get(s, s)


def fetch_vcb(day: date, client=None) -> dict[str, float]:
    """{mã tiền: tỷ giá bán ra} của ngày `day` từ Vietcombank."""
    from kaiwos.collectors.web import make_http_client

    own = client is None
    client = client or make_http_client()
    try:
        r = client.get(VCB_URL.format(day=day.isoformat()), timeout=30)
        r.raise_for_status()
        out = {}
        for row in r.json().get("Data") or []:
            try:
                sell = float(str(row.get("sell", "")).replace(",", ""))
            except ValueError:
                continue
            if sell > 0:
                out[str(row.get("currencyCode", "")).upper()] = sell
        return out
    finally:
        if own:
            client.close()


def rates(db) -> dict[str, dict]:
    return {r["currency"]: dict(r) for r in db.conn.execute("SELECT * FROM fx_rates")}


def _save(db, currency: str, rate: float, day: str, source: str, manual: int) -> None:
    db.conn.execute("INSERT INTO fx_rates(currency,rate,rate_date,source,manual,updated_at) VALUES (?,?,?,?,?,?) "
                    "ON CONFLICT(currency) DO UPDATE SET rate=excluded.rate, rate_date=excluded.rate_date, "
                    "source=excluded.source, manual=excluded.manual, updated_at=excluded.updated_at",
                    (currency, rate, day, source, manual, datetime.now().isoformat(timespec="seconds")))
    db.conn.commit()


def set_rate(db, currency: str, rate: float, note: str = "người dùng nhập", day: date | None = None) -> None:
    code = currency_code(currency)
    if not code or code == "VND" or rate <= 0:
        raise ValueError("Cần mã ngoại tệ và tỷ giá lớn hơn 0")
    _save(db, code, float(rate), (day or date.today()).isoformat(), note, 1)


def clear_manual(db, currency: str) -> None:
    """Bỏ tỷ giá sửa tay: lần chạy sau lấy lại của Vietcombank."""
    db.conn.execute("DELETE FROM fx_rates WHERE currency=?", (currency_code(currency),))
    db.conn.commit()


def refresh(db, currencies: set[str], day: date | None = None) -> list[str]:
    """Cập nhật tỷ giá VCB cho các loại tiền đang dùng (trừ loại đã sửa tay). Trả danh sách cảnh báo."""
    have = rates(db)
    need = sorted(c for c in currencies if c and c != "VND" and not have.get(c, {}).get("manual"))
    if not need:
        return []
    day = day or date.today()
    try:
        got = fetch_vcb(day)
    except Exception as e:  # noqa: BLE001 - mất mạng thì dùng tỷ giá đã lưu và nói rõ
        old = [f"{c} ngày {have[c]['rate_date']}" for c in need if c in have]
        return [f"Không lấy được tỷ giá Vietcombank ({type(e).__name__}); "
                + (f"dùng tỷ giá đã lưu: {', '.join(old)}" if old else f"chưa quy đổi được {', '.join(need)}")]
    for c in need:
        if c in got:
            _save(db, c, got[c], day.isoformat(), "Vietcombank, tỷ giá bán ra", 0)
    missing = [c for c in need if c not in got]
    return [f"Vietcombank không công bố tỷ giá {', '.join(missing)}: nhập tay bằng 'kaiwos price rate set'"] \
        if missing else []
