"""Hàm thuần (không phụ thuộc Streamlit) cho giao diện: lưu file tải lên, liệt kê file đầu vào/đầu ra."""
from __future__ import annotations

import re
from pathlib import Path

from kaiwos import config

# Nhóm thư mục đầu vào (khoá hiển thị -> thư mục con của input/)
INPUT_GROUPS = {
    "Tài liệu dự án (BCNCKT, bảng kê, HSMT)": "project",
    "Hồ sơ năng lực công ty": "company",
    "Văn bản pháp luật": "legal",
    "Thiết bị (datasheet, manual)": "equipment",
    "Tiêu chuẩn": "standards",
    "Đối thủ": "competitors",
    "File tự tải (KQLCNT, TBMT, hợp đồng)": "manual",
    "Mẫu Tuyên bố đáp ứng (.docx của dự án cũ)": "templates",
}
ALLOWED_EXT = {".pdf", ".docx", ".xlsx", ".xls", ".csv", ".md", ".txt", ".html", ".htm", ".zip"}


def safe_name(name: str) -> str:
    """Chỉ giữ tên file (bỏ đường dẫn), thay ký tự nguy hiểm."""
    base = Path(name.replace("\\", "/")).name
    base = re.sub(r"[^\w.\- ()À-ỹ]", "_", base).strip(" .")
    return base or "file"


def _folder(root: Path, group: str, project: str | None) -> Path:
    """Tài liệu dự án nằm riêng theo dự án; các nhóm khác dùng chung."""
    return config.project_folder(project, root) if group == "project" and project else root / "input" / group


def save_upload(root: Path, group: str, filename: str, data: bytes, project: str | None = None) -> Path:
    """Lưu vào thư mục của nhóm (không ghi đè: trùng tên thì thêm số). Từ chối đuôi file lạ."""
    if group not in INPUT_GROUPS.values():
        raise ValueError(f"Nhóm không hợp lệ: {group}")
    name = safe_name(filename)
    if Path(name).suffix.lower() not in ALLOWED_EXT:
        raise ValueError(f"Định dạng không hỗ trợ: {name}")
    folder = _folder(root, group, project)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / name
    n = 1
    while dest.exists():
        dest = folder / f"{Path(name).stem}_{n}{Path(name).suffix}"
        n += 1
    dest.write_bytes(data)
    return dest


def list_inputs(root: Path, group: str, project: str | None = None) -> list[Path]:
    folder = _folder(root, group, project)
    return sorted(p for p in folder.glob("*") if p.is_file() and p.name != ".gitkeep") if folder.exists() else []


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
