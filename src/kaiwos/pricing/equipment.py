"""Nhận diện LOẠI thiết bị từ tên hạng mục, để ghép bảng kê với đơn giá hợp đồng đặt tên khác nhau.

Cố ý chặt: phụ kiện (cột, gá, tủ, cáp, bộ kiểm tra, phần mềm...) và dòng tiêu đề nhóm không được nhận là thiết bị,
thà để "Cần báo giá hãng" còn hơn gán nhầm giá.
"""
from __future__ import annotations

import re
import unicodedata

_ACCESSORY = ("bộ gá", "cột", "tủ", "cáp", "vật tư", "bộ kiểm tra", "phần mềm", "kim thu", "ắc quy", "ăcquy",
              "accu", "phụ kiện", "hệ thống chống sét", "giá đỡ", "*")

# Thứ tự quan trọng: mẫu cụ thể đứng trước.
_PATTERNS: list[tuple[str, str]] = [
    ("lightning", r"(phát hiện|cảnh báo|đo) (giông|dông) sét"),
    ("wind", r"^(thiết bị|cảm biến) đo (hướng (và )?(tốc độ )?)?gió|^(thiết bị|cảm biến) đo (tốc độ (và )?hướng )?gió"),
    ("visibility_pw", r"^(thiết bị|cảm biến) đo tầm nhìn.*(thời tiết hiện tại|hiện tượng thời tiết)"),
    ("luminance", r"^(thiết bị đo|cảm biến( đo)?) ánh sáng nền"),
    ("visibility", r"^(thiết bị|cảm biến) đo tầm nhìn(?!.*ánh sáng nền)"),
    ("temp_humidity", r"^(thiết bị|cảm biến) đo nhiệt độ (và |- )?độ ẩm"),
    ("pressure", r"^(thiết bị|cảm biến)( đo)? (áp suất khí quyển|khí áp)"),
    ("rain", r"^(thiết bị|cảm biến) đo (lượng )?mưa"),
    ("ceilometer", r"^(thiết bị|cảm biến) đo (độ cao )?(chân )?mây|^ceilometer"),
    ("logger", r"^(bộ thu thập( xử lý)? (dữ liệu|số liệu)( \()?\s*(data ?logger)|data ?logger)"),
    ("central_server", r"^hệ thống (xử lý )?(dữ liệu|số liệu) trung tâm(?!.*phần mềm)"),
    ("wireless", r"^hệ thống truyền (dữ liệu|số liệu) không dây"),
]


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", name)).strip().lower()


def is_group_header(name: str) -> bool:
    """Dòng 'X và phụ kiện. Bao gồm:' chỉ là tiêu đề của các dòng con (tránh tính trùng)."""
    return bool(re.search(r"(bao gồm|mỗi \w+ gồm)\s*:?\s*$", _norm(name)))


def equipment_key(name: str) -> str | None:
    n = _norm(name)
    if not n or is_group_header(n) or n.startswith(_ACCESSORY):
        return None
    for key, pat in _PATTERNS:
        if re.search(pat, n):
            return key
    return None


def has_child_of_same_kind(rows: list[dict], i: int) -> bool:
    """Dòng cha (STT '1') có dòng con '1.x' cùng loại thiết bị -> chỉ tính giá ở dòng con."""
    stt, key = str(rows[i].get("stt") or ""), equipment_key(rows[i]["item"])
    if not stt or not key:
        return False
    for r in rows[i + 1:]:
        if not str(r.get("stt") or "").startswith(stt + ".") or r.get("airport") != rows[i].get("airport"):
            return False
        if equipment_key(r["item"]) == key:
            return True
    return False
