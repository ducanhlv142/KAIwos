"""Giai đoạn 1: tái hiện các lỗi giá (trộn phạm vi, ngoại tệ, không bóc lại được, không lọc 3 năm)."""
import json
from datetime import date

import openpyxl

from kaiwos.agents.agent1 import build_tables, export_b1
from kaiwos.db import Database
from kaiwos.pricing import fx, records

AS_OF = date(2026, 12, 16)
BOQ = [{"airport": "SB1", "stt": "1", "item": "Cảm biến ánh sáng nền (Background luminance)", "unit": "bộ",
        "qty": 2.0, "group": ""}]


def _add(db, price, *, item="Thiết bị đo ánh sáng nền", src="s", **kw):
    f = dict(category="ánh sáng nền", item_name=item, unit="bộ", evidence=f"{item} {price}", confidence="Cao",
             currency="VND", price_orig=price, price_date="2026-03-01", price_kind="hop_dong")
    f.update(kw)
    return db.add_price("T", db.add_source(file_path=f"{src}{price}.txt"), **f)


def _inc(**kw):
    return {**{k: False for k in records.INCLUDE_KEYS}, **kw}


def _three(db):
    _add(db, 90e6, vendor="Hãng A", model="X", vat_included=0, scope_level="cam_bien", includes=_inc())
    _add(db, 410e6, vendor="Hãng B", vat_included=1, scope_level="bo", includes=_inc(phu_kien=True, lap_dat=True))
    _add(db, 210e6, vat_included=None, scope_level=None, includes={})


def test_three_prices_of_different_things_are_not_merged(tmp_path):
    with Database(":memory:") as db:
        _three(db)
        t = build_tables(db, "T", BOQ, 3, AS_OF)
        row = t["C"][0]
        assert row["proposed"] is None and "2 nhóm" in row["basis"]
        assert sorted(b["median"] for b in t["B"]) == [90e6, 410e6]        # 210 triệu không vào phép tính
        st = {r["price_orig"]: r["status"] for r in t["prices"]}
        assert st == {90e6: "DUNG_DUOC", 410e6: "DUNG_DUOC", 210e6: "THAM_KHAO"}
        wb = openpyxl.load_workbook(export_b1(tmp_path, t, db, "T", "v", AS_OF))
        assert wb.sheetnames == ["Tom_tat", "Tung_muc_gia", "So_sanh_pham_vi", "Con_chua_ro", "Ty_gia"]
        text = " ".join(str(c.value) for r in wb["Con_chua_ro"].iter_rows() for c in r)
        assert "VAT" in text and "210" in text and "DUNG_DUOC" not in text


def test_usd_is_never_recorded_as_vnd():
    with Database(":memory:") as db:
        _add(db, 5000, currency="USD", vendor="A", vat_included=0, scope_level="cam_bien", includes=_inc())
        r = build_tables(db, "T", BOQ, 3, AS_OF)["prices"][0]
        assert r["price_vnd"] is None and r["status"] == "THAM_KHAO"        # chưa có tỷ giá
        fx.set_rate(db, "USD", 26000, "test")
        r = build_tables(db, "T", BOQ, 3, AS_OF)["prices"][0]
        assert r["price_vnd"] == 130_000_000 and r["status"] == "DUNG_DUOC" and r["fx_rate"] == 26000


def test_llm_record_without_currency_or_contradicting_evidence():
    no_cur = records.from_llm({"item_name": "x", "price_vnd": 5000, "evidence": "5.000", "confidence": "Cao"})
    assert no_cur["currency"] is None and no_cur["price_orig"] == 5000
    bad = records.from_llm({"item_name": "x", "price": 5000, "currency": "VND", "evidence": "giá 5.000 USD",
                            "confidence": "Cao"})
    assert records.conflict_reason(bad)


def test_vcb_refresh_keeps_manual_rate(monkeypatch):
    monkeypatch.setattr(fx, "fetch_vcb", lambda day, client=None: {"USD": 26260.0, "EUR": 28731.87})
    with Database(":memory:") as db:
        fx.set_rate(db, "USD", 26000, "theo HSMT")
        assert fx.refresh(db, {"USD", "EUR"}, day=AS_OF) == []
        assert fx.rates(db)["USD"]["rate"] == 26000 and fx.rates(db)["EUR"]["rate"] == 28731.87
        fx.clear_manual(db, "USD")
        fx.refresh(db, {"USD"}, day=AS_OF)
        assert fx.rates(db)["USD"]["rate"] == 26260.0


def test_old_or_undated_unit_prices_stay_out():
    with Database(":memory:") as db:
        full = dict(vendor="A", vat_included=0, scope_level="cam_bien", includes=_inc())
        _add(db, 1e6, price_date="2019-01-01", **full)
        _add(db, 2e6, price_date=None, **full)
        t = build_tables(db, "T", BOQ, 3, AS_OF)
        assert t["B"] == [] and t["C"][0]["proposed"] is None and len(t["outside"]) == 2


def test_vat_converted_only_when_rate_stated():
    with Database(":memory:") as db:
        base = dict(vendor="A", scope_level="cam_bien", includes=_inc())
        _add(db, 110e6, vat_included=1, vat_rate=0.1, **base)
        _add(db, 100e6, vat_included=0, model="Y", price_date="2026-04-01", **base)
        _add(db, 108e6, vat_included=1, **base)
        meds = sorted((b["vat"], b["median"], b["n"]) for b in build_tables(db, "T", BOQ, 3, AS_OF)["B"])
        assert meds == [("chưa VAT", 100e6, 2), ("đã gồm VAT", 108e6, 1)]


def test_reextract_fills_old_rows_and_reports_lost_originals(tmp_path):
    from kaiwos.llm import FakeClient
    from kaiwos.pricing.reextract import reextract

    raw = tmp_path / "hd.txt"
    raw.write_text("Thiết bị đo gió hãng A đơn giá 5.000 USD chưa VAT", encoding="utf-8")
    reply = json.dumps({"unit_prices": [{"category": "cảm biến gió", "item_name": "Thiết bị đo gió", "unit": "bộ",
                                         "price": 5000, "currency": "USD", "vendor": "A", "vat_included": False,
                                         "evidence": "đơn giá 5.000 USD chưa VAT", "confidence": "Cao"}]})
    with Database(":memory:") as db:
        s1 = db.add_source(file_path=str(raw), raw_path=str(raw), kind="manual")
        s2 = db.add_source(file_path="mat.txt", raw_path=str(tmp_path / "mat.txt"), kind="manual")
        for s in (s1, s2):
            db.add_unit_price("T", s, category="cảm biến gió", item_name="Thiết bị đo gió", unit="bộ",
                              price_vnd=5000, evidence="e", confidence="Cao")
            db.conn.execute("UPDATE unit_prices SET extract_version=0, currency=NULL, price_vnd=NULL")
        rep = reextract(db, FakeClient([reply]), "T")
        rows = {r["source_id"]: dict(r) for r in db.conn.execute("SELECT * FROM unit_prices")}
    assert rows[s1]["currency"] == "USD" and rows[s1]["price_orig"] == 5000 and rows[s1]["price_vnd"] is None
    assert rows[s2]["currency"] is None and rep.done == 1 and "mat.txt" in rep.lost[0]


def test_web_search_fills_only_blanks_from_same_price_and_never_sends_price(tmp_path):
    import httpx

    from kaiwos.llm import FakeClient
    from kaiwos.pricing.reextract import research

    class Web(FakeClient):
        def research(self, prompt, system=""):
            self.calls.append(prompt)
            return json.dumps({"urls": ["https://example.gov.vn/goc"]})

    page = "Thiết bị đo gió hãng A đơn giá 123.456.000 đồng chưa VAT. " * 10
    found = json.dumps({"unit_prices": [{"item_name": "Thiết bị đo gió", "unit": "bộ", "price": 123456000,
                                         "currency": "VND", "vendor": "A", "vat_included": False,
                                         "evidence": "đơn giá 123.456.000 đồng chưa VAT", "confidence": "Cao"}]})
    client = httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(404) if req.url.path == "/robots.txt" else httpx.Response(200, html=f"<p>{page}</p>")))
    llm = Web([found])
    with Database(":memory:") as db:
        s = db.add_source(url="https://bao.example/tin")
        db.add_price("Du an bi mat", s, item_name="Thiết bị đo gió", unit="bộ", price_orig=123456000.0,
                     currency="VND", evidence="e", confidence="Trung bình")
        rep = research(db, llm, "Du an bi mat", tmp_path, rounds=1, client=client, delay=0)
        r = db.unit_prices("Du an bi mat")[0]
        assert rep.filled >= 2 and r["vendor"] == "A" and r["vat_included"] == 0
        assert "123456000" not in llm.calls[0] and "123.456" not in llm.calls[0] and "bi mat" not in llm.calls[0]
        assert db.conn.execute("SELECT COUNT(*) FROM price_search").fetchone()[0] == 1
