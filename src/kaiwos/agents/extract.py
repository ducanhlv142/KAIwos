"""Trích xuất bản ghi giá từ tài liệu bằng LLM, có kiểm chứng bằng chứng nguyên văn."""
from __future__ import annotations

import re

from kaiwos.llm import LLMClient, LLMError

CATEGORIES = ["cảm biến gió", "nhiệt độ - độ ẩm", "khí áp", "lượng mưa", "tầm nhìn/RVR", "present weather",
              "ceilometer", "phần mềm", "hiển thị/máy tính", "truyền dẫn", "UPS/nguồn", "chống sét",
              "cột/tủ/phụ kiện", "lắp đặt", "đào tạo", "bảo hành", "khác"]

CHUNK_CHARS = 30000

_PROMPT = """Dưới đây là nội dung tài liệu nguồn ({source}). Trích xuất MỌI gói thầu/hợp đồng AWOS hoặc hạng mục \
thiết bị khí tượng hàng không có giá. Trả JSON dạng:
{{"tenders": [{{"package_name": str, "owner": str|null, "airport": str|null, "notice_no": str|null,
 "procurement_form": str|null, "method": str|null, "package_price": number|null, "award_price": number|null,
 "vat_included": bool|null, "currency": "VND"|..., "winner": str|null, "joint_venture": str|null,
 "equipment_brand": str|null, "scope": str|null, "scope_stations": int|null, "approval_date": "YYYY-MM-DD"|null,
 "evidence": "trích nguyên văn", "confidence": "Cao|Trung bình|Thấp", "confidence_reason": str, "notes": str|null}}],
 "unit_prices": [{{"category": một trong {cats}, "item_name": str, "unit": str, "price_vnd": number,
 "vat_included": bool|null, "year": int|null, "evidence": "trích nguyên văn", "confidence": "Cao|Trung bình|Thấp",
 "notes": str|null}}]}}
Nếu tài liệu không có dữ liệu giá phù hợp, trả {{"tenders": [], "unit_prices": []}}.

--- TÀI LIỆU ---
{text}
"""


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def chunk_text(text: str, size: int = CHUNK_CHARS) -> list[str]:
    parts, cur = [], ""
    for para in text.split("\n"):
        if len(cur) + len(para) > size and cur:
            parts.append(cur)
            cur = ""
        cur += para + "\n"
    if cur.strip():
        parts.append(cur)
    return parts


def verify_evidence(record: dict, source_text: str) -> dict:
    """Bằng chứng phải xuất hiện nguyên văn trong tài liệu; nếu không -> hạ mức tin cậy xuống Thấp."""
    ev = record.get("evidence") or ""
    if ev and _squash(ev) in _squash(source_text):
        return record
    record = dict(record)
    record["confidence"] = "Thấp"
    note = "Bằng chứng không khớp nguyên văn tài liệu – cần kiểm tra tay"
    record["notes"] = f"{record['notes']}; {note}" if record.get("notes") else note
    record["_evidence_unverified"] = True
    return record


def extract_records(llm: LLMClient, text: str, source: str, system: str = "") -> tuple[list[dict], list[dict]]:
    tenders, prices = [], []
    for chunk in chunk_text(text):
        data = llm.complete_json(_PROMPT.format(source=source, cats=CATEGORIES, text=chunk), system=system,
                                 max_tokens=8000)
        if not isinstance(data, dict):
            raise LLMError("LLM không trả về object JSON")
        tenders += [verify_evidence(r, text) for r in data.get("tenders") or []]
        prices += [verify_evidence(r, text) for r in data.get("unit_prices") or []]
    return tenders, prices
