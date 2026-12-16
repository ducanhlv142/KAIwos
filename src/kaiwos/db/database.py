"""Lớp truy cập SQLite cho KAIwos."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import statistics
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from kaiwos.db import migrate
from kaiwos.pricing import records

CONFIDENCE = ("Cao", "Trung bình", "Thấp")
_SCHEMA = Path(__file__).with_name("schema.sql")

_TENDER_FIELDS = {
    "package_name", "tender_project", "owner", "airport", "notice_no", "procurement_form", "method",
    "package_price", "award_price", "vat_included", "currency", "fx_rate", "fx_source", "winner",
    "joint_venture", "equipment_brand", "scope", "scope_stations", "comparable", "approval_date",
    "evidence", "confidence", "confidence_reason", "notes",
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def discount_pct(package_price, award_price) -> float | None:
    """Tỷ lệ giảm giá (%) = (giá gói - giá trúng) / giá gói."""
    if not package_price or award_price is None:
        return None
    return (package_price - award_price) / package_price * 100


class Database:
    def __init__(self, path: str | Path, backup_dir: str | Path | None = None):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        fresh = not self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='schema_info'").fetchone()
        if not fresh and migrate.version_of(self.conn) > migrate.latest():
            self.conn.close()
            raise migrate.UpgradeError("CSDL được tạo bởi bản KAIwos mới hơn: hãy cập nhật mã nguồn.")
        if fresh:          # schema.sql là phiên bản 1; thay đổi sau đó nằm trong migrate.MIGRATIONS
            self.conn.executescript(_SCHEMA.read_text(encoding="utf-8"))
            self.conn.execute("INSERT OR IGNORE INTO schema_info VALUES ('version', '1')")
            self.conn.commit()
        try:
            migrate.upgrade(self.conn, backup_dir=None if fresh else Path(backup_dir or self.path.parent / "sao_luu"))
        except BaseException:
            self.conn.close()
            raise
        self.notes: list[str] = []          # thông báo cần in cho người dùng (VD vừa chuyển dữ liệu)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    @contextmanager
    def _tx(self):
        try:
            yield self.conn
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    # ---------- token LLM ----------
    def add_llm_usage(self, usage: dict) -> None:
        cols = ("project", "step", "backend", "model", "input_tokens", "output_tokens", "cache_read_tokens",
                "cache_write_tokens", "cost_usd")
        with self._tx() as c:
            c.execute(f"INSERT INTO llm_usage(logged_at,{','.join(cols)}) VALUES (?{',?' * len(cols)})",
                      [_now(), *(usage.get(k) for k in cols)])

    # ---------- nguồn ----------
    def add_source(self, *, url: str | None = None, file_path: str | None = None,
                   raw_path: str | None = None, kind: str = "web", sha256: str | None = None) -> int:
        """Thêm nguồn; trùng sha256 (hoặc URL khi chưa có hash) thì trả về id cũ."""
        if sha256 is None and raw_path and Path(raw_path).is_file():
            sha256 = sha256_file(raw_path)
        with self._tx() as c:
            if sha256:
                row = c.execute("SELECT id FROM sources WHERE sha256=?", (sha256,)).fetchone()
            elif url:
                row = c.execute("SELECT id FROM sources WHERE url=? AND sha256 IS NULL", (url,)).fetchone()
            else:
                row = None
            if row:
                return row["id"]
            return c.execute(
                "INSERT INTO sources(url,file_path,raw_path,sha256,kind,accessed_at) VALUES (?,?,?,?,?,?)",
                (url, file_path, raw_path, sha256, kind, _now())).lastrowid

    def log_inaccessible(self, url: str, reason: str, project: str | None = None,
                         session_id: int | None = None) -> int:
        with self._tx() as c:
            return c.execute(
                "INSERT INTO inaccessible_sources(project,session_id,url,reason,logged_at) VALUES (?,?,?,?,?)",
                (project, session_id, url, reason, _now())).lastrowid

    def list_inaccessible(self, project: str | None = None) -> list[sqlite3.Row]:
        q, a = "SELECT * FROM inaccessible_sources", ()
        if project:
            q, a = q + " WHERE project=?", (project,)
        return self.conn.execute(q + " ORDER BY id", a).fetchall()

    # ---------- gói thầu ----------
    def add_tender(self, project: str, source_id: int, **f) -> int:
        """Thêm kết quả LCNT. Bắt buộc có nguồn, bằng chứng, mức tin cậy.
        Nếu cùng số TBMT đã có từ nguồn khác mà lệch giá -> giữ cả hai và đánh dấu conflict."""
        unknown = set(f) - _TENDER_FIELDS
        if unknown:
            raise ValueError(f"Trường không hợp lệ: {sorted(unknown)}")
        for req in ("package_name", "evidence", "confidence"):
            if not f.get(req):
                raise ValueError(f"Thiếu trường bắt buộc: {req}")
        if f["confidence"] not in CONFIDENCE:
            raise ValueError(f"confidence phải thuộc {CONFIDENCE}")
        cols = ["project", "source_id", "created_at"] + list(f)
        vals = [project, source_id, _now()] + list(f.values())
        with self._tx() as c:
            try:
                tid = c.execute(
                    f"INSERT INTO tenders({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals).lastrowid
            except sqlite3.IntegrityError as e:
                if "UNIQUE" in str(e):
                    raise ValueError("Gói thầu này (cùng số TBMT) đã có từ nguồn này") from e
                raise
            no = f.get("notice_no")
            if no:
                others = c.execute("SELECT id, package_price, award_price FROM tenders WHERE notice_no=? AND id!=?",
                                   (no, tid)).fetchall()
                differ = [o["id"] for o in others
                          if (o["package_price"], o["award_price"]) != (f.get("package_price"), f.get("award_price"))]
                if differ:
                    ids = differ + [tid]
                    c.execute(f"UPDATE tenders SET conflict=1 WHERE id IN ({','.join('?' * len(ids))})", ids)
            return tid

    def tenders(self, project: str | None = None, *, years: int | None = None,
                as_of: date | None = None, comparable_only: bool = False) -> list[dict]:
        """Danh sách gói thầu kèm tỷ lệ giảm giá; lọc theo cửa sổ N năm tính ngược từ as_of."""
        q, a = "SELECT * FROM tenders WHERE 1=1", []
        if project:
            q += " AND project=?"; a.append(project)
        if years:
            end = as_of or date.today()
            try:
                start = end.replace(year=end.year - years)
            except ValueError:   # 29/02
                start = end.replace(year=end.year - years, day=28)
            q += " AND approval_date >= ? AND approval_date <= ?"; a += [start.isoformat(), end.isoformat()]
        if comparable_only:
            q += " AND comparable=1"
        out = []
        for r in self.conn.execute(q + " ORDER BY approval_date, id", a):
            d = dict(r)
            d["discount_pct"] = discount_pct(d["package_price"], d["award_price"])
            out.append(d)
        return out

    # ---------- đơn giá hạng mục ----------
    _PRICE_COLS = ("category", "item_name", "unit", "price_orig", "currency", "vat_included", "vat_rate", "year",
                   "price_date", "price_kind", "quantity", "vendor", "model", "part_number", "version",
                   "scope_level", "includes", "delivery_terms", "location", "tender_id", "evidence", "confidence",
                   "notes", "extract_version")

    def add_price(self, project: str, source_id: int, **f) -> int:
        """Thêm một mức giá theo tiền gốc. Bắt buộc có giá, bằng chứng, mức tin cậy; trường khác được để trống."""
        unknown = set(f) - set(self._PRICE_COLS)
        if unknown:
            raise ValueError(f"Trường không hợp lệ: {sorted(unknown)}")
        if f.get("confidence") not in CONFIDENCE:
            raise ValueError(f"confidence phải thuộc {CONFIDENCE}")
        if not f.get("evidence"):
            raise ValueError("Thiếu bằng chứng")
        if not f.get("item_name") or not f.get("price_orig"):
            raise ValueError("Thiếu tên hạng mục hoặc giá")
        f.setdefault("category", "khác")
        f["unit"] = f.get("unit") or ""
        f.setdefault("extract_version", records.EXTRACT_VERSION)
        if isinstance(f.get("includes"), dict):
            f["includes"] = json.dumps(f["includes"])
        if f.get("tender_id") is None:          # nguồn chỉ có đúng một gói thì đơn giá thuộc gói đó
            ids = [r[0] for r in self.conn.execute("SELECT id FROM tenders WHERE source_id=? AND project=?",
                                                    (source_id, project))]
            f["tender_id"] = ids[0] if len(ids) == 1 else None
        vnd = f["price_orig"] if f.get("currency") == "VND" else None
        cols = ["project", "source_id", "created_at", "price_vnd", *f]
        with self._tx() as c:
            return c.execute(f"INSERT INTO unit_prices({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                             [project, source_id, _now(), vnd, *f.values()]).lastrowid

    def add_unit_price(self, project: str, source_id: int, *, price_vnd: float, **f) -> int:
        """Lối tắt khi người gọi biết chắc giá là VNĐ."""
        return self.add_price(project, source_id, price_orig=price_vnd, currency="VND", **f)

    def unit_prices(self, project: str) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT u.*, s.url AS source_url, s.file_path AS source_file, s.accessed_at FROM unit_prices u "
            "JOIN sources s ON s.id=u.source_id WHERE u.project=? ORDER BY u.id", (project,))]

    def price_stats(self, category: str, project: str | None = None) -> dict | None:
        """min / trung vị / max / số mẫu thô của các giá VNĐ trong một nhóm (không lọc phạm vi)."""
        q, a = "SELECT price_vnd FROM unit_prices WHERE category=? AND price_vnd IS NOT NULL", [category]
        if project:
            q += " AND project=?"; a.append(project)
        v = [r[0] for r in self.conn.execute(q, a)]
        return {"min": min(v), "median": statistics.median(v), "max": max(v), "n": len(v)} if v else None

    # ---------- phiên ----------
    def start_session(self, project: str, agent: str, prompt_version: str | None = None) -> int:
        with self._tx() as c:
            return c.execute("INSERT INTO sessions(project,agent,prompt_version,started_at) VALUES (?,?,?,?)",
                             (project, agent, prompt_version, _now())).lastrowid

    def end_session(self, session_id: int, *, done: str = "", sources_used: str = "",
                    errors: str = "", open_items: str = "") -> None:
        with self._tx() as c:
            c.execute("UPDATE sessions SET ended_at=?, done=?, sources_used=?, errors=?, open_items=? WHERE id=?",
                      (_now(), done, sources_used, errors, open_items, session_id))

    def get_session(self, session_id: int) -> dict | None:
        r = self.conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        return dict(r) if r else None

    # ---------- feedback ----------
    def add_feedback(self, *, review_date: str, output_ref: str, verdict: str, comment: str = "",
                     prompt_suggestion: str = "", session_id: int | None = None) -> int:
        with self._tx() as c:
            return c.execute(
                "INSERT INTO feedback(session_id,review_date,output_ref,verdict,comment,prompt_suggestion,created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (session_id, review_date, output_ref, verdict, comment, prompt_suggestion, _now())).lastrowid

    def feedback(self, *, review_date: str | None = None, only_unapplied: bool = False) -> list[dict]:
        q, a = "SELECT * FROM feedback WHERE 1=1", []
        if review_date:
            q += " AND review_date=?"; a.append(review_date)
        if only_unapplied:
            q += " AND applied=0"
        return [dict(r) for r in self.conn.execute(q + " ORDER BY id", a)]

    def mark_feedback_applied(self, ids: list[int]) -> None:
        with self._tx() as c:
            c.executemany("UPDATE feedback SET applied=1 WHERE id=?", [(i,) for i in ids])
