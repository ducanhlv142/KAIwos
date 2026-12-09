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
        if n == "stt":
            cols.setdefault("stt", i)
        elif "hang muc" in n or "ten thiet bi" in n or n.startswith("noi dung") or n == "mo ta":
            cols.setdefault("item", i)
        elif "don vi" in n or n in {"dvt", "dvi"}:
            cols.setdefault("unit", i)
        elif "khoi luong" in n or "so luong" in n:
            cols.setdefault("qty", i)
    return cols


_ROMAN = re.compile(r"^(?:[A-Z]|[IVXL]+)$")


def _strip_paren(s: str) -> str:
    return re.sub(r"\s*\(.*?\)", "", s)


def _num(q: str) -> float | None:
    try:
        return float(q.replace(",", "."))
    except ValueError:
        return None


def _canon(item: str) -> str:
    """Chuẩn hoá tên để so khớp: bỏ dấu, ngoặc, dấu câu, '...' và khoảng trắng."""
    n = _norm(_strip_paren(item))
    n = re.sub(r"data\s*logger", "datalogger", n)
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


def _parse_sheet(t, name: str, rep: BoqReport):
    """Trả danh sách (tên chuẩn hoá, khối lượng, đơn vị, mô tả gốc) theo thứ tự dòng."""
    if t.header_row is None:
        rep.anomalies.append(f"[{name}] không nhận diện được dòng tiêu đề")
        return None
    cols = _find_cols(t.rows[t.header_row])
    if not {"item", "qty"} <= cols.keys():
        rep.anomalies.append(f"[{name}] thiếu cột hạng mục hoặc khối lượng/số lượng")
        return None
    out = []

    def get(r, k):
        return r[cols[k]].strip() if k in cols and cols[k] < len(r) else ""

    for r_i, r in enumerate(t.rows[t.header_row + 1:], t.header_row + 2):
        stt, item, qty, unit = get(r, "stt"), get(r, "item"), get(r, "qty"), get(r, "unit")
        if not item:
            continue
        if bool(qty) != bool(unit) and not (stt and _ROMAN.match(stt) and not qty and unit == ""):
            rep.anomalies.append(
                f"[{name}] dòng {r_i} (STT {stt or '-'}) '{item[:70]}': thiếu {'khối lượng' if not qty else 'đơn vị'}")
        if qty or unit:
            out.append((_canon(item), qty, unit, item))
    return out


def _cluster(per: dict) -> list[dict]:
    """Gom hạng mục giống nhau giữa các sân bay (mỗi cụm tối đa 1 hạng mục/sheet)."""
    from difflib import SequenceMatcher

    clusters: list[dict] = []
    for sheet, items in per.items():
        for canon, qty, unit, item in items:
            best, score = None, 0.0
            for c in clusters:
                if sheet in c["m"]:
                    continue
                r = SequenceMatcher(None, canon, c["canon"]).ratio()
                if r > score:
                    best, score = c, r
            if best is not None and score >= 0.85:
                best["m"][sheet] = (qty, unit, item)
            else:
                clusters.append({"canon": canon, "m": {sheet: (qty, unit, item)}})
    return clusters


def check_boq(doc: Document) -> BoqReport:
    """Mỗi sheet = 1 sân bay. Báo: thiếu khối lượng/đơn vị, hạng mục thiếu ở một số sân bay,
    khối lượng hoặc đơn vị lệch giữa các sân bay."""
    rep = BoqReport(sheets=[t.sheet or "?" for t in doc.tables])
    per = {}
    for t in doc.tables:
        name = t.sheet or "?"
        parsed = _parse_sheet(t, name, rep)
        if parsed is not None:
            per[name] = parsed
    if len(per) > 1:
        for c in _cluster(per):
            have = c["m"]
            label = next(iter(have.values()))[2][:70]
            miss = [s for s in per if s not in have]
            if miss:
                rep.anomalies.append(f"Hạng mục '{label}' không có ở: {', '.join(miss)}")
                continue
            units = {s: u for s, (_, u, _) in have.items()}
            if len({_norm(u) for u in units.values()}) > 1:
                rep.anomalies.append(f"Hạng mục '{label}': đơn vị khác nhau {units}")
            nums = {s: _num(q) for s, (q, _, _) in have.items() if _num(q) is not None}
            if len(nums) > 1 and len(set(nums.values())) > 1:
                rep.anomalies.append(f"Hạng mục '{label}': khối lượng khác nhau giữa các sân bay {nums}")
    return rep
