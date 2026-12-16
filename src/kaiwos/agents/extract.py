"""Trích xuất bản ghi giá từ tài liệu bằng LLM, có kiểm chứng bằng chứng nguyên văn."""
from __future__ import annotations

import re

from kaiwos.llm import LLMClient, LLMError

CATEGORIES = ["cảm biến gió", "nhiệt độ - độ ẩm", "khí áp", "lượng mưa", "tầm nhìn/RVR", "ánh sáng nền",
              "present weather", "ceilometer", "phát hiện giông sét", "bộ thu thập dữ liệu", "máy chủ/máy tính",
              "màn hình hiển thị", "phần mềm", "truyền dẫn", "UPS", "nguồn/ắc quy", "chống sét", "cột", "tủ",
              "phụ kiện", "lắp đặt", "đào tạo", "bảo hành", "khác"]

CHUNK_CHARS = 30000

_PROMPT = """Dưới đây là nội dung tài liệu nguồn ({source}). Trích xuất MỌI gói thầu/hợp đồng AWOS hoặc hạng mục \
thiết bị khí tượng hàng không có giá. Trả JSON dạng:
{{"tenders": [{{"package_name": str, "owner": str|null, "airport": str|null, "notice_no": str|null,
 "procurement_form": str|null, "method": str|null, "package_price": number|null, "award_price": number|null,
 "vat_included": bool|null, "currency": "VND"|..., "winner": str|null, "joint_venture": str|null,
 "equipment_brand": str|null, "scope": str|null, "scope_stations": int|null, "approval_date": "YYYY-MM-DD"|null,
 "evidence": "trích nguyên văn", "confidence": "Cao|Trung bình|Thấp", "confidence_reason": str, "notes": str|null}}],
 "unit_prices": [{{"category": một trong {cats}, "item_name": str, "unit": str, "price": number,
 "currency": "VND"|"USD"|"EUR"|null, "vat_included": bool|null, "vat_rate": number|null,
 "vendor": str|null, "model": str|null, "part_number": str|null, "version": str|null,
 "scope_level": "cam_bien"|"bo"|"tram"|"he_thong"|null,
 "includes": {{"phu_kien": bool|null, "phan_mem": bool|null, "license": bool|null, "lap_dat": bool|null,
              "dao_tao": bool|null, "bao_hanh": bool|null}},
 "price_kind": "goi_thau"|"trung_thau"|"hop_dong"|"bao_gia"|"niem_yet"|null, "price_date": "YYYY-MM-DD"|null,
 "year": int|null, "quantity": number|null, "delivery_terms": str|null, "location": "trang/bảng/dòng"|null,
 "evidence": "trích nguyên văn", "confidence": "Cao|Trung bình|Thấp", "notes": str|null}}]}}
Với đơn giá: chỉ điền điều tài liệu NÊU RÕ, còn lại để null (không suy ra model từ tên nhóm, không suy ra VAT hay
phạm vi). "price" là số gốc theo "currency"; KHÔNG tự quy đổi.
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
