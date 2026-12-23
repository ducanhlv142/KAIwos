"""Rà soát theo file prompt ngày 23/12/2026: test tái hiện từng lỗi (dữ liệu GIẢ LẬP)."""
import pytest
from test_plans import _snap

from kaiwos import config
from kaiwos.db import Database
from kaiwos.plans import data, engine, report, run
from kaiwos.ui_helpers import list_inputs, save_upload


# ---------- HSMT đánh giá theo giá thấp nhất ----------
def test_lowest_price_method_does_not_crash_and_picks_the_cheapest(tmp_path):
    snap = _snap(mode="HSMT", evaluation={"method": "gia_thap_nhat", "page": 45})
    with Database(":memory:") as db:
        out = run.run(db, None, "P", snap, tmp_path)
    res = out["result"]
    best = next(r for r in res["results"] if r["code"] == res["best"])
    assert best["total"] == min(r["total"] for r in res["results"])
    assert res["sensitivity"] == []                      # HSMT đã chốt cách chấm: không thử đổi trọng số


# ---------- chưa chấm thì không có baseline ----------
def test_unscored_plans_never_become_baseline(tmp_path):
    snap = _snap(mode="HSMT")
    plans, why = engine.build_plans(snap, 10)
    res = engine.evaluate(snap, plans)
    assert res["best"] is None
    text = " ".join(v for _, v in report._summary(snap, plans, res, why))
    assert "None" not in text and "phương pháp đánh giá" in text
    report.write_all(tmp_path, "P", snap, plans, res, why, {})


# ---------- không trộn dữ liệu giữa các dự án ----------
@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "settings", lambda: {"project": {"default": "AWOS-04"}})
    folder = tmp_path / "input" / "project"
    folder.mkdir(parents=True)
    (folder / "bang_ke.xlsx").write_bytes(b"cu")
    return tmp_path


def test_other_project_never_sees_files_of_the_default_project(root):
    shared = root / "input" / "project" / "bang_ke.xlsx"
    assert config.project_file("AWOS-04", "bang_ke.xlsx", root) == shared        # dữ liệu cũ vẫn dùng được
    other = config.project_file("Phú Quốc", "bang_ke.xlsx", root)
    assert not other.exists() and other.parent.name == "Phú Quốc"
    assert list_inputs(root, "project", "Phú Quốc") == []
    saved = save_upload(root, "project", "bang_ke.xlsx", b"moi", project="Phú Quốc")
    assert saved == other and list_inputs(root, "project", "Phú Quốc") == [saved]
    assert list_inputs(root, "project", "AWOS-04") == [shared]
    assert config.project_folder("awos-04 ", root) == shared.parent               # gõ hoa thường khác vẫn là một dự án
    assert config.project_folder("..", root).parent == root / "input" / "du_an"   # tên lạ không thoát ra ngoài


def test_evaluation_method_belongs_to_one_project(root):
    old = {"plans": {"evaluation": {"method": "gia_thap_nhat", "page": 45}}}
    assert data.evaluation_of(old, "AWOS-04")["page"] == 45 and data.evaluation_of(old, "Phú Quốc") is None
    new = {"plans": {"evaluation": {"Phú Quốc": {"method": "gia_thap_nhat", "page": 7}}}}
    assert data.evaluation_of(new, "Phú Quốc")["page"] == 7 and data.evaluation_of(new, "AWOS-04") is None
