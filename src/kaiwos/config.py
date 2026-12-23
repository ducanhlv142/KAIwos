from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def load_yaml(name: str) -> dict:
    """Đọc config/<name>.yaml, thiếu thì dùng bản .example.yaml."""
    for p in (ROOT / "config" / f"{name}.yaml", ROOT / "config" / f"{name}.example.yaml"):
        if p.exists():
            return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return {}


def settings() -> dict:
    return load_yaml("settings")


def sources_config() -> dict:
    return load_yaml("sources")


# ---------- file đầu vào của từng dự án ----------
def safe_folder(name: str) -> str:
    """Tên dự án thành đúng một cấp thư mục."""
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", name or "").strip(" ._") or "chua_dat_ten"


def is_default_project(project: str) -> bool:
    default = (settings().get("project") or {}).get("default") or "AWOS-04"
    return (project or "").strip().casefold() == str(default).strip().casefold()


def project_folder(project: str, root: Path | None = None) -> Path:
    """Dự án mặc định dùng input/project (như trước nay); dự án khác có thư mục riêng, không dùng chung file."""
    base = (root or ROOT) / "input"
    return base / "project" if is_default_project(project) else base / "du_an" / safe_folder(project)


def project_file(project: str, name: str, root: Path | None = None) -> Path:
    return project_folder(project, root) / name


# ---------- đường dẫn dữ liệu ----------
# Giá trị mặc định cũ trong settings.yaml của người dùng: coi như không đặt, để dữ liệu theo paths.output.
_OLD_DEFAULTS = {"db": "data/kaiwos.db", "raw": "data/raw", "vectorstore": "data/vectorstore"}


@dataclass(frozen=True)
class Paths:
    output: Path
    db: Path
    raw: Path
    vectorstore: Path
    backup: Path
    golden: Path
    legacy: Path | None          # thư mục data/ cũ cần chuyển sang (None = không chuyển)

    def project(self, name: str) -> Path:
        """Thư mục của một dự án; tên chỉ là một cấp thư mục, không được trùng thư mục hệ thống (_...)."""
        return self.output / safe_folder(name)

    @property
    def kho_thiet_bi(self) -> Path:
        return self.output / "_kho" / "thiet_bi"

    @property
    def kho_tieu_chuan(self) -> Path:
        return self.output / "_kho" / "tieu_chuan"


def get_paths(cfg: dict | None = None, root: Path | None = None) -> Paths:
    root = root or ROOT
    conf = (settings() if cfg is None else cfg).get("paths") or {}
    override = os.environ.get("KAIWOS_OUTPUT_DIR")          # dùng cho test và chạy thử tách biệt
    at = lambda v: Path(v) if Path(v).is_absolute() else root / v
    output = Path(override) if override else at(conf.get("output") or "output")
    system = output / "_he_thong"

    def pick(key: str, default: Path) -> Path:
        v = conf.get(key)
        return default if override or not v or v.replace("\\", "/") == _OLD_DEFAULTS[key] else at(v)

    return Paths(output=output, db=pick("db", system / "kaiwos.db"), raw=pick("raw", system / "raw"),
                 vectorstore=pick("vectorstore", system / "vectorstore"), backup=system / "sao_luu",
                 golden=system / "golden", legacy=None if override else root / "data")
