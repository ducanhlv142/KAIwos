"""Nạp thủ công: file người dùng tự tải vào input/manual/ (nguồn ưu tiên cao nhất)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from kaiwos.agents.extract import extract_records
from kaiwos.db import Database
from kaiwos.db.database import sha256_file
from kaiwos.llm import LLMClient
from kaiwos.readers import read_any

SUPPORTED = {".pdf", ".docx", ".xlsx", ".xls", ".csv", ".txt", ".md", ".html", ".htm", ".zip"}
_TENDER_KEYS = {"package_name", "owner", "airport", "notice_no", "procurement_form", "method", "package_price",
                "award_price", "vat_included", "currency", "winner", "joint_venture", "equipment_brand", "scope",
                "scope_stations", "approval_date", "evidence", "confidence", "confidence_reason", "notes"}
_PRICE_KEYS = {"category", "item_name", "unit", "price_vnd", "vat_included", "year", "evidence", "confidence",
               "notes"}


@dataclass
class IngestReport:
    files: int = 0
    skipped: list[str] = field(default_factory=list)       # đã nạp từ trước
    tenders: int = 0
    unit_prices: int = 0
    errors: list[str] = field(default_factory=list)
    unverified: int = 0


def _flat_text(doc) -> str:
    parts = [doc.text] + [c.text for c in doc.children]
    for t in doc.tables:
        parts.append("\n".join(" | ".join(r) for r in t.rows))
    return "\n\n".join(p for p in parts if p)


def merge_same_contract(tenders: list[dict]) -> list[dict]:
    """Một file dài bị cắt nhiều đoạn có thể trả cùng một hợp đồng nhiều lần: gộp theo giá trúng, bù trường trống."""
    merged: list[dict] = []
    for r in tenders:
        same = next((m for m in merged if r.get("award_price") and m.get("award_price") == r.get("award_price")
                     and m.get("notice_no") in (None, r.get("notice_no"))), None)
        if same is None:
            merged.append(dict(r))
            continue
        for k, v in r.items():
            if same.get(k) in (None, ""):
                same[k] = v
    return merged


def ingest_manual(db: Database, llm: LLMClient, project: str, folder: str | Path = "input/manual",
                  system: str = "", session_id: int | None = None) -> IngestReport:
    rep = IngestReport()
    for f in sorted(Path(folder).rglob("*")):
        if not f.is_file() or f.suffix.lower() not in SUPPORTED:
            continue
        rep.files += 1
        sha = sha256_file(f)
        if db.conn.execute("SELECT 1 FROM sources s WHERE s.sha256=? AND ("
                           "EXISTS (SELECT 1 FROM tenders t WHERE t.source_id=s.id) OR "
                           "EXISTS (SELECT 1 FROM unit_prices u WHERE u.source_id=s.id))", (sha,)).fetchone():
            rep.skipped.append(f.name)
            continue
        try:
            doc = read_any(f)
            text = _flat_text(doc)
            if not text.strip():
                raise ValueError("không đọc được nội dung (file rỗng hoặc scan không OCR được)")
            src = db.add_source(file_path=str(f), raw_path=str(f), kind="manual", sha256=sha)
            tenders, prices = extract_records(llm, text, f.name, system)
            for r in merge_same_contract(tenders):
                rep.unverified += bool(r.pop("_evidence_unverified", False))
                try:
                    db.add_tender(project, src, **{k: v for k, v in r.items() if k in _TENDER_KEYS and v is not None})
                    rep.tenders += 1
                except ValueError as e:
                    rep.errors.append(f"{f.name}: bỏ bản ghi '{r.get('package_name')}': {e}")
            for r in prices:
                rep.unverified += bool(r.pop("_evidence_unverified", False))
                try:
                    db.add_unit_price(project, src, **{k: v for k, v in r.items() if k in _PRICE_KEYS and v is not None})
                    rep.unit_prices += 1
                except (ValueError, TypeError) as e:
                    rep.errors.append(f"{f.name}: bỏ đơn giá '{r.get('item_name')}': {e}")
        except Exception as e:  # noqa: BLE001
            db.log_inaccessible(str(f), f"Không xử lý được file nạp thủ công: {e}", project, session_id)
            rep.errors.append(f"{f.name}: {e}")
    return rep
