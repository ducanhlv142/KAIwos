"""Danh mục văn bản + kiểm tra hiệu lực (không tự khẳng định khi chưa xác minh)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import yaml

from kaiwos.config import ROOT

VERIFIED_STATUS = {"con_hieu_luc", "da_sua_doi"}
STATUS_VN = {"con_hieu_luc": "Còn hiệu lực", "da_sua_doi": "Đã được sửa đổi, bổ sung",
             "bi_thay_the": "Đã bị thay thế", "het_hieu_luc": "Hết hiệu lực", "chua_xac_minh": "Chưa xác minh"}
STALE_DAYS = 30


def norm_no(s: str) -> str:
    return re.sub(r"\s+", "", s).upper()


@dataclass
class Validity:
    doc_no: str
    status: str
    citable: bool            # có được dùng làm căn cứ pháp lý hay không
    message: str
    verified_on: date | None = None
    related: list[str] = field(default_factory=list)


class Registry:
    def __init__(self, path: str | Path | None = None, local: Path | None = None):
        """local: file riêng trên máy, chứa phần người dùng xác nhận; có nó thì không bao giờ ghi vào danh mục chung."""
        self.path = Path(path) if path else ROOT / "config" / "legal_registry.yaml"
        data = yaml.safe_load(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.docs = {norm_no(d["doc_no"]): d for d in (data or {}).get("documents", [])}
        self.local, self._mine = local, set()
        if local is not None and local.exists():
            mine = (yaml.safe_load(local.read_text(encoding="utf-8")) or {}).get("documents", [])
            self._mine = {norm_no(d["doc_no"]) for d in mine}
            self.docs.update({norm_no(d["doc_no"]): d for d in mine})

    def get(self, doc_no: str) -> dict | None:
        return self.docs.get(norm_no(doc_no))

    def check(self, doc_no: str, as_of: date | None = None) -> Validity:
        as_of = as_of or date.today()
        d = self.get(doc_no)
        if not d:
            return Validity(doc_no, "chua_xac_minh", False, "Văn bản chưa có trong danh mục – cần bổ sung và xác minh hiệu lực")
        status = d.get("status", "chua_xac_minh")
        ver = d.get("verified_on")
        ver = ver if isinstance(ver, date) or ver is None else date.fromisoformat(str(ver))
        related = list(d.get("amended_by") or []) + list(filter(None, [d.get("replaced_by")]))
        if status in ("bi_thay_the", "het_hieu_luc"):
            return Validity(doc_no, status, False,
                            f"{STATUS_VN[status]}" + (f" bởi {d['replaced_by']}" if d.get("replaced_by") else "")
                            + " – không dùng làm căn cứ hiện hành", ver, related)
        if status not in VERIFIED_STATUS or ver is None:
            return Validity(doc_no, "chua_xac_minh", False,
                            "Chưa xác minh hiệu lực (thiếu ngày kiểm tra) – chỉ tham khảo, cần pháp chế xác nhận", ver, related)
        msg = STATUS_VN[status] + f" (kiểm tra ngày {ver:%d/%m/%Y})"
        if status == "da_sua_doi" and related:
            msg += f"; sửa đổi bởi {', '.join(related)} – phải đối chiếu bản hợp nhất/điều khoản sửa"
        if as_of - ver > timedelta(days=STALE_DAYS):
            msg += f"; CẢNH BÁO: lần kiểm tra đã quá {STALE_DAYS} ngày, cần kiểm tra lại"
        return Validity(doc_no, status, True, msg, ver, related)

    def mark_verified(self, doc_no: str, status: str, on: date, source_url: str | None = None) -> None:
        """Ghi kết quả xác minh do NGƯỜI hoặc quy trình tra cứu nguồn chính thức thực hiện."""
        if status not in STATUS_VN:
            raise ValueError(f"status không hợp lệ: {status}")
        d = self.get(doc_no)
        if d is None:
            raise KeyError(doc_no)
        d["status"], d["verified_on"] = status, on
        if source_url:
            d["source_url"] = source_url
        self._mine.add(norm_no(doc_no))
        self.save()

    def save(self) -> None:
        target = self.local or self.path
        docs = [d for k, d in self.docs.items() if self.local is None or k in self._mine]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(yaml.safe_dump({"documents": docs}, allow_unicode=True, sort_keys=False), encoding="utf-8")
