"""Collector web cho nguồn công khai. Không vượt captcha, không đăng nhập: bị chặn -> ghi log, bỏ qua."""
from __future__ import annotations

import hashlib
import re
import time
import urllib.robotparser
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import httpx

from kaiwos.agents.extract import extract_records
from kaiwos.db import Database
from kaiwos.llm import LLMClient, LLMError
from kaiwos.pricing import records
from kaiwos.readers import read_any

UA = "KAIwos/0.1 (nghien cuu gia dau thau noi bo; khong cao hang loat)"
_BLOCK = re.compile(r"captcha|recaptcha|hcaptcha|cf-challenge|access denied|just a moment", re.I)
_LOGIN = re.compile(r"đăng nhập|dang nhap|sign in|log in", re.I)


# Nguồn chính thức mới được giữ mức tin cậy "Cao"; báo chí / trang tổng hợp tối đa "Trung bình".
_OFFICIAL = ("gov.vn", "vatm.vn", "acv.vn", "vietnamairport.vn")


def is_official(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in _OFFICIAL)


def _cap_confidence(record: dict, url: str) -> dict:
    record.pop("_evidence_unverified", None)
    if record.get("confidence") == "Cao" and not is_official(url):
        record["confidence"] = "Trung bình"
        note = "Nguồn không phải trang chính thức"
        record["notes"] = f"{record['notes']}; {note}" if record.get("notes") else note
    return record


@dataclass
class FetchResult:
    url: str
    ok: bool
    text: str = ""
    raw_path: Path | None = None
    reason: str = ""


def classify_block(status: int, html: str, text: str) -> str:
    """Trả lý do bị chặn/không dùng được, hoặc '' nếu trang đọc được."""
    if status in (401, 403, 429):
        return f"HTTP {status} (bị chặn hoặc cần đăng nhập)"
    if status >= 400:
        return f"HTTP {status}"
    if _BLOCK.search(html[:20000]):
        return "Trang yêu cầu captcha/kiểm tra bot – không vượt, cần người dùng tự tải file vào input/manual/"
    if len(text) < 300:
        return ("Nội dung quá ít (trang tải bằng JavaScript hoặc cần đăng nhập) – cần người dùng tự tải file"
                if _LOGIN.search(html) or "<script" in html else "Nội dung quá ít")
    return ""


def make_http_client() -> httpx.Client:
    """Xác minh chứng chỉ bằng kho của hệ điều hành (như trình duyệt): nhiều trang .vn thiếu chứng chỉ trung gian.
    Vẫn kiểm tra đầy đủ, KHÔNG tắt xác minh."""
    import ssl

    import truststore

    return httpx.Client(headers={"User-Agent": UA}, verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT))


def robots_allowed(url: str, client: httpx.Client) -> bool:
    p = urlparse(url)
    rp = urllib.robotparser.RobotFileParser()
    try:
        r = client.get(f"{p.scheme}://{p.netloc}/robots.txt", timeout=10)
        if r.status_code >= 400:
            return True
        rp.parse(r.text.splitlines())
    except httpx.HTTPError:
        return True
    return rp.can_fetch(UA, url)


MAX_BYTES = 30 * 1024 * 1024


class _TooBig(Exception):
    pass


def _download(url: str, client: httpx.Client, max_bytes: int) -> tuple[int, str, bytes, str]:
    """(mã HTTP, content-type, nguyên byte, bộ mã chữ). Dừng ngay khi vượt giới hạn, không tải hết."""
    with client.stream("GET", url, timeout=60, follow_redirects=True) as r:
        data = bytearray()
        for block in r.iter_bytes():
            data += block
            if len(data) > max_bytes:
                raise _TooBig
        return r.status_code, r.headers.get("content-type", "").lower(), bytes(data), r.encoding or "utf-8"


def _raw_name(url: str, ext: str) -> str:
    """Tên file gốc: dễ đọc, kèm mã băm của URL để hai trang khác nhau không ghi đè nhau."""
    stem = re.sub(r"[^A-Za-z0-9]+", "_", urlparse(url).netloc + urlparse(url).path).strip("_")[:70]
    return f"{stem}_{hashlib.sha1(url.encode()).hexdigest()[:8]}{ext}"


def fetch_page(url: str, client: httpx.Client, raw_dir: Path, max_bytes: int = MAX_BYTES) -> FetchResult:
    """Tải một trang HTML hoặc tài liệu PDF, lưu nguyên byte, trả kèm phần chữ."""
    from bs4 import BeautifulSoup

    if not robots_allowed(url, client):
        return FetchResult(url, False, reason="robots.txt không cho phép truy cập tự động")
    try:
        status, ctype, body, encoding = _download(url, client, max_bytes)
    except _TooBig:
        return FetchResult(url, False, reason=f"Vượt giới hạn dung lượng tải {max_bytes // 1024 // 1024} MB – "
                                              "hãy tự tải rồi bỏ vào thư mục input/")
    except httpx.HTTPError as e:
        return FetchResult(url, False, reason=f"Lỗi kết nối: {e}")
    raw_dir = Path(raw_dir)
    if body[:5].startswith(b"%PDF") or "application/pdf" in ctype:
        if status >= 400:
            return FetchResult(url, False, reason=classify_block(status, "", ""))
        if not body[:5].startswith(b"%PDF"):
            return FetchResult(url, False, reason="Máy chủ báo là PDF nhưng nội dung không phải PDF")
        raw_dir.mkdir(parents=True, exist_ok=True)
        path = raw_dir / _raw_name(url, ".pdf")
        path.write_bytes(body)
        try:
            text = read_any(path).text
        except Exception as e:  # noqa: BLE001
            return FetchResult(url, False, raw_path=path, reason=f"Không đọc được PDF: {e}")
        if not text.strip():
            return FetchResult(url, False, raw_path=path, reason="PDF không có chữ đọc được (scan không OCR được)")
        return FetchResult(url, True, text=text, raw_path=path)
    if ctype and not any(t in ctype for t in ("html", "text", "xml")):
        return FetchResult(url, False, reason=f"Loại nội dung không xử lý: {ctype}")
    html = body.decode(encoding, errors="replace")
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    text = soup.get_text("\n", strip=True)
    reason = classify_block(status, html, text)
    if reason:
        return FetchResult(url, False, reason=reason)
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / _raw_name(url, ".html")
    path.write_bytes(body)
    return FetchResult(url, True, text=text, raw_path=path)


@dataclass
class WebReport:
    fetched: int = 0
    blocked: list[str] = field(default_factory=list)
    tenders: int = 0
    unit_prices: int = 0
    errors: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)      # đã thu thập từ trước


def collect_urls(db: Database, llm: LLMClient, project: str, urls: list[str], raw_dir: str | Path = "data/raw",
                 delay: float = 3.0, system: str = "", session_id: int | None = None,
                 client: httpx.Client | None = None) -> WebReport:
    from kaiwos.collectors.manual import _TENDER_KEYS

    rep, own = WebReport(), client is None
    client = client or make_http_client()
    try:
        for i, url in enumerate(urls):
            if i:
                time.sleep(delay)
            if db.conn.execute("SELECT 1 FROM sources WHERE url=?", (url,)).fetchone():
                rep.skipped.append(url)
                continue
            res = fetch_page(url, client, Path(raw_dir))
            if not res.ok:
                db.log_inaccessible(url, res.reason, project, session_id)
                rep.blocked.append(f"{url}: {res.reason}")
                continue
            rep.fetched += 1
            try:
                tenders, prices = extract_records(llm, res.text, url, system)
            except LLMError as e:                    # lỗi ở một trang không làm hỏng cả đợt; lần sau thử lại
                rep.errors.append(f"{url}: {e}")
                continue
            src = db.add_source(url=url, raw_path=str(res.raw_path), kind="web")
            for r in tenders:
                r = _cap_confidence(r, url)
                try:
                    db.add_tender(project, src, **{k: v for k, v in r.items() if k in _TENDER_KEYS and v is not None})
                    rep.tenders += 1
                except ValueError as e:
                    rep.errors.append(f"{url}: {e}")
            for r in prices:
                r = _cap_confidence(r, url)
                try:
                    db.add_price(project, src, **records.from_llm(r))
                    rep.unit_prices += 1
                except (ValueError, TypeError) as e:
                    rep.errors.append(f"{url}: {e}")
    finally:
        if own:
            client.close()
    return rep
