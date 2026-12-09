"""Hàm thuần (không phụ thuộc Streamlit) cho giao diện: lưu file tải lên, liệt kê file đầu vào/đầu ra."""
from __future__ import annotations

import re
from pathlib import Path

# Nhóm thư mục đầu vào (khoá hiển thị -> thư mục con của input/)
INPUT_GROUPS = {
    "Tài liệu dự án (BCNCKT, bảng kê, HSMT)": "project",
    "Hồ sơ năng lực công ty": "company",
    "Văn bản pháp luật": "legal",
    "File tự tải (KQLCNT, TBMT, hợp đồng)": "manual",
}
ALLOWED_EXT = {".pdf", ".docx", ".xlsx", ".xls", ".csv", ".md", ".txt", ".html", ".htm", ".zip"}


def safe_name(name: str) -> str:
    """Chỉ giữ tên file (bỏ đường dẫn), thay ký tự nguy hiểm."""
    base = Path(name.replace("\\", "/")).name
    base = re.sub(r"[^\w.\- ()À-ỹ]", "_", base).strip(" .")
    return base or "file"


def save_upload(root: Path, group: str, filename: str, data: bytes) -> Path:
    """Lưu vào input/<group>/ (không ghi đè: trùng tên thì thêm số). Từ chối đuôi file lạ."""
    if group not in INPUT_GROUPS.values():
        raise ValueError(f"Nhóm không hợp lệ: {group}")
    name = safe_name(filename)
    if Path(name).suffix.lower() not in ALLOWED_EXT:
        raise ValueError(f"Định dạng không hỗ trợ: {name}")
    folder = root / "input" / group
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / name
    n = 1
    while dest.exists():
        dest = folder / f"{Path(name).stem}_{n}{Path(name).suffix}"
        n += 1
    dest.write_bytes(data)
    return dest


def list_inputs(root: Path, group: str) -> list[Path]:
    folder = root / "input" / group
    return sorted(p for p in folder.glob("*") if p.is_file() and p.name != ".gitkeep") if folder.exists() else []


def list_outputs(root: Path, limit: int = 30) -> list[tuple[Path, list[Path]]]:
    """Các thư mục kết quả mới nhất trước -> danh sách file trong mỗi thư mục."""
    out = root / "output"
    if not out.exists():
        return []
    dirs = sorted((d for d in out.iterdir() if d.is_dir()), key=lambda d: d.name, reverse=True)[:limit]
    return [(d, sorted(f for f in d.iterdir() if f.is_file())) for d in dirs]


def parse_budget(text: str) -> float | None:
    """'12.500.000.000' / '12,5 tỷ' không hỗ trợ -> chỉ số; trả None nếu rỗng; ValueError nếu sai."""
    t = text.strip().replace(" ", "")
    if not t:
        return None
    digits = t.replace(".", "").replace(",", "")
    if not digits.isdigit():
        raise ValueError("Giá gói thầu phải là số (VNĐ), ví dụ 12500000000")
    v = float(digits)
    if v <= 0:
        raise ValueError("Giá gói thầu phải lớn hơn 0")
    return v
