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
    # đơn giá đủ lớp thông tin; giá lưu theo tiền gốc. price_vnd cũ không rõ loại tiền nên bỏ trống.
    3: ["""CREATE TABLE unit_prices_v3 (
             id INTEGER PRIMARY KEY, project TEXT NOT NULL, category TEXT NOT NULL, item_name TEXT NOT NULL,
             unit TEXT NOT NULL, price_orig REAL, currency TEXT, price_vnd REAL, vat_included INTEGER, vat_rate REAL,
             year INTEGER, price_date TEXT, price_kind TEXT, quantity REAL, vendor TEXT, model TEXT, part_number TEXT,
             version TEXT, scope_level TEXT, includes TEXT, delivery_terms TEXT, location TEXT,
             tender_id INTEGER REFERENCES tenders(id), source_id INTEGER NOT NULL REFERENCES sources(id),
             evidence TEXT NOT NULL, confidence TEXT NOT NULL CHECK (confidence IN ('Cao','Trung bình','Thấp')),
             notes TEXT, extract_version INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)""",
        """INSERT INTO unit_prices_v3(id,project,category,item_name,unit,price_orig,vat_included,year,tender_id,
             source_id,evidence,confidence,notes,created_at)
           SELECT id,project,category,item_name,unit,price_vnd,vat_included,year,tender_id,source_id,evidence,
             confidence,notes,created_at FROM unit_prices""",
        "DROP TABLE unit_prices",
        "ALTER TABLE unit_prices_v3 RENAME TO unit_prices",
        "CREATE INDEX ix_up_cat ON unit_prices(category)",
        """CREATE TABLE fx_rates (currency TEXT PRIMARY KEY, rate REAL NOT NULL, rate_date TEXT NOT NULL,
             source TEXT NOT NULL, manual INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL)""",
        """CREATE TABLE price_search (id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES sources(id),
             round INTEGER NOT NULL, asked TEXT NOT NULL, urls TEXT, found INTEGER NOT NULL DEFAULT 0,
             searched_at TEXT NOT NULL)"""],
    # kho thiết bị và kho tiêu chuẩn (dùng chung mọi dự án)
    4: ["""CREATE TABLE documents (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, sha256 TEXT NOT NULL,
             source_id INTEGER NOT NULL REFERENCES sources(id), title TEXT NOT NULL, file_path TEXT NOT NULL,
             url TEXT, pages INTEGER NOT NULL, next_page INTEGER NOT NULL DEFAULT 1, done INTEGER NOT NULL DEFAULT 0,
             meta TEXT, warnings TEXT, added_at TEXT NOT NULL, UNIQUE (kind, sha256))""",
        """CREATE TABLE equipment_params (id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL REFERENCES documents(id),
             vendor TEXT, model TEXT, version TEXT, part_number TEXT, device_type TEXT, name TEXT NOT NULL,
             value TEXT NOT NULL, unit TEXT, condition TEXT, page INTEGER, quote TEXT, created_at TEXT NOT NULL)""",
        """CREATE TABLE standard_clauses (id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL REFERENCES documents(id),
             clause TEXT, device_type TEXT, requirement TEXT NOT NULL, value TEXT, unit TEXT, condition TEXT,
             page INTEGER, quote TEXT, created_at TEXT NOT NULL)"""],
    # yêu cầu kỹ thuật theo dự án (BCNCKT/HSMT)
    5: ["""CREATE TABLE requirement_docs (id INTEGER PRIMARY KEY, project TEXT NOT NULL, role TEXT NOT NULL,
             sha256 TEXT NOT NULL, title TEXT NOT NULL, file_path TEXT NOT NULL, next_chunk INTEGER NOT NULL DEFAULT 0,
             done INTEGER NOT NULL DEFAULT 0, confirmed INTEGER NOT NULL DEFAULT 0, added_at TEXT NOT NULL,
             UNIQUE (project, sha256))""",
        """CREATE TABLE requirements (id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES requirement_docs(id),
             code TEXT NOT NULL, item TEXT, device_type TEXT, requirement TEXT NOT NULL, quote TEXT, page INTEGER,
             line INTEGER, logic TEXT NOT NULL, conditions TEXT NOT NULL)"""],
    # B2: sự kiện đối thủ, đòn cạnh tranh
    6: ["""CREATE TABLE competitor_facts (id INTEGER PRIMARY KEY, project TEXT NOT NULL,
             document_id INTEGER NOT NULL REFERENCES documents(id), competitor TEXT NOT NULL, kind TEXT NOT NULL,
             content TEXT NOT NULL, quote TEXT, page INTEGER, created_at TEXT NOT NULL)""",
        """CREATE TABLE tactics (id INTEGER PRIMARY KEY, project TEXT NOT NULL, kind TEXT NOT NULL, grp TEXT NOT NULL,
             competitor TEXT, title TEXT NOT NULL, basis TEXT NOT NULL, benefit TEXT, risk TEXT, evidence_needed TEXT,
             actions TEXT, vendors INTEGER, usable INTEGER NOT NULL, flag TEXT, created_at TEXT NOT NULL)""",
        """CREATE TABLE b2_notes (project TEXT PRIMARY KEY, facts TEXT NOT NULL, groups TEXT NOT NULL,
             warnings TEXT NOT NULL, created_at TEXT NOT NULL)"""],
    # B3: mỗi lượt so phương án khoá dữ liệu đầu vào để chạy tiếp được
    7: ["""CREATE TABLE plan_runs (id INTEGER PRIMARY KEY, project TEXT NOT NULL, snapshot TEXT NOT NULL,
             plans TEXT NOT NULL, narrative TEXT NOT NULL, why TEXT, done INTEGER NOT NULL DEFAULT 0,
             created_at TEXT NOT NULL)"""],
    # phương án người dùng đã duyệt để lập Tuyên bố đáp ứng
    8: ["""CREATE TABLE plan_approvals (id INTEGER PRIMARY KEY, project TEXT NOT NULL,
             run_id INTEGER NOT NULL REFERENCES plan_runs(id), code TEXT NOT NULL, approved_at TEXT NOT NULL)"""],
    # hồ sơ đối thủ dùng chung mọi dự án: phân tích một lần, chỉ làm lại khi có tin mới
    9: ["""CREATE TABLE competitor_profiles (competitor TEXT PRIMARY KEY, facts_hash TEXT NOT NULL,
             strengths TEXT NOT NULL, weaknesses TEXT NOT NULL, created_at TEXT NOT NULL)"""],
    # người duyệt dòng đối chiếu code không tự kết luận được; người nhập phần giá còn thiếu
    10: ["""CREATE TABLE match_reviews (project TEXT NOT NULL, req_key TEXT NOT NULL, model TEXT NOT NULL,
              result TEXT NOT NULL, basis TEXT NOT NULL, offer TEXT, proof TEXT, reviewer TEXT NOT NULL,
              created_at TEXT NOT NULL, PRIMARY KEY (project, req_key, model))""",
         "ALTER TABLE unit_prices ADD COLUMN edited_by TEXT"],
    # giữ câu yêu cầu lúc duyệt, để báo lại khi yêu cầu đổi và kết quả duyệt không còn khớp
    11: ["ALTER TABLE match_reviews ADD COLUMN requirement TEXT"],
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
