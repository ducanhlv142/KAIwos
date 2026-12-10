"""Tự tìm nguồn giá AWOS trên web: Claude (chỉ có công cụ tìm/đọc web) đề xuất đường dẫn,
KAIwos tự tải lại từng trang (collectors.web) rồi mới trích số liệu có đối chiếu nguyên văn.

Câu lệnh gửi ra ngoài chỉ chứa từ khoá chung của ngành: không có tên dự án, giá, hồ sơ hay tên công ty người dùng.
"""
from __future__ import annotations

import ipaddress
from datetime import date
from urllib.parse import urlparse

from kaiwos.llm import LLMClient, LLMError
from kaiwos.llm.client import extract_json

DEFAULT_KEYWORDS = ["AWOS", "hệ thống quan trắc khí tượng tự động sân bay", "thiết bị khí tượng hàng không",
                    "RVR", "ceilometer"]
DEFAULT_VENDORS = ["Vaisala", "All Weather Inc.", "Campbell", "MicroStep-MIS", "Lufft", "Biral"]

_PROMPT = """Hãy dùng công cụ tìm kiếm web để tìm thông tin CÔNG KHAI về kết quả lựa chọn nhà thầu, kế hoạch lựa chọn \
nhà thầu, thông báo mời thầu hoặc hợp đồng liên quan hệ thống/thiết bị quan trắc khí tượng tự động tại sân bay Việt Nam, \
trong khoảng {start} đến {end}.

Từ khoá gợi ý: {keywords}. Hãng thiết bị: {vendors}.
Hãy thử nhiều truy vấn (theo từng cảng hàng không, theo chủ đầu tư như công ty quản lý bay, ACV; theo hãng).
Nguồn ưu tiên: muasamcong.mpi.gov.vn, trang tổng hợp đấu thầu, website chủ đầu tư, báo chí có nêu giá.
Không đăng nhập, không tìm cách vượt captcha hay tường phí.

Chỉ liệt kê đường dẫn bạn THỰC SỰ thấy trong kết quả tìm kiếm hoặc đã mở được; không tự đoán URL.
Trả về JSON, tối đa {limit} mục, mục có nêu giá xếp trước:
{{"candidates": [{{"url": str, "title": str, "has_price": bool, "why": "một câu"}}]}}"""


def public_url(url: str) -> bool:
    """Chỉ nhận http(s) tới máy chủ công khai (đường dẫn đến từ nội dung web nên không tin cậy)."""
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme not in ("http", "https") or "." not in host or p.username or p.password:
        return False
    if host == "localhost" or host.endswith((".local", ".localhost", ".internal", ".lan")):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return not host.replace(".", "").isdigit()


def build_prompt(years: int, as_of: date, keywords: list[str] | None, vendors: list[str] | None, limit: int) -> str:
    try:
        start = as_of.replace(year=as_of.year - years)
    except ValueError:   # 29/02
        start = as_of.replace(year=as_of.year - years, day=28)
    return _PROMPT.format(start=start.isoformat(), end=as_of.isoformat(), limit=limit,
                          keywords="; ".join(keywords or DEFAULT_KEYWORDS),
                          vendors=", ".join(vendors or DEFAULT_VENDORS))


def discover(llm: LLMClient, *, years: int = 3, as_of: date | None = None, keywords: list[str] | None = None,
             vendors: list[str] | None = None, limit: int = 20, skip: set[str] | None = None) -> list[dict]:
    """Danh sách {url, title, has_price, why} đã lọc trùng, lọc đường dẫn không hợp lệ và đã thu thập trước đó."""
    data = extract_json(llm.research(build_prompt(years, as_of or date.today(), keywords, vendors, limit)))
    items = data.get("candidates") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise LLMError("Kết quả tìm web không đúng định dạng")
    seen, out = set(skip or ()), []
    for c in items:
        url = str(c.get("url", "")).strip() if isinstance(c, dict) else ""
        if url and url not in seen and public_url(url):
            seen.add(url)
            out.append({"url": url, "title": str(c.get("title", ""))[:200],
                        "has_price": bool(c.get("has_price")), "why": str(c.get("why", ""))[:300]})
    return out[:limit]
