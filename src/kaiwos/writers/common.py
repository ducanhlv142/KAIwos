from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

DISCLAIMER = "Tài liệu nội bộ."


@dataclass
class Meta:
    """Thông tin bắt buộc ở đầu mọi file đầu ra (CLAUDE.md mục 4)."""
    project: str
    prompt_version: str
    created: datetime | None = None

    @property
    def created_str(self) -> str:
        return (self.created or datetime.now()).strftime("%d/%m/%Y %H:%M")

    def lines(self) -> list[str]:
        return [f"Dự án: {self.project}", f"Ngày tạo: {self.created_str}",
                f"Phiên bản prompt: {self.prompt_version}", DISCLAIMER]
