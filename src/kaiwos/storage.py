"""Nơi lưu dữ liệu: mở CSDL, chuyển data/ cũ sang output/_he_thong (sao chép rồi kiểm tra), liệt kê lượt chạy."""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
from pathlib import Path

from kaiwos.config import Paths, get_paths
from kaiwos.db import Database
from kaiwos.db.migrate import backup, table_counts as _counts

_RUN = re.compile(r"^\d{4}-\d{2}-\d{2}_")


class MigrationError(RuntimeError):
    pass


def _copy_tree(src: Path, dst: Path) -> None:
    if not src.is_dir() or src.resolve() == dst.resolve():
        return
    shutil.copytree(src, dst, dirs_exist_ok=True)
    bad = [f for f in src.rglob("*") if f.is_file()
           and (not (dst / f.relative_to(src)).is_file() or (dst / f.relative_to(src)).stat().st_size != f.stat().st_size)]
    if bad:
        raise MigrationError(f"Sao chép {src} chưa đủ ({len(bad)} file lệch, ví dụ {bad[0].name})")


def _rewrite_raw_paths(conn: sqlite3.Connection, old_raw: Path, new_raw: Path, root: Path) -> None:
    """sources.raw_path đang trỏ vào data/raw cũ -> trỏ sang bản sao."""
    for sid, raw in conn.execute("SELECT id, raw_path FROM sources WHERE raw_path IS NOT NULL").fetchall():
        p = Path(raw) if Path(raw).is_absolute() else root / raw
        try:
            rel = p.resolve().relative_to(old_raw.resolve())
        except ValueError:
            continue
        conn.execute("UPDATE sources SET raw_path=? WHERE id=?", (str(new_raw / rel), sid))
    conn.commit()


def migrate_legacy(paths: Paths) -> list[str]:
    """Chạy một lần: khi chưa có CSDL mới mà còn data/kaiwos.db. Không xoá gì ở chỗ cũ."""
    old = paths.legacy
    if old is None or paths.db.exists() or not (old / "kaiwos.db").is_file():
        return []
    _copy_tree(old / "raw", paths.raw)
    _copy_tree(old / "vectorstore", paths.vectorstore)
    _copy_tree(old / "golden", paths.golden)
    paths.db.parent.mkdir(parents=True, exist_ok=True)
    tmp = paths.db.with_name(paths.db.name + ".tmp")
    tmp.unlink(missing_ok=True)
    src = sqlite3.connect(old / "kaiwos.db")
    try:
        backup(src, tmp)
        dst = sqlite3.connect(tmp)
        try:
            _rewrite_raw_paths(dst, old / "raw", paths.raw, old.parent)
            before, after = _counts(src), _counts(dst)
        finally:
            dst.close()
    finally:
        src.close()
    if before != after:
        tmp.unlink(missing_ok=True)          # bản sao dở dang do chính lần chạy này tạo
        raise MigrationError(f"Số bản ghi sau khi sao chép không khớp: {before} != {after}")
    os.replace(tmp, paths.db)                # CSDL mới chỉ xuất hiện khi mọi thứ đã kiểm tra xong
    return [f"Đã sao chép dữ liệu từ {old} sang {paths.db.parent} ({sum(before.values())} bản ghi). "
            "Thư mục cũ được giữ nguyên."]


def open_database(paths: Paths | None = None) -> Database:
    paths = paths or get_paths()
    notes = migrate_legacy(paths)
    db = Database(paths.db, backup_dir=paths.backup)
    db.notes = notes
    return db


def list_runs(paths: Paths, project: str | None = None, limit: int = 30) -> list[tuple[Path, list[Path]]]:
    """Các lượt chạy mới nhất trước: cả thư mục kiểu cũ (output/<ngày>_*) lẫn theo dự án (output/<dự án>/<ngày>_*)."""
    out = paths.output
    if not out.is_dir():
        return []
    if project:
        parents = [out, paths.project(project)]
    else:
        parents = [out] + [d for d in out.iterdir() if d.is_dir() and not d.name.startswith("_") and not _RUN.match(d.name)]
    runs = [d for p in parents if p.is_dir() for d in p.iterdir() if d.is_dir() and _RUN.match(d.name)]
    runs.sort(key=lambda d: d.name, reverse=True)
    return [(d, sorted(f for f in d.iterdir() if f.is_file())) for d in runs[:limit]]
