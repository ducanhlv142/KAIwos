import sqlite3

import pytest

from kaiwos import config, storage
from kaiwos.db import Database


@pytest.fixture(autouse=True)
def _khong_ep_output(monkeypatch):
    """Ở đây mọi đường dẫn đều nằm trong tmp_path (root=tmp_path) nên bỏ biến ép của conftest."""
    monkeypatch.delenv("KAIWOS_OUTPUT_DIR")


def test_paths_output_setting_is_honoured(tmp_path):
    p = config.get_paths({"paths": {"output": "noi_khac"}}, root=tmp_path)
    assert p.output == tmp_path / "noi_khac"
    assert p.db == tmp_path / "noi_khac" / "_he_thong" / "kaiwos.db"
    assert p.project("AWOS-04") == tmp_path / "noi_khac" / "AWOS-04"


def test_old_default_data_paths_are_not_pinned(tmp_path):
    old = {"paths": {"db": "data/kaiwos.db", "raw": "data/raw", "vectorstore": "data/vectorstore", "output": "output"}}
    p = config.get_paths(old, root=tmp_path)
    assert p.db == tmp_path / "output" / "_he_thong" / "kaiwos.db" and p.raw.parent == p.db.parent


@pytest.mark.parametrize("name", ["../../x", "_he_thong", "a/b:c", "  "])
def test_project_folder_stays_inside_output(tmp_path, name):
    p = config.get_paths({}, root=tmp_path)
    d = p.project(name)
    assert d.parent == p.output and d.name not in ("_he_thong", "_kho", "", "..")


def _old_data(tmp_path):
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    (raw / "a.html").write_text("trang", encoding="utf-8")
    with Database(tmp_path / "data" / "kaiwos.db") as db:
        db.add_source(url="https://x.gov.vn/a", raw_path=str(raw / "a.html"))


def test_migration_copies_verifies_and_keeps_old(tmp_path):
    _old_data(tmp_path)
    p = config.get_paths({}, root=tmp_path)
    assert storage.migrate_legacy(p)
    assert (tmp_path / "data" / "kaiwos.db").exists() and (p.raw / "a.html").read_text(encoding="utf-8") == "trang"
    with Database(p.db) as db:
        row = db.conn.execute("SELECT raw_path FROM sources").fetchone()
    assert row["raw_path"] == str(p.raw / "a.html")
    assert storage.migrate_legacy(p) == []          # chạy lại không làm gì


def test_migration_failure_leaves_no_new_db(tmp_path, monkeypatch):
    _old_data(tmp_path)
    p = config.get_paths({}, root=tmp_path)
    monkeypatch.setattr(storage, "_counts", lambda c, it=iter([{"a": 1}, {"a": 0}]): next(it))
    with pytest.raises(storage.MigrationError):
        storage.migrate_legacy(p)
    assert not p.db.exists() and (tmp_path / "data" / "kaiwos.db").exists()


def test_runs_listed_from_old_and_project_folders(tmp_path):
    p = config.get_paths({}, root=tmp_path)
    for rel in ("2026-01-01_0900_agent1", "AWOS-04/2026-02-01_0900_agent2", "KHAC/2026-03-01_0900_agent1",
                "_he_thong/raw"):
        (p.output / rel).mkdir(parents=True)
        (p.output / rel / "f.txt").write_text("x")
    assert [d.name for d, _ in storage.list_runs(p)] == [
        "2026-03-01_0900_agent1", "2026-02-01_0900_agent2", "2026-01-01_0900_agent1"]
    assert [d.name for d, _ in storage.list_runs(p, project="AWOS-04")] == [
        "2026-02-01_0900_agent2", "2026-01-01_0900_agent1"]


# ---------- nâng cấp schema ----------
def _v1_db(path):
    from kaiwos.db.database import _SCHEMA
    c = sqlite3.connect(path)
    c.executescript(_SCHEMA.read_text(encoding="utf-8"))
    c.execute("INSERT INTO schema_info VALUES ('version','1')")
    c.execute("INSERT INTO sessions(project,agent,started_at) VALUES ('P','agent1','2026-01-01')")
    c.commit()
    c.close()


def test_upgrade_backs_up_and_keeps_rows(tmp_path):
    from kaiwos.db import migrate

    f = tmp_path / "k.db"
    _v1_db(f)
    with Database(f) as db:
        assert db.conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
        assert db.conn.execute("SELECT value FROM schema_info WHERE key='version'").fetchone()[0] == str(migrate.latest())
        db.add_llm_usage({"backend": "x"})
    backups = list((tmp_path / "sao_luu").glob("kaiwos_v1_*.db"))
    assert len(backups) == 1
    with Database(f):
        pass
    assert len(list((tmp_path / "sao_luu").glob("*.db"))) == 1          # đã mới nhất thì không sao lưu nữa


def test_upgrade_rolls_back_on_lost_rows(tmp_path, monkeypatch):
    from kaiwos.db import migrate

    f = tmp_path / "k.db"
    _v1_db(f)
    monkeypatch.setitem(migrate.MIGRATIONS, 2, ["CREATE TABLE tmp_x(a)", "DELETE FROM sessions"])
    with pytest.raises(migrate.UpgradeError):
        Database(f)
    c = sqlite3.connect(f)
    assert c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
    assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='tmp_x'").fetchone()
    assert c.execute("SELECT value FROM schema_info WHERE key='version'").fetchone()[0] == "1"
    c.close()


def test_database_from_newer_version_is_refused(tmp_path):
    from kaiwos.db import migrate

    f = tmp_path / "k.db"
    _v1_db(f)
    c = sqlite3.connect(f)
    c.execute("UPDATE schema_info SET value='99'")
    c.commit()
    c.close()
    with pytest.raises(migrate.UpgradeError):
        Database(f)


def test_cli_writes_under_configured_output(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from kaiwos.cli import app

    monkeypatch.setenv("KAIWOS_OUTPUT_DIR", str(tmp_path / "moi"))
    r = CliRunner().invoke(app, ["run", "agent1", "--project", "AWOS-04", "--no-llm"])
    assert r.exit_code == 0, r.output
    assert list((tmp_path / "moi" / "AWOS-04").glob("*_agent1/A1_Bang_gia_tham_chieu_AWOS.xlsx"))
    assert (tmp_path / "moi" / "_he_thong" / "kaiwos.db").exists()


def test_upgrade_keeps_old_prices_but_not_as_vnd(tmp_path):
    f = tmp_path / "k.db"
    _v1_db(f)
    c = sqlite3.connect(f)
    c.execute("INSERT INTO sources(file_path,kind,accessed_at) VALUES ('a','manual','2026-01-01')")
    c.execute("INSERT INTO unit_prices(project,category,item_name,unit,price_vnd,source_id,evidence,confidence,"
              "created_at) VALUES ('P','khác','x','bộ',5000,1,'e','Cao','2026-01-01')")
    c.commit()
    c.close()
    with Database(f) as db:
        r = db.unit_prices("P")[0]
    assert r["price_orig"] == 5000 and r["currency"] is None and r["price_vnd"] is None and r["extract_version"] == 0
