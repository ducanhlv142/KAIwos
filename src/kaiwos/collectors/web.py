"""Collector web cho nguồn công khai. Không vượt captcha, không đăng nhập: bị chặn -> ghi log, bỏ qua."""
from __future__ import annotations

import re
import time
import urllib.robotparser
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import httpx

from kaiwos.agents.extract import extract_records
from kaiwos.db import Database
from kaiwos.llm import LLMClient

UA = "KAIwos/0.1 (nghien cuu gia dau thau noi bo; khong cao hang loat)"
_BLOCK = re.compile(r"captcha|recaptcha|hcaptcha|cf-challenge|access denied|just a moment", re.I)
_LOGIN = re.compile(r"đăng nhập|dang nhap|sign in|log in", re.I)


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


def fetch_page(url: str, client: httpx.Client, raw_dir: Path) -> FetchResult:
    from bs4 import BeautifulSoup

    if not robots_allowed(url, client):
        return FetchResult(url, False, reason="robots.txt không cho phép truy cập tự động")
    try:
        r = client.get(url, timeout=30, follow_redirects=True)
    except httpx.HTTPError as e:
        return FetchResult(url, False, reason=f"Lỗi kết nối: {e}")
    soup = BeautifulSoup(r.text, "lxml")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    text = soup.get_text("\n", strip=True)
    reason = classify_block(r.status_code, r.text, text)
    if reason:
        return FetchResult(url, False, reason=reason)
    raw_dir.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9]+", "_", urlparse(url).netloc + urlparse(url).path)[:80] + ".html"
    path = raw_dir / name
    path.write_text(r.text, encoding="utf-8")
    return FetchResult(url, True, text=text, raw_path=path)


@dataclass
class WebReport:
    fetched: int = 0
    blocked: list[str] = field(default_factory=list)
    tenders: int = 0
    unit_prices: int = 0
    errors: list[str] = field(default_factory=list)


def collect_urls(db: Database, llm: LLMClient, project: str, urls: list[str], raw_dir: str | Path = "data/raw",
                 delay: float = 3.0, system: str = "", session_id: int | None = None,
                 client: httpx.Client | None = None) -> WebReport:
    from kaiwos.collectors.manual import _PRICE_KEYS, _TENDER_KEYS

    rep, own = WebReport(), client is None
    client = client or httpx.Client(headers={"User-Agent": UA})
    try:
        for i, url in enumerate(urls):
            if i:
                time.sleep(delay)
            res = fetch_page(url, client, Path(raw_dir))
            if not res.ok:
                db.log_inaccessible(url, res.reason, project, session_id)
                rep.blocked.append(f"{url}: {res.reason}")
                continue
            rep.fetched += 1
            src = db.add_source(url=url, raw_path=str(res.raw_path), kind="web")
            tenders, prices = extract_records(llm, res.text, url, system)
            for r in tenders:
                r.pop("_evidence_unverified", None)
                try:
                    db.add_tender(project, src, **{k: v for k, v in r.items() if k in _TENDER_KEYS and v is not None})
                    rep.tenders += 1
                except ValueError as e:
                    rep.errors.append(f"{url}: {e}")
            for r in prices:
                r.pop("_evidence_unverified", None)
                try:
                    db.add_unit_price(project, src, **{k: v for k, v in r.items() if k in _PRICE_KEYS and v is not None})
                    rep.unit_prices += 1
                except (ValueError, TypeError) as e:
                    rep.errors.append(f"{url}: {e}")
    finally:
        if own:
            client.close()
    return rep
