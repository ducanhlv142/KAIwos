import sqlite3
from datetime import date

import pytest

from kaiwos.db import Database


@pytest.fixture()
def db():
    d = Database(":memory:")
    yield d
    d.close()


def _tender(db, src, **kw):
    base = dict(package_name="Gói giả lập", notice_no="TBMT-001", package_price=1000.0, award_price=900.0,
                approval_date="2025-06-01", evidence="trích dẫn giả lập", confidence="Cao")
    base.update(kw)
    return db.add_tender("TEST", src, **base)


def test_source_dedup_by_hash_and_url(db, tmp_path):
    f = tmp_path / "a.pdf"; f.write_bytes(b"x")
    a = db.add_source(file_path="a.pdf", raw_path=str(f), kind="manual")
    b = db.add_source(file_path="copy.pdf", raw_path=str(f), kind="manual")
    assert a == b
    assert db.add_source(url="http://x") == db.add_source(url="http://x")
    with pytest.raises(sqlite3.IntegrityError):
        db.add_source()      # phải có url hoặc file


def test_tender_requires_evidence_and_valid_confidence(db):
    s = db.add_source(url="http://a")
    with pytest.raises(ValueError):
        db.add_tender("TEST", s, package_name="x", confidence="Cao", evidence="")
    with pytest.raises(ValueError):
        _tender(db, s, confidence="Chắc chắn")
    with pytest.raises(ValueError):
        _tender(db, s, bogus=1)
    with pytest.raises(sqlite3.IntegrityError):
        db.add_tender("TEST", 999, package_name="x", evidence="e", confidence="Cao")   # nguồn không tồn tại


def test_discount_and_window(db):
    s = db.add_source(url="http://a")
    _tender(db, s, notice_no="A", approval_date="2025-06-01")
    _tender(db, s, notice_no="B", approval_date="2021-01-01")      # ngoài 3 năm
    r = db.tenders("TEST", years=3, as_of=date(2026, 12, 9))
    assert [t["notice_no"] for t in r] == ["A"] and r[0]["discount_pct"] == pytest.approx(10.0)
    assert db.tenders("OTHER") == []                                # không trộn dự án


def test_conflict_between_sources_keeps_both(db):
    s1, s2 = db.add_source(url="http://a"), db.add_source(url="http://b")
    _tender(db, s1)
    _tender(db, s2, award_price=950.0)
    rows = db.tenders("TEST")
    assert len(rows) == 2 and all(r["conflict"] == 1 for r in rows)
    with pytest.raises(ValueError):
        _tender(db, s1)                                              # trùng cùng nguồn


def test_no_conflict_when_identical(db):
    s1, s2 = db.add_source(url="http://a"), db.add_source(url="http://b")
    _tender(db, s1); _tender(db, s2)
    assert all(r["conflict"] == 0 for r in db.tenders("TEST"))


def test_unit_price_stats(db):
    s = db.add_source(url="http://a")
    for p in (10, 30, 20):
        db.add_unit_price("TEST", s, category="gió", item_name="x", unit="bộ", price_vnd=p,
                          evidence="e", confidence="Trung bình")
    assert db.price_stats("gió") == {"min": 10, "median": 20, "max": 30, "n": 3}
    assert db.price_stats("không có") is None


def test_session_inaccessible_feedback(db):
    sid = db.start_session("TEST", "agent1", "v0.1")
    db.log_inaccessible("http://captcha", "captcha", project="TEST", session_id=sid)
    db.end_session(sid, done="ok", errors="1 nguồn bị chặn")
    assert db.get_session(sid)["ended_at"] and db.list_inaccessible("TEST")[0]["reason"] == "captcha"
    fid = db.add_feedback(review_date="2026-12-09", output_ref="A1.xlsx!Bang_A:3", verdict="sai", session_id=sid)
    with pytest.raises(sqlite3.IntegrityError):
        db.add_feedback(review_date="2026-12-09", output_ref="x", verdict="có thể")
    assert len(db.feedback(only_unapplied=True)) == 1
    db.mark_feedback_applied([fid])
    assert db.feedback(only_unapplied=True) == []


def test_persist_on_disk(tmp_path):
    p = tmp_path / "d" / "k.db"
    with Database(p) as d:
        d.add_source(url="http://a")
    with Database(p) as d:
        assert d.conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 1
