"""Test kho pháp luật bằng văn bản GIẢ LẬP (không phải nội dung luật thật)."""
import hashlib
from datetime import date
from pathlib import Path

import pytest

from kaiwos.legal import LegalStore, Registry, guess_doc_no, ingest_legal, split_legal
from kaiwos.legal.store import _tokens
from kaiwos.readers import read_any

LAW = """CỘNG HÒA GIẢ LẬP
Số: 99/2099/QH99
Chương I
Điều 1. Phạm vi điều chỉnh giả lập
Luật giả lập này quy định về việc mua sắm thiết bị thử nghiệm.
Điều 2. Bảo đảm dự thầu giả lập
1. Nhà thầu phải nộp bảo đảm dự thầu trước thời điểm đóng thầu.
2. Mức bảo đảm dự thầu tối đa là một phần trăm giá gói thầu.
Điều 3. Thời gian hiệu lực hợp đồng
1. Hợp đồng có hiệu lực kể từ ngày ký kết giữa hai bên.
"""


def fake_embedder(texts):
    """Túi từ băm 64 chiều: đủ để test luồng nạp/tìm, không cần tải mô hình."""
    out = []
    for t in texts:
        v = [0.0] * 64
        for tok in _tokens(t):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % 64] += 1
        n = sum(x * x for x in v) ** 0.5 or 1
        out.append([x / n for x in v])
    return out


@pytest.fixture()
def law_doc(tmp_path):
    p = tmp_path / "luat_gia_lap.txt"
    p.write_text(LAW, encoding="utf-8")
    return read_any(p)


def test_split_articles_and_clauses(law_doc):
    ch = split_legal(law_doc)
    labels = [c.label() for c in ch]
    assert "Điều 2, khoản 1" in labels and "Điều 2, khoản 2" in labels and "Điều 3, khoản 1" in labels
    assert next(c for c in ch if c.label() == "Điều 2, khoản 2").text.startswith("Mức bảo đảm")


def test_split_long_clause_stays_under_limit(tmp_path):
    p = tmp_path / "d.txt"
    p.write_text("Điều 1. Dài\n1. " + "Câu thử nghiệm số một. " * 100, encoding="utf-8")
    ch = split_legal(read_any(p), max_chars=300)
    assert len(ch) > 3 and all(len(c.text) <= 300 for c in ch)


def test_guess_doc_no(law_doc):
    assert guess_doc_no(law_doc.text, "x.txt") == "99/2099/QH99"
    assert guess_doc_no("không có", "214-2025-ND.pdf") is None


def test_store_search_and_citation(tmp_path, law_doc):
    s = LegalStore(tmp_path / "vs", embedder=fake_embedder, collection="test_1")
    assert s.add_document(law_doc, doc_no="99/2099/QH99", doc_title="Luật Giả Lập") >= 4
    hit = s.search("mức bảo đảm dự thầu tối đa", k=3)[0]
    assert hit.article == "2" and hit.clause == "2" and "Luật Giả Lập" in hit.citation()
    assert "Điều 2, khoản 2" in hit.citation() and "trang 1" in hit.citation()
    assert s.search("mức bảo đảm", doc_no="khac") == []


def test_reingest_replaces(tmp_path, law_doc):
    s = LegalStore(tmp_path / "vs", embedder=fake_embedder, collection="test_2")
    n1 = s.add_document(law_doc, doc_no="99/2099/QH99", doc_title="L")
    s.add_document(law_doc, doc_no="99/2099/QH99", doc_title="L")
    assert s.count() == n1 and s.doc_nos() == ["99/2099/QH99"]


def test_ingest_folder(tmp_path):
    folder = tmp_path / "legal"; folder.mkdir()
    (folder / "a.txt").write_text(LAW, encoding="utf-8")
    (folder / "b.txt").write_text("Điều 1. X\nkhông có số hiệu", encoding="utf-8")
    reg = Registry(tmp_path / "reg.yaml")
    rep = ingest_legal(LegalStore(tmp_path / "vs", embedder=fake_embedder, collection="test_3"), reg, folder)
    assert rep.ingested[0].startswith("99/2099/QH99") and rep.unknown_no == ["b.txt"]
    assert rep.not_in_registry == ["99/2099/QH99"]


def _reg(tmp_path, docs):
    import yaml
    p = tmp_path / "r.yaml"
    p.write_text(yaml.safe_dump({"documents": docs}, allow_unicode=True), encoding="utf-8")
    return Registry(p)


def test_registry_never_assumes_validity(tmp_path):
    r = _reg(tmp_path, [{"doc_no": "1/2000/X", "title": "A", "status": "con_hieu_luc"},      # thiếu verified_on
                        {"doc_no": "2/2000/X", "title": "B", "status": "chua_xac_minh", "verified_on": None}])
    assert not r.check("1/2000/X").citable and "thiếu ngày kiểm tra" in r.check("1/2000/X").message
    assert not r.check("2/2000/X").citable
    assert not r.check("khong/co").citable and "chưa có trong danh mục" in r.check("khong/co").message


def test_registry_status_and_staleness(tmp_path):
    today = date(2026, 12, 9)
    r = _reg(tmp_path, [
        {"doc_no": "A", "title": "A", "status": "con_hieu_luc", "verified_on": date(2026, 12, 1)},
        {"doc_no": "B", "title": "B", "status": "con_hieu_luc", "verified_on": date(2026, 9, 1)},
        {"doc_no": "C", "title": "C", "status": "bi_thay_the", "replaced_by": "A", "verified_on": date(2026, 12, 1)},
        {"doc_no": "D", "title": "D", "status": "da_sua_doi", "amended_by": ["A"], "verified_on": date(2026, 12, 1)}])
    assert r.check("A", today).citable and "CẢNH BÁO" not in r.check("A", today).message
    assert "quá 30 ngày" in r.check("B", today).message
    c = r.check("C", today)
    assert not c.citable and "thay thế bởi A" in c.message
    assert "đối chiếu" in r.check("D", today).message


def test_registry_mark_verified_persists(tmp_path):
    r = _reg(tmp_path, [{"doc_no": "A", "title": "A", "status": "chua_xac_minh"}])
    r.mark_verified("a", "con_hieu_luc", date(2026, 12, 9), "https://example.test")
    assert Registry(r.path).check("A", date(2026, 12, 9)).citable
    with pytest.raises(ValueError):
        r.mark_verified("A", "tuy_y", date.today())


def test_default_registry_all_unverified():
    reg = Registry()
    assert reg.docs and all(not reg.check(d["doc_no"]).citable for d in reg.docs.values())


@pytest.mark.skipif(not (Path(__file__).parents[1] / "data" / "models").exists(), reason="chưa tải mô hình")
def test_real_multilingual_model_semantic(tmp_path, law_doc):
    s = LegalStore(tmp_path / "vs", collection="t_real")          # fastembed thật
    s.add_document(law_doc, doc_no="99/2099/QH99", doc_title="Luật Giả Lập")
    top = s.search("Nhà thầu phải đặt tiền đảm bảo khi tham gia đấu thầu", k=2)
    assert top[0].article == "2"                                   # hiểu ý dù khác từ ngữ
