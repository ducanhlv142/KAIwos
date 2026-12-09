from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

from .document import Document


def read_zip(path: Path, read_fn) -> Document:
    doc = Document(path=path, kind="zip")
    with tempfile.TemporaryDirectory(prefix="kaiwos_zip_") as tmp:
        root = Path(tmp).resolve()
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                target = (root / info.filename).resolve()
                if root not in target.parents:     # chống zip-slip
                    doc.warnings.append(f"Bỏ qua đường dẫn không an toàn: {info.filename}")
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(info))
                try:
                    child = read_fn(target)
                    child.metadata["zip_member"] = info.filename
                    doc.children.append(child)
                except Exception as e:  # noqa: BLE001
                    doc.warnings.append(f"{info.filename}: {e}")
    doc.metadata["members"] = [c.metadata.get("zip_member") for c in doc.children]
    return doc
