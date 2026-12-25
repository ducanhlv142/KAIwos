"""File tổng hợp dùng chung mọi dự án: danh mục cảm biến theo hãng. Code gom dữ liệu, không tốn token."""
from __future__ import annotations

from pathlib import Path

from kaiwos.db import Database
from kaiwos.kho import equipment
from kaiwos.match import compare
from kaiwos.writers import Col, Meta, SheetSpec, write_xlsx

_VERSION = "tong hop v1"
_SPECS = [(k, compare.label(k)) for k in ("measurement_range", "accuracy", "resolution", "output", "communication_interface",
                                          "power_supply", "operating_temperature", "protection_rating")]


def _join(values, sep: str = "; ") -> str:
    return sep.join(dict.fromkeys(v for v in values if v))


def sensor_rows(db: Database) -> list[dict]:
    """Mỗi (hãng, model) một dòng. Thông số thiếu hãng hoặc model không gom: không suy ra model từ tên nhóm."""
    models: dict[tuple, list[dict]] = {}
    for p in equipment.per_model(equipment.find(db)):
        if p["vendor"] and p["model"]:
            models.setdefault((equipment.canon(p["vendor"]), equipment.canon(p["model"])), []).append(p)
    out = []
    for params in models.values():
        first = params[0]
        row = {"vendor": first["vendor"], "model": first["model"],
               "device_type": _join(p["device_type"] for p in params),
               "version": _join(p["version"] for p in params), "part_number": _join(p["part_number"] for p in params),
               "documents": _join(p["document"] for p in params), "count": len(params),
               "conflict": "Có: xem Kho_thiet_bi" if any(p["status"] == "MAU_THUAN" for p in params) else ""}
        for key, _ in _SPECS:
            row[key] = _join(
                " ".join(filter(None, (p["value"], p["unit"], f"({p['condition']})" if p["condition"] else "")))
                + ("" if p["page"] else " (chưa kiểm chứng)") for p in params if p["name"] == key)
        out.append(row)
    return sorted(out, key=lambda r: (r["vendor"].lower(), r["model"].lower()))


def sensor_book(out_dir: Path, db: Database) -> Path:
    rows = sensor_rows(db)
    vendors: dict[str, list[dict]] = {}
    for r in rows:
        vendors.setdefault(r["vendor"].lower(), []).append(r)
    by_vendor = [{"vendor": v[0]["vendor"], "models": len(v), "types": _join(r["device_type"] for r in v),
                  "names": _join(r["model"] for r in v)} for v in vendors.values()]
    sheets = [
        SheetSpec("Danh_muc", [Col("Hãng", "vendor", width=20), Col("Model", "model", width=20),
                               Col("Loại thiết bị", "device_type", width=20), Col("Phiên bản", "version", width=14),
                               Col("Part number", "part_number", width=16),
                               *[Col(label, key, width=26) for key, label in _SPECS],
                               Col("Tài liệu mâu thuẫn", "conflict", width=20), Col("Số thông số", "count", "int", 11),
                               Col("Tài liệu nguồn", "documents", width=44)], rows, title="Danh mục cảm biến"),
        SheetSpec("Theo_hang", [Col("Hãng", "vendor", width=24), Col("Số model", "models", "int", 10),
                                Col("Loại thiết bị", "types", width=50), Col("Các model", "names", width=80)],
                  by_vendor, title="Theo hãng")]
    return write_xlsx(Path(out_dir) / "Danh_muc_cam_bien.xlsx", sheets,
                      Meta(project="Dùng chung", prompt_version=_VERSION))
