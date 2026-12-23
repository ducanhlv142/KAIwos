"""Người bổ sung phần còn thiếu của một mức giá. Chỉ điền ô trống, không sửa giá; luôn ghi ai nhập và căn cứ."""
from __future__ import annotations

import json
import re
from datetime import date

from kaiwos.db import Database
from kaiwos.pricing import records
from kaiwos.pricing.fx import currency_code

_COLUMNS = ("vendor", "model", "part_number", "currency", "unit", "scope_level", "vat_included", "vat_rate",
            "price_date", "price_kind", "quantity")
LABELS = {"vendor": "hãng", "model": "model", "part_number": "part number", "currency": "loại tiền", "unit": "đơn vị",
          "scope_level": "phạm vi", "vat_included": "VAT", "vat_rate": "thuế suất", "price_date": "thời điểm",
          "price_kind": "loại giá", "quantity": "số lượng", **records.INCLUDE_KEYS}


def _clean(name: str, value):
    if name == "scope_level" and value not in records.SCOPE_LEVELS:
        raise ValueError(f"Phạm vi không hợp lệ: {value}")
    if name == "price_kind" and value not in records.PRICE_KINDS:
        raise ValueError(f"Loại giá không hợp lệ: {value}")
    if name == "currency":
        value = currency_code(value)
        if not value:
            raise ValueError("Loại tiền không hợp lệ")
    if name == "price_date":
        value = str(value)
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Ngày phải theo dạng YYYY-MM-DD")
        date.fromisoformat(value)
    if name == "vat_included":
        value = int(bool(value))
    if name == "vat_rate" and not 0 <= float(value) < 1:
        raise ValueError("Thuế suất ghi dạng 0,08 cho 8%")
    return value.strip() if isinstance(value, str) else value


def fill(db: Database, price_id: int, values: dict, *, who: str, basis: str, verified: bool = False) -> list[str]:
    """Trả danh sách trường đã điền. verified: người nhập đã đối chiếu con số với bản gốc (trích dẫn OCR bị lệch)."""
    if not who.strip() or not basis.strip():
        raise ValueError("Phải ghi tên người nhập và căn cứ")
    unknown = set(values) - set(_COLUMNS) - set(records.INCLUDE_KEYS)
    if unknown:
        raise ValueError(f"Không nhập tay được: {', '.join(sorted(unknown))}")
    row = db.conn.execute("SELECT * FROM unit_prices WHERE id=?", (price_id,)).fetchone()
    if row is None:
        raise ValueError(f"Không có mức giá số {price_id}")
    row = dict(row)
    given = {k: v for k, v in values.items() if v not in (None, "")}
    update = {k: _clean(k, v) for k, v in given.items() if k in _COLUMNS and row[k] in (None, "")}
    includes = records.includes_of(row)
    extra = {k: bool(v) for k, v in given.items() if k in includes and includes[k] is None}
    done = [*update, *extra]
    if extra:
        update["includes"] = json.dumps({**includes, **extra})
    if verified and row["confidence"] == "Thấp":
        update["confidence"] = "Trung bình"
        done.append("confidence")
    if not done:
        return []
    what = ", ".join("đã đối chiếu số với bản gốc" if k == "confidence" else LABELS[k] for k in done)
    update["notes"] = "; ".join(filter(None, (row["notes"], f"{who.strip()} nhập tay ngày {date.today():%d/%m/%Y} "
                                                           f"({what}); căn cứ: {basis.strip()}")))
    update["edited_by"] = who.strip()
    with db._tx() as c:
        c.execute(f"UPDATE unit_prices SET {','.join(k + '=?' for k in update)} WHERE id=?", [*update.values(), price_id])
    return done
