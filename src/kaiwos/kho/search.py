"""Tìm tài liệu công khai cho hai kho. Câu tìm kiếm chỉ chứa tên hãng, loại thiết bị, tên tiêu chuẩn công khai."""
from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import urlparse

from kaiwos.collectors.discover import public_url
from kaiwos.collectors.web import fetch_page, make_http_client
from kaiwos.db import Database
from kaiwos.llm import LLMClient

VENDORS = ["Vaisala", "ADB SAFEGATE", "All Weather Inc.", "Campbell Scientific", "MicroStep-MIS", "OTT HydroMet/Lufft",
           "Biral", "Thies Clima", "Gill", "R.M. Young"]
# trang chia sẻ tài liệu: không rõ quyền dùng, không tải
_SHARING = ("scribd.com", "academia.edu", "studocu.com", "manualslib.com", "yumpu.com", "slideshare.net")
# tiêu chuẩn chỉ tự tải từ nơi phát hành; ICAO/ISO có bản quyền nên người dùng tự nạp
_PUBLISHERS = ("faa.gov", "wmo.int", "gov.vn", "vatm.vn", "easa.europa.eu")

_EQUIPMENT = """Tìm datasheet hoặc user manual CÔNG KHAI (ưu tiên PDF trên trang chính hãng) của thiết bị khí tượng
sân bay. Hãng: {vendors}. Loại thiết bị: {device}. Tìm cả hãng khác nếu phù hợp.
Chỉ đưa đường dẫn bạn đã thấy thật, tối đa {limit}. Trả JSON: {"urls": [str]}"""
_STANDARDS = """Tìm bản CÔNG KHAI, do chính cơ quan phát hành đăng, của: FAA AC 150/5220-16 (AWOS), WMO-No. 8, quy định
của Việt Nam về bảo đảm khí tượng hàng không. Không lấy tài liệu có bản quyền phải mua.
Chỉ đưa đường dẫn bạn đã thấy thật, tối đa {limit}. Trả JSON: {"urls": [str]}"""


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def _in(host: str, domains) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def _collect(db, llm, prompt, kho_dir, allowed, client, delay, limit) -> tuple[list[Path], list[str], dict]:
    """(file đã tải, đường dẫn bị chặn kèm lý do, {file: URL})."""
    data = llm.complete_json_research(prompt)
    urls = [u for u in (data or {}).get("urls", []) if public_url(str(u))][:limit]
    own = client is None
    client = client or make_http_client()
    got, blocked, where = [], [], {}
    try:
        for i, url in enumerate(urls):
            if not allowed(_host(url)):
                blocked.append(f"{url}: nguồn không được tự tải (chia sẻ lại hoặc không phải nơi phát hành)")
                continue
            if db.conn.execute("SELECT 1 FROM documents WHERE url=?", (url,)).fetchone():
                continue
            if i and delay:
                time.sleep(delay)
            page = fetch_page(url, client, Path(kho_dir))
            if not page.ok:
                db.log_inaccessible(url, page.reason)
                blocked.append(f"{url}: {page.reason}")
                continue
            got.append(page.raw_path)
            where[page.raw_path.resolve()] = url
    finally:
        if own:
            client.close()
    return got, blocked, where


def equipment(db: Database, llm: LLMClient, kho_dir: Path, *, device: str = "tất cả loại cảm biến AWOS",
              vendors: list[str] | None = None, limit: int = 8, client=None, delay: float = 3.0):
    prompt = _EQUIPMENT.replace("{vendors}", ", ".join(vendors or VENDORS)).replace("{device}", device)
    return _collect(db, llm, prompt.replace("{limit}", str(limit)), kho_dir, lambda h: not _in(h, _SHARING),
                    client, delay, limit)


def standards(db: Database, llm: LLMClient, kho_dir: Path, *, limit: int = 6, client=None, delay: float = 3.0):
    return _collect(db, llm, _STANDARDS.replace("{limit}", str(limit)), kho_dir, lambda h: _in(h, _PUBLISHERS),
                    client, delay, limit)
