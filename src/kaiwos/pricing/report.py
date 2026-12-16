"""B1_du_lieu/Chi_tiet_gia.xlsx: từng mức giá, so sánh phạm vi, còn chưa rõ. Mã trạng thái không hiện trong file."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from kaiwos.pricing import records
from kaiwos.writers import Col, Meta, SheetSpec, write_xlsx

_YES = {True: "Có", False: "Không", None: "Chưa rõ"}
_IMPACT = "Không được đưa vào min/trung vị/max và đơn giá đề xuất"
# Quy đổi bằng công thức: sửa tỷ giá ở sheet Ty_gia thì cột này đổi theo (min/trung vị cần chạy lại).
_CONVERT = ('=IF({currency}="VND",{price_orig},IFERROR({price_orig}*VLOOKUP({currency},Ty_gia!$A:$B,2,FALSE),""))')


def _source(p: dict) -> str:
    return p.get("source_url") or p.get("source_file") or f"nguồn #{p['source_id']}"


def price_cols(formula: bool = False) -> list[Col]:
    return [Col("#", "id", "int", 6), Col("Trạng thái", "status_vi", width=13), Col("Loại thiết bị", "category", width=20),
            Col("Tên theo nguồn", "item_name", width=40), Col("Hãng", "vendor", width=16), Col("Model", "model", width=16),
            Col("Part number", "part_number", width=14), Col("Phiên bản", "version", width=10),
            Col("Phạm vi", "scope_vi", width=18), *[Col(label.capitalize(), k, width=11)
                                                   for k, label in records.INCLUDE_KEYS.items()],
            Col("ĐVT", "unit", width=8), Col("Số lượng", "quantity", "num", 10), Col("Giá gốc", "price_orig", "num", 18),
            Col("Tiền tệ", "currency", width=8), Col("Giá quy đổi (VNĐ)", "price_vnd", "vnd", 18,
                                                     formula=_CONVERT if formula else None),
            Col("Tỷ giá đã dùng", "fx_rate", "num", 12), Col("VAT", "vat_vi", width=12),
            Col("Thuế suất VAT", "vat_rate", "pct", 9), Col("Loại giá", "kind_vi", width=16),
            Col("Thời điểm", "when", width=12), Col("Giao hàng", "delivery_terms", width=16),
            Col("Vị trí trong tài liệu", "location", width=18), Col("Trích nguyên văn", "evidence", width=55),
            Col("Nguồn", "source", "link", 40), Col("Mức tin cậy", "confidence", width=11),
            Col("Ghi chú", "note", width=36)]


def price_rows(prices: list[dict]) -> list[dict]:
    out = []
    for p in prices:
        inc = records.includes_of(p)
        vat = {1: "Đã gồm", 0: "Chưa gồm", None: "Chưa rõ"}[p.get("vat_included")]
        out.append({**p, **{k: _YES[inc[k]] for k in records.INCLUDE_KEYS},
                    "status_vi": records.STATUS_VI[p["status"]],
                    "scope_vi": records.SCOPE_LEVELS.get(p.get("scope_level"), "Chưa rõ"),
                    "currency": p.get("currency") or "Chưa rõ", "vat_vi": vat,
                    "kind_vi": records.PRICE_KINDS.get(p.get("price_kind"), "Chưa rõ"),
                    "when": p.get("price_date") or p.get("year") or "Chưa rõ", "source": _source(p),
                    "note": "; ".join(filter(None, (p.get("conflict_note"), p.get("notes"))))})
    return out


def _differences(p: dict, base: dict) -> str:
    a, b = records.includes_of(p), records.includes_of(base)
    diff = []
    for label, x, y in (("phạm vi", records.SCOPE_LEVELS.get(p.get("scope_level")),
                         records.SCOPE_LEVELS.get(base.get("scope_level"))),
                        ("VAT", p["vat_basis"], base["vat_basis"]),
                        ("đơn vị", p.get("unit"), base.get("unit")),
                        ("hãng", p.get("vendor"), base.get("vendor")), ("model", p.get("model"), base.get("model")),
                        *[(records.INCLUDE_KEYS[k], _YES[a[k]].lower(), _YES[b[k]].lower())
                          for k in records.INCLUDE_KEYS]):
        if x != y:
            diff.append(f"{label}: {x or 'chưa rõ'} (mức thấp nhất: {y or 'chưa rõ'})")
    return "; ".join(diff)


def comparison_rows(prices: list[dict]) -> list[dict]:
    """Cùng một loại thiết bị có nhiều mức giá: chỉ ra khác nhau ở đâu và phần nào chưa giải thích được."""
    by_object = defaultdict(list)
    for p in prices:
        by_object[records.object_key(p["item_name"])].append(p)
    rows = []
    for group in by_object.values():
        if len(group) < 2:
            continue
        ordered = sorted(group, key=lambda p: (p["price_vnd"] is None, p["price_vnd"] or p["price_orig"] or 0))
        base = ordered[0]
        for p in ordered:
            diff = "" if p is base else _differences(p, base)
            unknown = [code for code, _ in p["missing"]]
            explain = []
            if p is not base and not diff and p["price_vnd"] != base["price_vnd"]:
                explain.append("Cùng phạm vi theo thông tin đã có nhưng giá khác: chưa giải thích được")
            if unknown:
                explain.append("Còn thiếu thông tin nên chưa giải thích được hết chênh lệch")
            ratio = p["price_vnd"] / base["price_vnd"] if p["price_vnd"] and base["price_vnd"] else None
            rows.append({"item": p["item_name"], "id": p["id"], "brand": " ".join(filter(None, (p.get("vendor"), p.get("model")))) or "Chưa rõ",
                         "scope": records.scope_text(p), "vat": p["vat_basis"], "price": p["price_vnd"], "ratio": ratio,
                         "diff": "Mức thấp nhất" if p is base else diff or "Không khác ở thông tin đã có",
                         "unexplained": "; ".join(explain)})
    return rows


def _who_to_ask(p: dict) -> str:
    return {"bao_gia": "Đơn vị đã chào giá / nhà sản xuất", "niem_yet": "Nhà sản xuất hoặc đại lý",
            "hop_dong": "Bộ phận lưu hợp đồng hoặc bên ký hợp đồng",
            "trung_thau": "Bên mời thầu (hồ sơ kết quả lựa chọn nhà thầu)",
            "goi_thau": "Bên mời thầu"}.get(p.get("price_kind"),
                                             "Bộ phận cung cấp tài liệu" if p.get("source_file") else "Đơn vị đăng tin / bên mời thầu")


def unclear_rows(prices: list[dict], searched: dict[int, int]) -> list[dict]:
    rows = []
    for p in prices:
        gaps = [q for _, q in p["missing"]]
        if p.get("confidence") == "Thấp":
            gaps.append("Trích dẫn chưa khớp tài liệu hoặc nguồn gián tiếp: đúng là giá này không?")
        if p["status"] == "MAU_THUAN":
            gaps.append(f"{p['conflict_note']}: dùng giá nào?")
        if not gaps:
            continue
        rounds = searched.get(p["source_id"], 0)
        where = f"Tài liệu: {_source(p)}" + (f"; đã tìm thêm {rounds} vòng trên web" if rounds else "; chưa tìm thêm trên web")
        rows.append({"id": p["id"], "item": p["item_name"], "price": p["price_orig"], "currency": p.get("currency") or "?",
                     "gap": " ".join(gaps), "where": where, "impact": _IMPACT, "who": _who_to_ask(p)})
    return rows


def write_price_detail(out_dir: Path, tables: dict, project: str, prompt_version: str,
                       searched: dict[int, int] | None = None) -> Path:
    prices, rates = tables["prices"], tables["rates"]
    n = lambda s: sum(p["status"] == s for p in prices)
    unclear = unclear_rows(prices, searched or {})
    summary = [
        ("Số mức giá đã thu thập", len(prices)),
        ("Dùng được cho thống kê và đề xuất", n("DUNG_DUOC")),
        ("Chỉ tham khảo (thiếu thông tin)", n("THAM_KHAO")),
        ("Mâu thuẫn, chờ quyết định", n("MAU_THUAN")),
        ("Cũ hơn cửa sổ thời gian hoặc không rõ thời điểm", len(tables["outside"])),
        ("Độ tin cậy của mặt bằng giá", "Thấp: quá ít mức giá dùng được" if n("DUNG_DUOC") < 10 else "Xem số mẫu từng nhóm ở file A1"),
        ("Việc cần làm tiếp", f"Trả lời {len(unclear)} dòng ở sheet Con_chua_ro" if unclear else "Không còn câu hỏi mở"),
    ]
    sheets = [
        SheetSpec("Tom_tat", [Col("Mục", "k", width=55), Col("Kết quả", "v", width=70)],
                  [{"k": k, "v": v} for k, v in summary], title="Tóm tắt dữ liệu giá"),
        SheetSpec("Tung_muc_gia", price_cols(formula=True), price_rows(prices), title="Từng mức giá"),
        SheetSpec("So_sanh_pham_vi", [
            Col("Hạng mục", "item", width=40), Col("#", "id", "int", 6), Col("Hãng / model", "brand", width=24),
            Col("Gồm những gì", "scope", width=62), Col("VAT", "vat", width=14), Col("Giá quy đổi (VNĐ)", "price", "vnd", 18),
            Col("Bằng mấy lần mức thấp nhất", "ratio", "num", 12), Col("Khác mức thấp nhất ở đâu", "diff", width=60),
            Col("Phần chưa giải thích được", "unexplained", width=45)], comparison_rows(prices),
            title="Vì sao các giá lệch nhau"),
        SheetSpec("Con_chua_ro", [
            Col("#", "id", "int", 6), Col("Hạng mục", "item", width=40), Col("Giá gốc", "price", "num", 18),
            Col("Tiền tệ", "currency", width=8), Col("Thiếu gì / câu hỏi", "gap", width=70),
            Col("Đã tìm ở đâu", "where", width=50), Col("Ảnh hưởng", "impact", width=35), Col("Cần hỏi ai", "who", width=32)],
            unclear, title="Còn chưa rõ"),
        SheetSpec("Ty_gia", [Col("Tiền tệ", "currency", width=10), Col("Tỷ giá (VNĐ)", "rate", "num", 16),
                             Col("Ngày", "rate_date", width=12), Col("Nguồn", "source", width=40)],
                  list(rates.values()),
                  note="Sửa tỷ giá ở đây để xem lại giá quy đổi; để lần chạy sau dùng theo, nhập bằng 'kaiwos price rate set'."),
    ]
    # công thức VLOOKUP tra theo cột A:B của sheet Ty_gia: không thêm tiêu đề để hai cột này luôn là mã và tỷ giá
    return write_xlsx(Path(out_dir) / "Chi_tiet_gia.xlsx", sheets, Meta(project=project, prompt_version=prompt_version))
