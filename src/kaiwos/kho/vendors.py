"""Một hãng một tên: gộp các cách viết ("All Weather, Inc.", "allweatherinc", "AWI"), hãng nào là đối thủ của hãng nào."""
from __future__ import annotations

import re
from functools import lru_cache
from urllib.parse import urlparse

import yaml

from kaiwos.config import ROOT

LIST_PATH = ROOT / "config" / "hang_san_xuat.yaml"
ALL = yaml.safe_load(LIST_PATH.read_text(encoding="utf-8"))["hang"]
_LEGAL = {"inc", "ltd", "limited", "pvt", "oy", "oyj", "co", "corp", "corporation", "company", "llc", "gmbh", "plc", "ag"}
_LOOKUP = {alias: v["ten"] for v in ALL for alias in v["ten_khac"]}
_BY_NAME = {v["ten"]: v for v in ALL}
BIG = [v["ten"] for v in ALL if v["nhom"] == 1]


def _plain(text: str) -> str:
    words = re.sub(r"[^\w]+", " ", text.lower().replace("&", " and ")).split()
    while len(words) > 1 and words[-1] in _LEGAL:
        words.pop()
    return " ".join(words)


@lru_cache(maxsize=4096)
def name(raw: str | None) -> str | None:
    """Tên dùng chung của hãng; hãng chưa biết thì giữ nguyên chữ, chỉ bỏ đuôi pháp lý."""
    text = " ".join(str(raw or "").split())
    if not text:
        return None
    for part in (text, re.sub(r"\([^)]*\)", " ", text), *re.findall(r"\(([^)]*)\)", text)):
        if found := _LOOKUP.get(_plain(part)):
            return found
    words = text.split(" ")
    while len(words) > 1 and re.sub(r"[^\w]", "", words[-1]).lower() in _LEGAL:
        words.pop()
    return " ".join(words).rstrip(" ,")


def same(a: str | None, b: str | None) -> bool:
    return bool(name(a)) and (name(a) or "").lower() == (name(b) or "").lower()


def from_url(url: str | None) -> str | None:
    """Hãng của trang chính hãng (docs.vaisala.com -> Vaisala); trang khác thì không đoán."""
    labels = (urlparse(url or "").hostname or "").lower().split(".")
    return next((_LOOKUP[_plain(x)] for x in labels[-2:-1] if len(x) >= 5 and _plain(x) in _LOOKUP), None)


def in_text(text: str | None) -> str | None:
    """Hãng được nêu tên trong một dòng mô tả ("Vaisala WMT700 Wind Sensor"); nêu từ hai hãng trở lên thì không đoán."""
    flat = f" {_plain(text or '')} "
    found = {maker for alias, maker in _LOOKUP.items() if (len(alias) >= 5 or alias == "awi") and f" {alias} " in flat}
    return found.pop() if len(found) == 1 else None


def company(raw: str | None) -> str | None:
    """Công ty đứng sau hãng: AWI thuộc ADB SAFEGATE nên hai tên này không phải đối thủ của nhau."""
    known = name(raw)
    return _BY_NAME.get(known, {}).get("thuoc") or known


def rivals(mine: str | None, device_type: str | None = None) -> list[str]:
    """Hãng nên đem ra so: nhóm hệ thống AWOS trước, rồi hãng chuyên loại cảm biến này."""
    out = [v["ten"] for v in ALL if v["nhom"] == 1]
    out += [v["ten"] for v in ALL if v["nhom"] in (2, 3) and device_type in (v.get("thiet_bi") or [])]
    return [v for v in out if company(v) != company(mine)]


def with_products(vendor: str) -> str:
    """'Vaisala (CL31, PWD…)' để câu tìm datasheet trúng dòng sản phẩm."""
    known = _BY_NAME.get(name(vendor), {}).get("san_pham")
    return f"{vendor} ({', '.join(known)})" if known else vendor


def model(raw: str | None, vendor: str | None) -> str | None:
    """'Model 2040' và 'HP Z2 Tower' (hãng HP) -> '2040', 'Z2 Tower'. Không đổi phần còn lại của ký hiệu."""
    text = " ".join(str(raw or "").split())
    text = re.sub(r"^model\s+(?=\S)", "", text, flags=re.I)
    first, _, rest = text.partition(" ")
    if rest and vendor and name(first) == vendor and first.lower() in _LOOKUP:
        text = rest
    return text or None
