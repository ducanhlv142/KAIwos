"""Nhận diện & ưu tiên đọc file dự án, kiểm tra bất thường bảng kê khối lượng."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .document import Document

# Thứ tự ưu tiên đọc; khớp theo tiền tố tên file (không phân biệt hoa thường)
PRIORITY = ["K0_", "K1_", "bang_ke", "R1_"]


def find_project_files(folder: str | Path) -> list[Path]:
    """Liệt kê file trong thư mục dự án, K0 đọc đầu tiên, rồi K1, bảng kê, PDF BCNCKT, R1, còn lại."""
    files = [p for p in Path(folder).rglob("*") if p.is_file() and p.name != ".gitkeep"]

    def rank(p: Path) -> tuple[int, str]:
        n = p.name.lower()
        for i, pre in enumerate(PRIORITY):
            if n.startswith(pre.lower()):
                return (i if i < 3 else 4, n)
        if p.suffix.lower() == ".pdf":
            return (3, n)
        return (5, n)

    return sorted(files, key=rank)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").replace("đ", "d")
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class BoqReport:
    sheets: list[str] = field(default_factory=list)
    anomalies: list[str] = field(default_factory=list)


def _find_cols(header: list[str]) -> dict[str, int]:
    cols = {}
    for i, h in enumerate(header):
        n = _norm(h)
        if "hang muc" in n or "ten thiet bi" in n or n in {"noi dung", "mo ta"}:
            cols.setdefault("item", i)
        elif "don vi" in n or n in {"dvt", "dvi"}:
            cols.setdefault("unit", i)
        elif "khoi luong" in n or "so luong" in n:
            cols.setdefault("qty", i)
    return cols


def check_boq(doc: Document) -> BoqReport:
    """Mỗi sheet = 1 sân bay. Báo: ô trống, hạng mục thiếu ở một số sân bay, số lượng lệch nhiều."""
    rep = BoqReport(sheets=[t.sheet or "?" for t in doc.tables])
    per: dict[str, dict[str, str]] = {}
    for t in doc.tables:
        name = t.sheet or "?"
        if t.header_row is None:
            rep.anomalies.append(f"[{name}] không nhận diện được dòng tiêu đề")
            continue
        cols = _find_cols(t.rows[t.header_row])
        if not {"item", "qty"} <= cols.keys():
            rep.anomalies.append(f"[{name}] thiếu cột hạng mục hoặc khối lượng/số lượng")
            continue
        per[name] = {}
        for r_i, r in enumerate(t.rows[t.header_row + 1:], t.header_row + 2):
            item = r[cols["item"]].strip() if cols["item"] < len(r) else ""
            qty = r[cols["qty"]].strip() if cols["qty"] < len(r) else ""
            unit = r[cols["unit"]].strip() if "unit" in cols and cols["unit"] < len(r) else "x"
            if not item and not qty:
                continue
            if item and (not qty or not unit):
                rep.anomalies.append(f"[{name}] dòng {r_i} '{item}': ô trống ({'khối lượng' if not qty else 'đơn vị'})")
            if item:
                per[name][_norm(item)] = qty
    if len(per) > 1:
        all_items = set().union(*[set(v) for v in per.values()])
        for it in sorted(all_items):
            miss = [s for s, v in per.items() if it not in v]
            if miss:
                rep.anomalies.append(f"Hạng mục '{it}' không có ở sheet: {', '.join(miss)}")
                continue
            qs = {s: v[it] for s, v in per.items()}
            nums = {}
            for s, q in qs.items():
                try:
                    nums[s] = float(q.replace(",", "."))
                except ValueError:
                    pass
            if len(nums) > 1 and max(nums.values()) > 0 and max(nums.values()) >= 3 * max(min(nums.values()), 1e-9):
                rep.anomalies.append(f"Hạng mục '{it}': khối lượng chênh lớn giữa các sân bay {qs}")
    return rep
