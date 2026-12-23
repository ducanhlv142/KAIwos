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


# ---------- đối chiếu kỹ thuật không còn kẹt ở "Chưa rõ" ----------
def _kho(db, rows):
    s = db.add_source(file_path="d.pdf", sha256="d")
    db.conn.execute("INSERT INTO documents(id,kind,sha256,source_id,title,file_path,pages,added_at) "
                    "VALUES (1,'thiet_bi','d',?,'d.pdf','d.pdf',1,'x')", (s,))
    for device, model, name, value, unit, cond in rows:
        db.conn.execute("INSERT INTO equipment_params(document_id,vendor,model,device_type,name,value,unit,condition,"
                        "page,quote,created_at) VALUES (1,'Acme',?,?,?,?,?,?,1,'q','x')",
                        (model, device, name, value, unit, cond))


def _doc(db, tmp_path, *reqs, role="BCNCKT", name="bc.txt"):
    import json

    from kaiwos.llm import FakeClient
    from kaiwos.match import requirements as rq

    f = tmp_path / name
    f.write_text("\n".join(r["quote"] for r in reqs), encoding="utf-8")
    rq.read(db, FakeClient([json.dumps({"requirements": list(reqs)})]), "P", f, role=role)
    if role == "HSMT":
        rq.confirm(db, "P", name)


def _yc(text, device, param, op, value, unit=None, cond=None):
    return {"item": device, "device_type": device, "requirement": text, "quote": text, "logic": "VÀ",
            "conditions": [{"param": param, "op": op, "value": value, "value_max": None, "unit": unit, "condition": cond}]}


NEW = _yc("Thiết bị đo gió phải mới 100%", "cảm biến gió", "yeu_cau_chung", "text", "mới 100%")
SPEED = _yc("Sai số tốc độ gió không quá 0,5 m/s", "cảm biến gió", "accuracy", "<=", "0,5", "m/s")


def _results(db):
    from kaiwos.match import report as mr

    return [r["result"] for r in mr.matrix(db, "P")[2]]


def test_speed_and_direction_accuracy_are_not_a_conflict(tmp_path):
    with Database(":memory:") as db:
        _kho(db, [("cảm biến gió", "W1", "accuracy", "0.3", "m/s", None), ("cảm biến gió", "W1", "accuracy", "3", "°", None),
                  ("cảm biến gió", "W2", "accuracy", "0.3", "m/s", None), ("cảm biến gió", "W2", "accuracy", "0.9", "m/s", None)])
        _doc(db, tmp_path, SPEED)
        assert _results(db) == ["DAT", "CHUA_RO"]                    # W2: hai tài liệu nói khác nhau thật


def test_value_at_the_required_condition_is_used(tmp_path):
    with Database(":memory:") as db:
        _kho(db, [("tầm nhìn/RVR", "V1", "accuracy", "10", "%", "50 m – 1500 m"),
                  ("tầm nhìn/RVR", "V1", "accuracy", "20", "%", "1500 m - 10000 m")])
        _doc(db, tmp_path, _yc("Sai số 10 % ở 50-1500 m", "tầm nhìn/RVR", "accuracy", "<=", "10", "%", "50 m - 1500 m"),
             _yc("Sai số 10 % ở 1500-10000 m", "tầm nhìn/RVR", "accuracy", "<=", "10", "%", "1500 m - 10000 m"),
             _yc("Sai số 10 %", "tầm nhìn/RVR", "accuracy", "<=", "10", "%"))
        assert _results(db) == ["DAT", "KHONG_DAT", "CHUA_RO"]


def test_person_can_settle_a_qualitative_requirement(tmp_path):
    from kaiwos.match import requirements as rq
    from kaiwos.match import reviews

    with Database(":memory:") as db:
        _kho(db, [("cảm biến gió", "W1", "accuracy", "0.3", "m/s", None)])
        _doc(db, tmp_path, NEW, SPEED)
        assert _results(db) == ["CHUA_RO", "DAT"]
        req = rq.active(db, "P")[1][0]
        with pytest.raises(ValueError, match="căn cứ"):
            reviews.save(db, "P", req, "Acme W1", "DAT", basis=" ", reviewer="Đức")
        reviews.save(db, "P", req, "Acme W1", "DAT", basis="cam kết của hãng", reviewer="Đức")
        assert _results(db) == ["DAT", "DAT"]
        snap = data.snapshot(db, "P", None, tmp_path / "khong.xlsx", {})
        assert snap["candidates"]["cảm biến gió"][0]["unclear"] == 0
        reviews.remove(db, "P", req, "Acme W1")
        assert _results(db) == ["CHUA_RO", "DAT"]


def test_review_never_hides_a_failure_and_expires_when_the_threshold_changes(tmp_path):
    from kaiwos.match import requirements as rq
    from kaiwos.match import reviews

    with Database(":memory:") as db:
        _kho(db, [("cảm biến gió", "W1", "accuracy", "0.6", "m/s", None)])
        _doc(db, tmp_path, SPEED)
        with pytest.raises(ValueError, match="Không đạt"):
            reviews.save(db, "P", rq.active(db, "P")[1][0], "Acme W1", "DAT", basis="b", reviewer="Đức", current="KHONG_DAT")
        soft = _yc("Có chống sét 10 kA", "cảm biến gió", "surge", ">=", "10", "kA")
        _doc(db, tmp_path, soft, name="b2.txt")
        reviews.save(db, "P", rq.active(db, "P")[1][0], "Acme W1", "DAT", basis="b", reviewer="Đức")
        assert _results(db) == ["DAT"]
        _doc(db, tmp_path, _yc("Có chống sét 20 kA", "cảm biến gió", "surge", ">=", "20", "kA"), role="HSMT", name="h.txt")
        assert _results(db) == ["CHUA_RO"]


# ---------- người nhập phần giá còn thiếu ----------
def _price(db, **kw):
    s = db.add_source(file_path="hd.pdf", sha256="hd")
    return db.add_price("P", s, **{"category": "ánh sáng nền", "item_name": "Thiết bị đo ánh sáng nền", "unit": "",
                                   "price_orig": 350e6, "currency": "VND", "evidence": "350 triệu", "confidence": "Thấp", **kw})


def test_missing_price_fields_can_be_filled_by_a_person():
    from kaiwos.pricing import manual, records

    with Database(":memory:") as db:
        pid = _price(db, vendor="Alpha")
        status = lambda: records.evaluate(db.unit_prices("P"), {})[0]["status"]
        values = {"unit": "bộ", "scope_level": "bo", "phu_kien": True, "lap_dat": False, "vat_included": False,
                  "price_date": "2025-03-05", "vendor": "Hãng khác"}
        with pytest.raises(ValueError, match="căn cứ"):
            manual.fill(db, pid, values, who="Đức", basis="")
        got = manual.fill(db, pid, values, who="Đức", basis="phụ lục hợp đồng trang 4")
        assert "vendor" not in got and status() == "THAM_KHAO"       # không ghi đè; số vẫn chưa được đối chiếu
        manual.fill(db, pid, {}, who="Đức", basis="đối chiếu bản giấy", verified=True)
        row = db.unit_prices("P")[0]
        assert status() == "DUNG_DUOC" and row["vendor"] == "Alpha" and "phụ lục hợp đồng trang 4" in row["notes"]
        assert row["edited_by"] == "Đức"
        with pytest.raises(ValueError):
            manual.fill(db, pid, {"price_orig": 1}, who="Đức", basis="x")


def test_reextract_keeps_prices_edited_by_a_person(tmp_path):
    from kaiwos.llm import FakeClient
    from kaiwos.pricing import manual, reextract

    with Database(":memory:") as db:
        pid = _price(db, extract_version=0)
        manual.fill(db, pid, {"unit": "bộ"}, who="Đức", basis="x")
        rep = reextract.reextract(db, FakeClient([]), "P")
        assert db.unit_prices("P")[0]["id"] == pid and any("nhập tay" in x for x in rep.lost)


def test_statement_uses_the_review_but_not_its_internal_basis(tmp_path):
    import docx
    import test_statement as ts

    from kaiwos.match import requirements as rq
    from kaiwos.match import reviews
    from kaiwos.statement import build

    warranty = _yc("Bảo hành 24 tháng", "bảo hành", "yeu_cau_chung", "text", "24 tháng")
    with Database(":memory:") as db:
        _doc(db, tmp_path, NEW, warranty, role="HSMT", name="h.txt")
        ts._kho(db)
        ts._approve(db)
        by = {r["quote"]: r for r in rq.active(db, "P")[1]}
        reviews.save(db, "P", by[NEW["quote"]], "Omega NEW-W1", "DAT", basis="anh X nói miệng", reviewer="Đức",
                     offer="Hàng mới 100%", proof="Thư cam kết của hãng")
        reviews.save(db, "P", by[warranty["quote"]], reviews.NO_MODEL, "DAT", basis="giám đốc chốt", reviewer="Đức",
                     offer="Bảo hành 24 tháng", proof="Cam kết bảo hành")
        with pytest.raises(ValueError, match="model"):          # cảm biến thì phải duyệt cho một model cụ thể
            reviews.save(db, "P", by[NEW["quote"]], reviews.NO_MODEL, "DAT", basis="b", reviewer="Đức")
        out = build.make(db, "P", ts._template(tmp_path / "t").parent, tmp_path / "out")
    assert out["pending"] == 0
    cells = [c.text for r in docx.Document(str(out["docx"])).tables[0].rows for c in r.cells]
    text = " ".join(cells)
    assert cells.count("Đáp ứng") == 2 and "Thư cam kết của hãng" in text and "Bảo hành 24 tháng" in text
    assert "nói miệng" not in text and "giám đốc" not in text


def test_standard_outside_the_list_can_be_confirmed_once_its_file_is_in_store(tmp_path):
    from kaiwos.kho import standards
    from kaiwos.legal import Registry

    reg = Registry(tmp_path / "reg.yaml")
    with Database(":memory:") as db:
        with pytest.raises(ValueError):
            standards.confirm(db, reg, "TCCS 99:2025", "con_hieu_luc")
        s = db.add_source(file_path="t.pdf", sha256="t")
        db.conn.execute("INSERT INTO documents(kind,sha256,source_id,title,file_path,pages,meta,added_at) VALUES "
                        "('tieu_chuan','t',?,'t.pdf','t.pdf',1,?,'x')", (s, '{"number": "TCCS 99:2025", "title": "Giả lập"}'))
        standards.confirm(db, reg, "TCCS 99:2025", "con_hieu_luc")
    assert standards.status_text(Registry(tmp_path / "reg.yaml"), "TCCS 99:2025")[0]


def _app(project="P"):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "src/kaiwos/app.py"), default_timeout=60).run()
    at.text_input(key="project").set_value(project).run()
    return at


def test_web_can_review_a_requirement_and_fill_a_price(tmp_path):
    from kaiwos.config import get_paths
    from kaiwos.pricing import records
    from kaiwos.storage import open_database

    db = open_database(get_paths())
    _kho(db, [("cảm biến gió", "W1", "accuracy", "0.3", "m/s", None)])
    _doc(db, tmp_path, NEW, SPEED)
    pid = _price(db)
    db.conn.commit()

    at = _app()
    next(b for b in at.button_group if b.key == "kho_kind").set_value("Đối chiếu").run()
    at.multiselect(key="rv_rows").set_value([at.multiselect(key="rv_rows").options[0]])
    at.text_input(key="rv_basis").set_value("cam kết của hãng")
    at.text_input(key="rv_who").set_value("Đức")
    next(b for b in at.button if b.label == "Ghi kết quả duyệt").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert _results(db) == ["DAT", "DAT"]

    at.selectbox(key="pf_pick").select_index(0).run()
    at.text_input(key=f"pf_vendor_{pid}").set_value("Alpha")
    at.text_input(key="pf_who").set_value("Đức")
    at.text_input(key="pf_basis").set_value("phụ lục hợp đồng")
    next(b for b in at.button if b.label == "Lưu phần bổ sung").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert records.evaluate(db.unit_prices("P"), {})[0]["vendor"] == "Alpha"
    db.close()


@pytest.mark.parametrize("kind, label", [("Thiết bị", "Tìm datasheet trên mạng rồi đọc vào kho"),
                                         ("Tiêu chuẩn", "Tìm tiêu chuẩn công khai rồi đọc vào kho")])
def test_web_has_search_buttons_for_both_stores(kind, label):
    at = _app()
    next(b for b in at.button_group if b.key == "kho_kind").set_value(kind).run()
    assert not at.exception and label in [b.label for b in at.button]


# ---------- phương án sau phát triển từ baseline ----------
def _big(**kw):
    """3 loại thiết bị x 3 model; tổ hợp tốt nhất không trùng hướng khảo sát nào."""
    types = ("cảm biến gió", "khí áp", "lượng mưa")
    lines = [{"key": t, "item": t, "unit": "bộ", "qty": 1.0, "device_type": t} for t in types]
    grid = {"cảm biến gió": [(100, 0), (108, 5), (300, 6)], "khí áp": [(100, 0), (105, 4), (300, 6)],
            "lượng mưa": [(100, 0), (110, 4), (300, 6)]}
    cand = lambda t, i, price, exceed: {
        "id": f"{'ABC'[i]} {t}", "vendor": "ABC"[i], "model": t, "fail": 0, "unclear": 0, "passed": 1,
        "evidence": [f"YC-{t}"], "exceed": exceed, "beats": 0, "price": float(price), "cost": price * 0.8,
        "price_src": "giá vốn", "unclear_reqs": []}
    return _snap(lines=lines, reqs={t: [f"YC-{t}"] for t in types}, line_price={},
                 candidates={t: [cand(t, i, *x) for i, x in enumerate(v)] for t, v in grid.items()}, **kw)


def test_ten_plans_have_ten_configurations_and_later_ones_grow_from_the_baseline():
    snap = _big()
    plans, why = engine.build_plans(snap, 10)
    assert len(plans) == 10 and not why
    assert len({tuple(sorted(p["config"].items())) for p in plans}) == 10
    assert [p["direction"] for p in plans] == ["khảo sát"] * 4 + ["cải tiến"] * 6
    res = engine.evaluate(snap, plans)
    assert res["k"] == 4 and [x["before"] for x in res["log"]] == [p["parent"] for p in plans[4:]]
    assert any(x["replaced"] for x in res["log"])                    # phương án sau thật sự có thể thắng
    score = {r["code"]: r["scores"]["total"] for r in res["results"]}
    assert score[res["best"]] == max(score.values())
    assert all(p["change"] for p in plans[4:])


def test_only_one_direction_may_call_itself_the_best():
    plans, _ = engine.build_plans(_snap(), 10)                       # kho chỉ có 2 model dùng được
    assert [p["name"] for p in plans] == ["Kỹ thuật cao nhất", "Chi phí thấp nhất"]
    snap = _snap()
    snap["candidates"]["cảm biến gió"][1].update(exceed=0, price=100.0, id="AAA")     # một model nhất cả hai mặt
    plans, _ = engine.build_plans(snap, 10)
    assert plans[1]["name"] == "Chi phí thấp – lựa chọn kế tiếp" and "PA01" in plans[1]["change"]


def test_without_a_score_there_is_nothing_to_grow_from():
    plans, why = engine.build_plans(_big(mode="HSMT"), 10)
    assert len(plans) == 4 and "phương pháp đánh giá" in why


def test_joint_venture_is_still_offered():
    t = {"grp": "Liên danh, thầu phụ", "title": "x", "competitor": "c", "usable": 1}
    plans, _ = engine.build_plans(_big(tactics=[t]), 10)
    assert len(plans) == 10 and plans[-1]["participation"] == "Liên danh" and plans[-1]["tactics"] == [0]


def test_writing_prompt_carries_rivals_evidence_and_what_changed(tmp_path):
    import docx

    from kaiwos.llm import FakeClient

    t = {"grp": "Làm nổi điểm mạnh", "title": "Nêu dải đo", "competitor": "Công ty A", "usable": 1, "benefit": "lợi ích X",
         "risk": "", "evidence_needed": "chứng nhận Y", "actions": "", "basis_text": ["trúng gói Z"]}
    rivals = [{"name": "Công ty A", "facts": ["Trúng gói Z"], "strengths": ["đội bảo hành lớn"], "weaknesses": ["ít trạm"]}]
    reply = ('{"focus": "f", "outline": "o", "pros": "p", "cons": "c", "rivals": [{"competitor": "Công ty A", '
             '"their_strength": "đội lớn", "their_weakness": "ít trạm", "our_answer": "nêu số trạm đã làm"}]}')
    with Database(":memory:") as db:
        llm = FakeClient([reply] * 10)
        out = run.run(db, llm, "P", _big(tactics=[t], rivals=rivals), tmp_path)
    for text in ("chứng nhận Y", "trúng gói Z", "đội bảo hành lớn", "ít trạm"):
        assert text in llm.calls[0]
    assert "Phát triển từ" in llm.calls[-1]
    d = docx.Document(str(next(f for f in out["files"] if f.name.startswith("Ho_so"))))
    cells = " ".join(c.text for tb in d.tables for r in tb.rows for c in r.cells)
    assert "nêu số trạm đã làm" in cells


# ---------- báo cáo giá chi tiết ----------
def test_price_report_explains_every_item_and_every_alternative(tmp_path):
    import docx

    snap = _big()
    snap["candidates"]["khí áp"].append({**snap["candidates"]["khí áp"][0], "id": "D khí áp", "vendor": "D", "price": 50.0,
                                         "cost": 40.0, "fail": 2})
    plans, why = engine.build_plans(snap, 10)
    res = engine.evaluate(snap, plans)
    report.write_all(tmp_path, "P", snap, plans, res, why, {})
    d = docx.Document(str(tmp_path / "B3_gia" / "Bao_cao_phuong_an_gia.docx"))
    tables = {t.rows[0].cells[0].text + "/" + str(len(t.columns)): [[c.text for c in r.cells] for r in t.rows] for t in d.tables}
    items = next(v for k, v in tables.items() if k.startswith("Hạng mục/") and "Chênh lệch" in v[0])
    assert len(items) == 1 + 3 + 1 and items[-1][0] == "Tổng cộng"
    money = lambda s: float(s.replace(".", "").replace("₫", "").replace(" ", ""))
    assert sum(money(r[-1]) for r in items[1:-1]) == money(items[-1][-1])        # cộng các dòng ra đúng chênh lệch tổng
    options = next(v for v in tables.values() if v[0][0] == "Loại thiết bị")
    rejected = next(r for r in options if r[1] == "D khí áp")
    assert "2 yêu cầu không đạt" in rejected[-1] and sum("Đang chọn" in r[-1] for r in options) == 3
    text = "\n".join(p.text for p in d.paragraphs)
    assert "None" not in text and "Giá vốn và lợi nhuận" in text


def test_price_report_without_any_price_still_opens(tmp_path):
    snap = _snap(line_price={})
    for c in snap["candidates"]["cảm biến gió"]:
        c.update(price=None, cost=None, price_src="")
    plans, why = engine.build_plans(snap, 10)
    report.write_all(tmp_path, "P", snap, plans, engine.evaluate(snap, plans), why, {})


def test_human_review_is_not_reported_as_a_datasheet_page():
    snap = _big()
    snap["candidates"]["khí áp"][0]["reviewed"] = ["YC-khí áp"]
    plan = {"config": {ln["key"]: snap["candidates"][ln["key"]][0]["id"] for ln in snap["lines"]}, "participation": "Độc lập"}
    proof = {r["key"]: r["proof"] for r in report._config_rows(snap, plan)}
    assert proof["cảm biến gió"] == "1/1 yêu cầu có trang datasheet"
    assert proof["khí áp"] == "0/1 yêu cầu có trang datasheet, 1 do người duyệt"


# ---------- tự soi lại lần hai ----------
def test_review_that_no_longer_matches_is_reported_not_lost_silently(tmp_path):
    import json

    from kaiwos.llm import FakeClient
    from kaiwos.match import requirements as rq
    from kaiwos.match import reviews

    with Database(":memory:") as db:
        _kho(db, [("cảm biến gió", "W1", "accuracy", "0.3", "m/s", None)])
        _doc(db, tmp_path, NEW)
        reviews.save(db, "P", rq.active(db, "P")[1][0], "Acme W1", "DAT", basis="thư hãng", reviewer="Đức")
        assert reviews.orphans(db, "P", rq.active(db, "P")[1]) == []
        again = {"requirements": [{**NEW, "requirement": "Phải mới 100%"}]}          # Claude viết gọn khác lần trước
        rq.read(db, FakeClient([json.dumps(again)]), "P", tmp_path / "bc.txt", again=True)
        assert _results(db) == ["CHUA_RO"]                       # không tự áp lại: có thể là yêu cầu khác
        old = reviews.orphans(db, "P", rq.active(db, "P")[1])
        assert [(o["model"], o["basis"], o["requirement"]) for o in old] == [("Acme W1", "thư hãng", NEW["requirement"])]


def test_confirming_a_standard_never_touches_the_file_under_git(tmp_path):
    from datetime import date

    from kaiwos.legal import Registry

    shared, local = tmp_path / "chung.yaml", tmp_path / "rieng" / "xac_nhan.yaml"
    Registry(shared).save()
    shared.write_text("# ghi chú\ndocuments:\n- {doc_no: A1, status: chua_xac_minh}\n- {doc_no: B2, status: chua_xac_minh}\n",
                      encoding="utf-8")
    before = shared.read_bytes()
    Registry(shared, local=local).mark_verified("A1", "con_hieu_luc", date.today())
    assert shared.read_bytes() == before and "B2" not in local.read_text(encoding="utf-8")
    again = Registry(shared, local=local)
    assert again.check("A1").citable and not again.check("B2").citable


def _open():
    from kaiwos.config import get_paths
    from kaiwos.storage import open_database

    return open_database(get_paths())


def _section(at, kind):
    next(b for b in at.button_group if b.key == "kho_kind").set_value(kind).run()


def test_web_can_undo_a_review_and_shows_reviews_that_no_longer_match(tmp_path):
    from kaiwos.match import requirements as rq
    from kaiwos.match import reviews

    db = _open()
    _kho(db, [("cảm biến gió", "W1", "accuracy", "0.3", "m/s", None)])
    _doc(db, tmp_path, NEW, SPEED)
    req = rq.active(db, "P")[1][0]
    reviews.save(db, "P", req, "Acme W1", "DAT", basis="b", reviewer="Đức")
    reviews.save(db, "P", {**req, "quote": "câu cũ"}, "Acme W1", "DAT", basis="b", reviewer="Đức")
    db.conn.commit()
    at = _app()
    _section(at, "Đối chiếu")
    assert any("không còn khớp" in e.label for e in at.expander)
    at.selectbox(key="rv_undo").select_index(0).run()
    next(b for b in at.button if b.label == "Bỏ kết quả duyệt này").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert _results(db) == ["CHUA_RO", "DAT"]


def test_web_confirms_a_standard_into_the_data_folder():
    from kaiwos.config import get_paths
    from kaiwos.kho import standards

    before = standards.REGISTRY_PATH.read_bytes()
    db = _open()
    s = db.add_source(file_path="t.pdf", sha256="t")
    db.conn.execute("INSERT INTO documents(kind,sha256,source_id,title,file_path,pages,meta,added_at) VALUES "
                    "('tieu_chuan','t',?,'t.pdf','t.pdf',1,?,'x')", (s, '{"number": "TCCS 9"}'))
    db.conn.commit()
    at = _app()
    _section(at, "Tiêu chuẩn")
    at.text_input(key="std_source_url").set_value("cơ quan ban hành")
    at.checkbox(key="std_sure").set_value(True)
    next(b for b in at.button if b.label == "Xác nhận").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert standards.status_text(standards.open_registry(), "TCCS 9")[0]
    assert standards.REGISTRY_PATH.read_bytes() == before
    assert (get_paths().db.parent / "xac_nhan_tieu_chuan.yaml").exists()


def test_model_rejected_by_a_person_is_never_chosen(tmp_path):
    from kaiwos.match import requirements as rq
    from kaiwos.match import reviews

    with Database(":memory:") as db:
        _kho(db, [("cảm biến gió", "W1", "accuracy", "0.3", "m/s", None)])
        _doc(db, tmp_path, NEW)
        reviews.save(db, "P", rq.active(db, "P")[1][0], "Acme W1", "KHONG_DAT", basis="b", reviewer="Đức")
        snap = data.snapshot(db, "P", None, tmp_path / "khong.xlsx", {})
        plans, _ = engine.build_plans(snap, 10)
        assert all(v is None for p in plans for v in p["config"].values())
