from pathlib import Path

import pytest

from kaiwos.ui_helpers import list_inputs, parse_budget, safe_name, save_upload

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


def test_app_renders_without_exception():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert len(at.tabs) == 7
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

    import kaiwos.storage

    f = tmp_path / "a.xlsx"
    f.write_bytes(b"x")
    monkeypatch.setattr(kaiwos.storage, "list_runs", lambda paths, project=None: [(tmp_path, [f])])
    at = AppTest.from_file(APP, default_timeout=30).run()
    buttons = at.get("download_button")
    assert not at.exception and buttons
    assert all(b.proto.deferred_file_id and not b.proto.url for b in buttons)


def test_hero_escapes_project_and_shows_airports_only_when_known():
    from kaiwos.ui_theme import hero_html

    assert "VVDN" in hero_html("awos-04") and "VVDN" not in hero_html("Dự án khác")
    assert "<script>" not in hero_html("<script>alert(1)</script>")


def test_last_runs_takes_newest_per_agent():
    from kaiwos.ui_theme import agent_cards_html, last_runs

    runs = last_runs(["2026-12-09_1425_agent1", "2026-12-11_0912_agent1", "2026-12-09_review"])
    assert runs == {"agent1": "11/12 09:12"}
    assert agent_cards_html("all", runs).count("kw-card on") == 3


def test_scene_is_valid_svg_image():
    from xml.dom.minidom import parseString

    from kaiwos.ui_theme import _scene, hero_html

    doc = parseString(_scene().strip())
    assert doc.documentElement.tagName == "svg" and "@keyframes kw-sway" in _scene()
    assert "data:image/svg+xml;base64," in hero_html("AWOS-04")


def test_template_upload_goes_to_templates_folder(tmp_path):
    p = save_upload(tmp_path, "templates", "Tuyen bo cu.docx", b"x")
    assert p.parent == tmp_path / "input" / "templates" and p.suffix == ".docx"


@pytest.mark.parametrize("kind", ["Thiết bị", "Tiêu chuẩn", "Đối chiếu", "Đối thủ", "Nhà thầu"])
def test_kho_sections_render_next_to_flow_tab_without_duplicate_keys(kind):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=60).run()
    next(b for b in at.button_group if b.key == "kho_kind").set_value(kind).run()
    assert not at.exception, [e.value for e in at.exception]


def test_flow_tab_has_plan_and_statement_controls_once():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    labels = [b.label for b in at.button]
    assert labels.count("Lập và so phương án") == 1 and labels.count("Lập Tuyên bố đáp ứng") == 1


def test_rival_section_compares_makers_and_leaves_unknown_price_blank(tmp_path, monkeypatch):
    """Mục Đối thủ với dữ liệu giả lập: chọn hãng, bảng so, giá trống khi chưa có."""
    from streamlit.testing.v1 import AppTest

    import test_hang
    from kaiwos.config import get_paths
    from kaiwos.db import Database

    monkeypatch.setenv("KAIWOS_OUTPUT_DIR", str(tmp_path))
    paths = get_paths()
    paths.db.parent.mkdir(parents=True, exist_ok=True)
    with Database(paths.db) as db:
        test_hang._kho(db)
        db.conn.commit()
    at = AppTest.from_file(APP, default_timeout=60).run()
    next(b for b in at.button_group if b.key == "kho_kind").set_value("Đối thủ").run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.selectbox(key="mine_AWOS-04").value is None and any("Chưa chọn hãng" in i.value for i in at.info)    # không mặc định hãng nào
    assert at.button(key="flow_compete").disabled
    at.selectbox(key="mine_AWOS-04").set_value("All Weather Inc. (AWI)").run()
    assert not at.button(key="flow_compete").disabled
    assert not at.exception, [e.value for e in at.exception]
    table = next(d.value for d in at.dataframe if "So với Vaisala" in d.value.columns)
    assert {"Mình hơn", "Mình kém"} <= set(table["So với Vaisala"])
    price = next(d.value for d in at.dataframe if "Giá gốc" in d.value.columns)
    assert list(price["Hãng"]) == ["All Weather Inc. (AWI)", "Vaisala"] and price["Giá gốc"].isna().all()
    chosen = at.multiselect(key="rivals_AWOS-04_All Weather Inc. (AWI)_cảm biến gió").value
    assert "Vaisala" in chosen and "ADB SAFEGATE" not in chosen
    at.selectbox(key="model_AWOS-04_All Weather Inc. (AWI)_cảm biến gió").set_value("2041C").run()
    assert not at.exception and any("2041C" in c for d in at.dataframe for c in map(str, d.value.columns))
    at.selectbox(key="mine_AWOS-04").set_value("Vaisala").run()                  # đảo vai: AWI thành đối thủ
    assert not at.exception and any("So với All Weather Inc. (AWI)" in d.value.columns for d in at.dataframe)
    next(b for b in at.button if b.label == "Lập file So_sanh_doi_thu.xlsx").click().run()
    assert not at.exception and (tmp_path / "AWOS-04" / "B2_chien_luoc" / "So_sanh_doi_thu.xlsx").is_file()
