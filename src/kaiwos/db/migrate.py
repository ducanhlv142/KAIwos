"""Nâng cấp schema theo phiên bản: sao lưu trước, chạy trong một transaction, đếm bản ghi trước và sau.

schema.sql là phiên bản 1; mọi thay đổi sau đó thêm vào MIGRATIONS (không sửa mục đã phát hành).
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

MIGRATIONS: dict[int, list[str]] = {
    2: ["""CREATE TABLE llm_usage (
             id INTEGER PRIMARY KEY, logged_at TEXT NOT NULL, project TEXT, step TEXT, backend TEXT, model TEXT,
             input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER,
             cost_usd REAL)"""],          # NULL = backend không trả về ("không rõ")
}


class UpgradeError(RuntimeError):
    pass


def latest() -> int:
    return max(MIGRATIONS, default=1)


def version_of(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM schema_info WHERE key='version'").fetchone()
    return int(row[0]) if row else 1


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    return {n: conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}


def backup(conn: sqlite3.Connection, dest: Path) -> Path:
    """Sao lưu nhất quán bằng API của SQLite (an toàn cả khi đang có kết nối khác)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    target = sqlite3.connect(dest)
    try:
        conn.backup(target)
    finally:
        target.close()
    return dest


def upgrade(conn: sqlite3.Connection, *, backup_dir: Path | None) -> Path | None:
    """Đưa DB lên phiên bản mới nhất. backup_dir=None chỉ dùng cho DB vừa tạo. Trả đường dẫn bản sao lưu."""
    current = version_of(conn)
    if current > latest():
        raise UpgradeError(f"CSDL ở phiên bản {current}, mã nguồn chỉ hỗ trợ tới {latest()}: hãy cập nhật KAIwos.")
    if current == latest():
        return None
    conn.commit()
    saved = None
    if backup_dir is not None:
        saved = backup(conn, Path(backup_dir) / f"kaiwos_v{current}_{datetime.now():%Y%m%d_%H%M%S}.db")
    level = conn.isolation_level
    conn.isolation_level = None          # tự điều khiển transaction, kể cả lệnh CREATE/ALTER
    try:
        conn.execute("BEGIN IMMEDIATE")
        current = version_of(conn)       # tiến trình khác có thể vừa nâng xong
        before = table_counts(conn)
        for v in range(current + 1, latest() + 1):
            for sql in MIGRATIONS[v]:
                conn.execute(sql)
        after = table_counts(conn)
        lost = {t: (n, after.get(t)) for t, n in before.items() if after.get(t) != n}
        if lost:
            raise UpgradeError(f"Số bản ghi thay đổi khi nâng cấp {lost}; đã hoàn tác. Bản sao lưu: {saved}")
        conn.execute("UPDATE schema_info SET value=? WHERE key='version'", (str(latest()),))
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.isolation_level = level
    return saved
