from __future__ import annotations

from pathlib import Path

from .common import Meta


def write_markdown(path: str | Path, title: str, meta: Meta, body: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    head = "\n".join(f"> {l}" for l in meta.lines())
    path.write_text(f"# {title}\n\n{head}\n\n{body}\n", encoding="utf-8")
    return path
