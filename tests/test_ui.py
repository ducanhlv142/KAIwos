from pathlib import Path

import pytest

from kaiwos.ui_helpers import list_inputs, list_outputs, parse_budget, safe_name, save_upload

APP = str(Path(__file__).resolve().parents[1] / "src" / "kaiwos" / "app.py")


def test_safe_name_strips_paths():
    assert safe_name(r"..\..\evil/../a b.pdf") == "a b.pdf"
    assert safe_name("///") == "file"


def test_save_upload_no_overwrite_and_validation(tmp_path):
    p1 = save_upload(tmp_path, "manual", "kq.pdf", b"1")
    p2 = save_upload(tmp_path, "manual", "kq.pdf", b"2")
    assert p1 != p2 and p1.read_bytes() == b"1" and p2.name == "kq_1.pdf"
    assert list_inputs(tmp_path, "manual") == sorted([p1, p2])
    with pytest.raises(ValueError):
        save_upload(tmp_path, "manual", "x.exe", b"")
    with pytest.raises(ValueError):
        save_upload(tmp_path, "../etc", "x.pdf", b"")
    assert (tmp_path / "input" / "manual" / "evil.pdf").exists() is False
    assert save_upload(tmp_path, "manual", "../../evil.pdf", b"x").parent == tmp_path / "input" / "manual"


def test_parse_budget():
    assert parse_budget("") is None
    assert parse_budget("12.500.000.000") == 12_500_000_000
    for bad in ("abc", "0", "12,5 tỷ"):
        with pytest.raises(ValueError):
            parse_budget(bad)


def test_list_outputs_newest_first(tmp_path):
    for n in ("2026-01-01_0900_a1", "2026-02-01_0900_a2"):
        (tmp_path / "output" / n).mkdir(parents=True)
        (tmp_path / "output" / n / "f.xlsx").write_bytes(b"")
    assert [d.name for d, _ in list_outputs(tmp_path)][0].startswith("2026-02")


def test_app_renders_without_exception():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert len(at.tabs) == 4
    assert at.text_input(key="project").value == "AWOS-04"


def test_app_run_without_boq_agent3_shows_info():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.session_state["agent_choice"] = "Agent 3 – Bản chào"
    at.run()
    assert not at.exception
    assert any("bảng kê" in i.body.lower() for i in at.info)


def test_download_buttons_do_not_prefetch_files(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    import kaiwos.ui_helpers

    f = tmp_path / "a.xlsx"
    f.write_bytes(b"x")
    monkeypatch.setattr(kaiwos.ui_helpers, "list_outputs", lambda root: [(tmp_path, [f])])
    at = AppTest.from_file(APP, default_timeout=30).run()
    buttons = at.get("download_button")
    assert not at.exception and buttons
    assert all(b.proto.deferred_file_id and not b.proto.url for b in buttons)
