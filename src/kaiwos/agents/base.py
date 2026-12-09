from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from kaiwos.config import ROOT


@dataclass
class AgentResult:
    agent: str
    output_dir: Path | None = None
    files: list[Path] = field(default_factory=list)
    summary: str = ""
    warnings: list[str] = field(default_factory=list)
    session_id: int | None = None
    data: dict = field(default_factory=dict)      # dữ liệu có cấu trúc cho agent sau (không ghi ra file)


def load_prompt(name: str) -> tuple[str, str]:
    """Đọc prompts/<name>.md -> (nội dung, phiên bản từ dòng <!-- prompt_version: vX -->)."""
    text = (ROOT / "prompts" / f"{name}.md").read_text(encoding="utf-8")
    m = re.search(r"prompt_version:\s*(v[\w.]+)", text)
    return text, (m.group(1) if m else "v0.0")
