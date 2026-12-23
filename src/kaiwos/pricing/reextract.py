"""Bóc lại đơn giá cũ từ bản gốc đã lưu, và tìm bổ sung trên web cho chỗ còn hổng (giá có nguồn công khai)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from kaiwos.agents.extract import extract_records
from kaiwos.collectors.discover import public_url
from kaiwos.collectors.manual import _flat_text
from kaiwos.db import Database
from kaiwos.llm import LLMClient, LLMError
from kaiwos.pricing import fx, records
from kaiwos.readers import read_any


@dataclass
class Report:
    done: int = 0                 # số nguồn đã bóc lại
    prices: int = 0
    filled: int = 0               # số trường được bổ sung từ web
    lost: list[str] = field(default_factory=list)       # mất bản gốc -> vẫn là tham khảo
    errors: list[str] = field(default_factory=list)


def _stale_sources(db: Database, project: str) -> list[dict]:
    return [dict(r) for r in db.conn.execute(
        "SELECT DISTINCT s.* FROM sources s JOIN unit_prices u ON u.source_id=s.id "
        "WHERE u.project=? AND u.extract_version<? ORDER BY s.id", (project, records.EXTRACT_VERSION))]


def reextract(db: Database, llm: LLMClient, project: str, system: str = "") -> Report:
    """Xong nguồn nào ghi ngay nguồn đó, nên bị ngắt giữa chừng thì chạy lại là tiếp tục."""
    from kaiwos.collectors.web import _cap_confidence

    rep = Report()
    for src in _stale_sources(db, project):
        name = src["url"] or src["file_path"]
        if db.conn.execute("SELECT 1 FROM unit_prices WHERE source_id=? AND project=? AND edited_by IS NOT NULL",
                           (src["id"], project)).fetchone():
            rep.lost.append(f"{name}: có đơn giá đã nhập tay, giữ nguyên, không bóc lại")
            continue
        raw = Path(src["raw_path"]) if src["raw_path"] else None
        if raw is None or not raw.is_file():
            rep.lost.append(f"{name}: không còn bản gốc, đơn giá giữ ở mức tham khảo")
            continue
        try:
            text = _flat_text(read_any(raw))
            _, prices = extract_records(llm, text, Path(str(name)).name, system)
        except Exception as e:  # noqa: BLE001 - một nguồn lỗi không chặn nguồn khác
            rep.errors.append(f"{name}: {e}")
            continue
        old = [r[0] for r in db.conn.execute("SELECT id FROM unit_prices WHERE source_id=? AND project=?",
                                             (src["id"], project))]
        added = 0
        for r in prices:
            r.pop("_evidence_unverified", None)
            if src["url"]:
                r = _cap_confidence(r, src["url"])
            try:
                db.add_price(project, src["id"], **records.from_llm(r))
                added += 1
            except (ValueError, TypeError) as e:
                rep.errors.append(f"{name}: bỏ đơn giá '{r.get('item_name')}': {e}")
        if not added:
            rep.errors.append(f"{name}: không bóc được đơn giá nào, giữ bản ghi cũ")
            continue
        db.conn.executemany("DELETE FROM unit_prices WHERE id=?", [(i,) for i in old])
        db.conn.commit()
        rep.done += 1
        rep.prices += added
    return rep


# ---------- tìm bổ sung ----------
_FILLABLE = ("vendor", "model", "part_number", "version", "scope_level", "vat_included", "vat_rate", "price_date",
             "year", "price_kind", "quantity")
_ASK = """Trang công khai sau nêu giá thiết bị khí tượng sân bay: {url}
Các hạng mục còn thiếu thông tin:
{items}
Hãy tìm TÀI LIỆU GỐC công khai nói rõ các điểm thiếu đó (quyết định phê duyệt, thông báo mời thầu, hợp đồng công bố).
Chỉ đề xuất đường dẫn bạn đã thấy thật; không đoán. Trả JSON: {{"urls": [str]}}"""


def _gaps(db: Database, project: str, source_id: int) -> list[dict]:
    rows = records.evaluate([p for p in db.unit_prices(project) if p["source_id"] == source_id], fx.rates(db))
    return [p for p in rows if p["missing"]]


def _fill(db: Database, gaps: list[dict], found: list[dict]) -> int:
    """Chỉ điền ô đang trống, và chỉ khi tài liệu mới nêu đúng cùng thiết bị, cùng giá, cùng tiền tệ."""
    n = 0
    for p in gaps:
        for new in found:
            if (records.object_key(new["item_name"]) != records.object_key(p["item_name"])
                    or new["price_orig"] != p["price_orig"] or new["currency"] != p["currency"]):
                continue
            update = {k: new[k] for k in _FILLABLE if p.get(k) is None and new.get(k) is not None}
            inc, got = records.includes_of(p), new["includes"]
            extra = {k: got[k] for k in inc if inc[k] is None and got[k] is not None}
            if extra:
                update["includes"] = __import__("json").dumps({**inc, **extra})
            if update:
                update["notes"] = "; ".join(filter(None, (p.get("notes"), f"Bổ sung từ: {new['source_url']}")))
                db.conn.execute(f"UPDATE unit_prices SET {','.join(k + '=?' for k in update)} WHERE id=?",
                                [*update.values(), p["id"]])
                p.update({k: v for k, v in update.items()})
                n += len(update) - 1
    db.conn.commit()
    return n


def research(db: Database, llm: LLMClient, project: str, raw_dir: str | Path, rounds: int = 3, system: str = "",
             client=None, delay: float = 3.0) -> Report:
    """Chỉ tìm cho đơn giá lấy từ trang công khai: không đưa file nội bộ hay giá ra ngoài."""
    from kaiwos.collectors.web import fetch_page, make_http_client

    rep, own = Report(), client is None
    client = client or make_http_client()
    try:
        sources = [dict(r) for r in db.conn.execute(
            "SELECT DISTINCT s.* FROM sources s JOIN unit_prices u ON u.source_id=s.id "
            "WHERE u.project=? AND s.url IS NOT NULL", (project,))]
        for src in sources:
            done = db.conn.execute("SELECT COALESCE(MAX(round),0), GROUP_CONCAT(urls, ' ') FROM price_search "
                                   "WHERE source_id=?", (src["id"],)).fetchone()
            seen = {src["url"], *(done[1] or "").split()}
            for rnd in range(done[0] + 1, rounds + 1):
                gaps = _gaps(db, project, src["id"])
                if not gaps:
                    break
                asked = "\n".join(f"- {p['item_name']}: " + " ".join(q for _, q in p["missing"]) for p in gaps[:20])
                try:
                    data = llm.complete_json_research(_ASK.format(url=src["url"], items=asked), system)
                except LLMError as e:
                    rep.errors.append(f"{src['url']}: {e}")
                    break
                urls = [u for u in (data or {}).get("urls", []) if public_url(str(u)) and u not in seen][:5]
                seen.update(urls)
                found = []
                for i, url in enumerate(urls):
                    if i:
                        time.sleep(delay)
                    page = fetch_page(url, client, Path(raw_dir))
                    if not page.ok:
                        db.log_inaccessible(url, page.reason, project)
                        continue
                    try:
                        _, prices = extract_records(llm, page.text, url, system)
                    except LLMError as e:
                        rep.errors.append(f"{url}: {e}")
                        continue
                    found += [{**records.from_llm(r), "source_url": url} for r in prices
                              if not r.get("_evidence_unverified")]
                n = _fill(db, gaps, found)
                rep.filled += n
                db.conn.execute("INSERT INTO price_search(source_id,round,asked,urls,found,searched_at) "
                                "VALUES (?,?,?,?,?,?)",
                                (src["id"], rnd, asked, " ".join(urls), n, datetime.now().isoformat(timespec="seconds")))
                db.conn.commit()
                if not n:          # vòng này không ra bằng chứng mới
                    break
            rep.done += 1
    finally:
        if own:
            client.close()
    return rep
