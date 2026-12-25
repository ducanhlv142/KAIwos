"""Nhà thầu: chỉ so về GIÁ từ các gói đã trúng (kỹ thuật thì so theo hãng sản xuất, xem hang.py). Không gọi LLM."""
from __future__ import annotations

import statistics
from pathlib import Path

from kaiwos.db import Database
from kaiwos.pricing.records import canon
from kaiwos.writers import Col, Meta, SheetSpec, write_xlsx

_VERSION = "nha thau v1"


def packages(db: Database, project: str | None = None) -> list[dict]:
    """Mỗi gói đã trúng một dòng; thiếu giá thì để trống. project=None: gộp mọi dự án, bỏ gói trùng."""
    out, seen = [], set()
    for t in db.tenders(project):
        who = (t.get("winner") or "").strip()
        if not who:
            continue
        key = (canon(who), canon(t["package_name"]), t.get("award_price"))
        if key in seen:
            continue
        seen.add(key)
        price, award = t.get("package_price"), t.get("award_price")
        cut = (price - award) / price if price and award and 0 < award <= price else None
        out.append({"name": who, "package": t["package_name"], "package_price": price or None, "award_price": award or None,
                    "cut": cut, "currency": t.get("currency") or "VND", "date": (t.get("approval_date") or "")[:10],
                    "verified": "Có" if t.get("confidence") != "Thấp" else "Chưa",
                    "source": t.get("url") or t.get("file_path") or f"nguồn số {t['source_id']}"})
    return out


def summary(rows: list[dict]) -> list[dict]:
    """Mỗi nhà thầu một dòng: số gói, giá trúng, mức giảm giá; không đủ số liệu thì để trống."""
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(canon(r["name"]), []).append(r)
    out = []
    for items in by.values():
        won = [r["award_price"] for r in items if r["award_price"] and r["currency"] == "VND"]
        cuts = [r["cut"] for r in items if r["cut"] is not None]
        out.append({"name": items[0]["name"], "won": len(items), "low": min(won, default=None), "high": max(won, default=None),
                    "cut": statistics.median(cuts) if cuts else None, "cut_n": len(cuts),
                    "last": max(r["date"] for r in items)})
    return sorted(out, key=lambda r: (-r["won"], r["name"]))


SUMMARY_COLS = [Col("Nhà thầu", "name", width=44), Col("Số gói đã trúng", "won", "int", 14),
                Col("Giá trúng thấp nhất", "low", "vnd", 20), Col("Giá trúng cao nhất", "high", "vnd", 20),
                Col("Mức giảm giá (trung vị)", "cut", "pct", 16), Col("Số gói tính được mức giảm", "cut_n", "int", 16),
                Col("Gói gần nhất", "last", width=13)]
PACKAGE_COLS = [Col("Nhà thầu", "name", width=40), Col("Gói thầu", "package", width=60),
                Col("Giá gói thầu", "package_price", "vnd", 18), Col("Giá trúng", "award_price", "vnd", 18),
                Col("Mức giảm", "cut", "pct", 11), Col("Ngày", "date", width=12), Col("Đã kiểm chứng", "verified", width=13),
                Col("Nguồn", "source", "link", 55)]
NOTE = "Các gói khác nhau về phạm vi nên giá chỉ để tham khảo; ô trống là chưa tìm được giá công khai."


def sheets(rows: list[dict]) -> list[SheetSpec]:
    return [SheetSpec("Nha_thau_gia", SUMMARY_COLS, summary(rows), title="Nhà thầu: so về giá", note=NOTE),
            SheetSpec("Goi_da_trung", PACKAGE_COLS, rows, title="Các gói đã trúng")]


def book(out_dir: Path, db: Database) -> Path:
    return write_xlsx(Path(out_dir) / "Gia_nha_thau.xlsx", sheets(packages(db)),
                      Meta(project="Dùng chung", prompt_version=_VERSION))
