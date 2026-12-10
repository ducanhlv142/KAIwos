from __future__ import annotations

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
