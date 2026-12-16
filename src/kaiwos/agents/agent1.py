"""Agent 1 – Giá hợp đồng: nạp dữ liệu, chuẩn hoá, dựng Bảng A/B/C, xuất A1."""
from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path

from kaiwos.agents.base import AgentResult, load_prompt
from kaiwos.agents.extract import CATEGORIES
from kaiwos.collectors.discover import discover
from kaiwos.collectors.manual import ingest_manual
from kaiwos.collectors.web import collect_urls
from kaiwos.config import sources_config
from kaiwos.db import Database
from kaiwos.llm import LLMClient, LLMError
from kaiwos.pricing import describe, fx, iqr_outliers, records, report
from kaiwos.pricing.equipment import equipment_key, has_child_of_same_kind, is_group_header
from kaiwos.readers import read_any
from kaiwos.readers.project import _canon, _find_cols, _ROMAN
from kaiwos.writers import Col, Meta, SheetSpec, write_docx, write_xlsx


MATCH_THRESHOLD = 0.75   # đủ cao để "thiết bị đo X" không bị gán giá của "thiết bị đo Y"


# ---------- đọc bảng kê (Bảng C) ----------
def read_boq_rows(boq_path: str | Path) -> list[dict]:
    """Bảng kê khối lượng -> các dòng {airport, stt, item, unit, qty, group}; giữ nguyên cấu trúc từng sân bay."""
    doc = read_any(boq_path)
    rows = []
    for t in doc.tables:
        if t.header_row is None:
            continue
        cols = _find_cols(t.rows[t.header_row])
        if not {"item", "qty"} <= cols.keys():
            continue
        group = ""
        for r in t.rows[t.header_row + 1:]:
            g = lambda k: r[cols[k]].strip() if k in cols and cols[k] < len(r) else ""
            stt, item, qty, unit = g("stt"), g("item"), g("qty"), g("unit")
            if not item:
                continue
            if stt and _ROMAN.match(stt) and not (qty and unit):
                group = item
            try:
                q = float(qty.replace(",", ".")) if qty else None
            except ValueError:
                q = None
            rows.append({"airport": t.sheet, "stt": stt, "item": item, "unit": unit, "qty": q, "group": group})
    return rows


def match_reference(item: str, prices: list[dict], threshold: float = MATCH_THRESHOLD):
    """Tìm đơn giá tham chiếu theo độ giống tên; không đạt ngưỡng -> None (cần báo giá hãng)."""
    ci, best, score = _canon(item), None, 0.0
    for p in prices:
        r = SequenceMatcher(None, ci, _canon(p["item_name"])).ratio()
        if r > score:
            best, score = p, r
    return (best, score) if best and score >= threshold else (None, score)


# ---------- dựng bảng ----------
def _window_start(as_of: date, years: int) -> str:
    try:
        return as_of.replace(year=as_of.year - years).isoformat()
    except ValueError:   # 29/02
        return as_of.replace(year=as_of.year - years, day=28).isoformat()


def in_window(p: dict, years: int, as_of: date) -> bool:
    """Đơn giá dùng cùng cửa sổ N năm như Bảng A; không rõ thời điểm thì không tính."""
    start = _window_start(as_of, years)
    if p.get("price_date"):
        return start <= p["price_date"] <= as_of.isoformat()
    return bool(p.get("year")) and int(start[:4]) < p["year"] <= as_of.year


def _brands(group: list[dict]) -> str:
    return "; ".join(sorted({" ".join(filter(None, (p.get("vendor"), p.get("model")))) for p in group}))


def _groups(prices: list[dict]) -> dict[tuple, list[dict]]:
    out = defaultdict(list)
    for p in prices:
        out[records.group_key(p)].append(p)
    return out


def _matches(item: str, prices: list[dict]) -> tuple[list[dict], bool]:
    """Bản ghi cùng đối tượng với dòng bảng kê: theo loại thiết bị, không nhận diện được thì theo độ giống tên."""
    key = equipment_key(item)
    if key:
        same = [p for p in prices if equipment_key(p["item_name"]) == key]
        if same:
            return same, True
    ref, _ = match_reference(item, prices)
    if not ref:
        return [], False
    return [p for p in prices if records.object_key(p["item_name"]) == records.object_key(ref["item_name"])], False


def build_tables(db: Database, project: str, boq_rows: list[dict] | None, years: int, as_of: date) -> dict:
    tenders = db.tenders(project, years=years, as_of=as_of)
    rates = fx.rates(db)
    prices = records.evaluate(db.unit_prices(project), rates)
    current = [p for p in prices if in_window(p, years, as_of)]
    outside = [p for p in prices if not in_window(p, years, as_of)]
    usable = [p for p in current if p["status"] == "DUNG_DUOC"]

    bang_a = []
    for i, t in enumerate(tenders, 1):
        src = db.conn.execute("SELECT * FROM sources WHERE id=?", (t["source_id"],)).fetchone()
        note = t.get("notes") or ""
        if t["conflict"]:
            note = ("LỆCH SỐ LIỆU giữa các nguồn (cùng số TBMT). " + note).strip()
        if not t["comparable"]:
            note = (note + " Không so sánh trực tiếp.").strip()
        cur = fx.currency_code(t.get("currency")) or "VND"
        rate = 1.0 if cur == "VND" else (rates.get(cur) or {}).get("rate")
        conv = lambda v: v * rate if v is not None and rate else None
        orig = ""
        if cur != "VND":
            parts = [f"{n} {t[k]:,.0f} {cur}" for n, k in (("gói", "package_price"), ("trúng", "award_price")) if t[k]]
            orig = "; ".join(parts) + (f"; tỷ giá {rate:,.2f}" if rate else "; chưa có tỷ giá")
        bang_a.append({**t, "package_price": conv(t["package_price"]), "award_price": conv(t["award_price"]),
                       "original": orig, "stt": i, "source": src["url"] or src["file_path"],
                       "accessed": src["accessed_at"][:10], "note": note})

    bang_b = []
    order = {c: i for i, c in enumerate(CATEGORIES)}
    for key, group in sorted(_groups(usable).items(), key=lambda kv: order.get(kv[1][0]["category"], 99)):
        v = records.samples(group)
        out = iqr_outliers(v)
        first = group[0]
        bang_b.append({"category": first["category"], **describe(v), "item": first["item_name"],
                       "scope": records.scope_text(first), "unit": first["unit"], "vat": first["vat_basis"],
                       "brands": _brands(group), "sources": "; ".join(sorted({str(p["source_id"]) for p in group})),
                       "note": f"{len(out)} giá trị ngoại lai (IQR)" if out else ""})

    bang_c = []
    rows = boq_rows or []
    for i, r in enumerate(rows):
        priced_row = r["qty"] is not None and r["unit"] and not is_group_header(r["item"]) \
            and not has_child_of_same_kind(rows, i)
        same, by_kind = _matches(r["item"], usable) if priced_row else ([], False)
        groups = _groups(same)
        v, basis = [], ""
        if len(groups) == 1:
            group = next(iter(groups.values()))
            v = records.samples(group)
            first = group[0]
            basis = (f"Trung vị {len(v)} mẫu, hạng mục '{first['item_name']}' ({_brands(group)}; nguồn #"
                     f"{first['source_id']}); {records.scope_text(first)}; {first['vat_basis']}")
            if by_kind:
                basis = "Ghép theo loại thiết bị – cần xác nhận tương đương cấu hình. " + basis
        elif groups:
            parts = [f"{records.scope_text(g[0])}, {g[0]['vat_basis']}: {statistics.median(records.samples(g)):,.0f} ₫"
                     for g in groups.values()]
            basis = (f"Có {len(groups)} nhóm giá khác phạm vi nên không gộp, người lập giá chọn: "
                     + " | ".join(parts))
        elif priced_row:
            held = _matches(r["item"], current)[0]
            basis = f"{len(held)} mức giá chưa đủ thông tin, xem Chi_tiet_gia.xlsx" if held else "Cần báo giá hãng"
        elif r["qty"] is not None and r["unit"]:
            basis = "Dòng tiêu đề nhóm – tính giá ở dòng con"
        bang_c.append({**r,
                       "ref_price": statistics.median(v) if v else None,
                       "ref_min": min(v) if v else None, "ref_max": max(v) if v else None,
                       "ref_n": len(v),
                       "range": f"{min(v):,.0f} – {max(v):,.0f}" if v else "",
                       "proposed": statistics.median(v) if v else None,
                       "basis": basis})
    return {"tenders": tenders, "A": bang_a, "B": bang_b, "C": bang_c, "prices": prices, "current": current,
            "outside": outside, "rates": rates}


# ---------- xuất file ----------
def export_a1(out_dir: Path, tables: dict, db: Database, project: str, prompt_version: str,
              session: dict, as_of: date) -> list[Path]:
    meta = Meta(project=project, prompt_version=prompt_version)
    pkg, awd = "{package_price}", "{award_price}"
    a_cols = [
        Col("STT", "stt", "int", 6), Col("Tên gói thầu", "package_name", width=40),
        Col("Dự án", "tender_project", width=22), Col("Chủ đầu tư / Bên mời thầu", "owner", width=26),
        Col("Sân bay", "airport", width=16), Col("Số TBMT / KHLCNT", "notice_no", width=18),
        Col("Hình thức LCNT", "procurement_form", width=16), Col("Phương thức", "method", width=16),
        Col("Giá gói thầu", "package_price", "vnd", 18), Col("Giá trúng thầu", "award_price", "vnd", 18),
        Col("Tỷ lệ giảm giá (%)", "discount", "pct", 12,
            formula=f'=IF(AND(ISNUMBER({pkg}),{pkg}>0,ISNUMBER({awd})),({pkg}-{awd})/{pkg},"")'),
        Col("Nhà thầu trúng", "winner", width=26), Col("Liên danh", "joint_venture", width=22),
        Col("Hãng/xuất xứ thiết bị chính", "equipment_brand", width=20), Col("Số trạm / phạm vi", "scope", width=24),
        Col("Ngày phê duyệt KQLCNT", "approval_date", width=14), Col("Nguồn (URL/file)", "source", width=34),
        Col("Ngày truy cập", "accessed", width=12), Col("Trích dẫn bằng chứng", "evidence", width=50),
        Col("Mức tin cậy", "confidence", width=12), Col("Ghi chú", "note", width=40),
        Col("Giá gốc ngoại tệ và tỷ giá", "original", width=34)]
    b_cols = [Col("Hạng mục", "category", width=28), Col("Min", "min", "vnd", 18), Col("Trung vị", "median", "vnd", 18),
              Col("Max", "max", "vnd", 18), Col("Số mẫu", "n", "int", 10), Col("Nguồn (id)", "sources", width=20),
              Col("Ghi chú", "note", width=30), Col("Hạng mục theo nguồn", "item", width=40),
              Col("Phạm vi cung cấp", "scope", width=60), Col("ĐVT", "unit", width=9), Col("Cơ sở VAT", "vat", width=14),
              Col("Hãng / model", "brands", width=30)]
    c_cols = [Col("Sân bay", "airport", width=14), Col("STT", "stt", width=7), Col("Hạng mục", "item", width=60),
              Col("ĐVT", "unit", width=9), Col("Khối lượng", "qty", "num", 11),
              Col("Đơn giá tham chiếu", "ref_price", "vnd", 18), Col("Khoảng giá hợp lý", "range", width=26),
              Col("Đơn giá đề xuất", "proposed", "vnd", 18),
              Col("Thành tiền", "amount", "vnd", 20, total=True,
                  formula='=IF(AND(ISNUMBER({qty}),ISNUMBER({proposed})),{qty}*{proposed},"")'),
              Col("Căn cứ", "basis", width=50)]
    inacc = [{"url": r["url"], "reason": r["reason"], "logged": r["logged_at"]} for r in db.list_inaccessible(project)]
    sess = [{"k": k, "v": str(v or "")} for k, v in session.items()]
    sheets = [
        SheetSpec("Bang_A_Ket_qua_LCNT", a_cols, tables["A"], title="Bảng A – Kết quả lựa chọn nhà thầu (3 năm gần nhất)",
                  note=f"Cửa sổ thời gian tính ngược 3 năm từ {as_of:%d/%m/%Y}. Dữ liệu chưa có nguồn không được đưa vào bảng."),
        SheetSpec("Bang_B_Don_gia_hang_muc", b_cols, tables["B"], title="Bảng B – Đơn giá theo hạng mục"),
        SheetSpec("Bang_C_Cau_truc_gia_de_xuat", c_cols, tables["C"],
                  title="Bảng C – Cấu trúc giá dự thầu bám bảng kê khối lượng (đơn giá đề xuất sửa tay được)",
                  note="Hạng mục chưa có tham chiếu để trống đơn giá và ghi 'Cần báo giá hãng'."),
        SheetSpec("Nguon_khong_truy_cap", [Col("Nguồn", "url", width=60), Col("Lý do", "reason", width=60),
                                           Col("Thời điểm", "logged", width=20)], inacc),
        SheetSpec("Nhat_ky_phien", [Col("Mục", "k", width=20), Col("Nội dung", "v", width=100)], sess),
        SheetSpec("Don_gia_ngoai_cua_so", report.price_cols(), report.price_rows(tables["outside"]),
                  title="Đơn giá cũ hơn cửa sổ thời gian hoặc không rõ thời điểm (không đưa vào thống kê)"),
    ]
    xlsx = write_xlsx(out_dir / "A1_Bang_gia_tham_chieu_AWOS.xlsx", sheets, meta)

    tn = tables["tenders"]
    disc = [t["discount_pct"] for t in tn if t["discount_pct"] is not None and t["comparable"]]
    byyear = defaultdict(list)
    for t in tn:
        if t["discount_pct"] is not None and t["approval_date"]:
            byyear[t["approval_date"][:4]].append(t["discount_pct"])
    winners = Counter(t["winner"] for t in tn if t["winner"]).most_common(5)
    brands = Counter(t["equipment_brand"] for t in tn if t["equipment_brand"]).most_common(5)
    low = [t for t in tn if t["confidence"] == "Thấp"]
    blocks = [
        ("h", 1, "1. Phạm vi tìm kiếm"),
        ("p", f"Cửa sổ 3 năm tính ngược từ {as_of:%d/%m/%Y}. Nguồn: file nạp thủ công trong input/manual và "
              f"các nguồn công khai truy cập được. Dự án phân tích: {project}."),
        ("h", 1, "2. Số gói thầu tìm được"),
        ("p", f"Tổng {len(tn)} gói trong cửa sổ; {sum(1 for t in tn if t['comparable'])} gói so sánh trực tiếp được; "
              f"{sum(1 for t in tn if t['conflict'])} gói có số liệu lệch giữa các nguồn; {len(low)} gói mức tin cậy Thấp."),
        ("h", 1, "3. Mặt bằng giá và tỷ lệ giảm giá"),
    ]
    if disc:
        d = describe(disc)
        blocks.append(("p", f"Tỷ lệ giảm giá trúng thầu so với giá gói: min {d['min']:.2f}%, trung vị {d['median']:.2f}%, "
                            f"max {d['max']:.2f}% (n = {d['n']})."))
        blocks.append(("table", ["Năm", "Số gói", "Giảm giá trung bình (%)"],
                       [[y, len(v), f"{statistics.mean(v):.2f}"] for y, v in sorted(byyear.items())]))
    else:
        blocks.append(("p", "Chưa đủ dữ liệu có cả giá gói thầu và giá trúng thầu để tính tỷ lệ giảm giá."))
    blocks += [
        ("h", 1, "4. Nhà thầu và hãng thiết bị chiếm ưu thế"),
        ("table", ["Nhà thầu", "Số gói"], [[w, n] for w, n in winners] or [["(chưa có dữ liệu)", ""]]),
        ("table", ["Hãng/xuất xứ", "Số gói"], [[b, n] for b, n in brands] or [["(chưa có dữ liệu)", ""]]),
        ("h", 1, "5. Hạn chế dữ liệu"),
        ("ul", [f"{len(inacc)} nguồn không truy cập được hoặc không xử lý được (xem sheet Nguon_khong_truy_cap).",
                f"{len(low)} gói mức tin cậy Thấp, cần kiểm tra tay trước khi dùng.",
                f"{sum(1 for r in tables['C'] if r['qty'] is not None and r['unit'] and not r['ref_price'])} hạng mục "
                "trong bảng kê chưa có đơn giá tham chiếu (cần báo giá hãng).",
                "Số liệu chỉ phản ánh các nguồn đã nạp; không đại diện cho toàn thị trường."]),
    ]
    docx_p = write_docx(out_dir / "A1_Bao_cao_tom_tat.docx", "Báo cáo tóm tắt giá hợp đồng AWOS", meta, blocks)
    return [xlsx, docx_p]


def export_b1(out_dir: Path, tables: dict, db: Database, project: str, prompt_version: str, as_of: date) -> Path:
    searched = {r["source_id"]: r["n"] for r in db.conn.execute(
        "SELECT source_id, MAX(round) AS n FROM price_search GROUP BY source_id")}
    return report.write_price_detail(out_dir, tables, project, prompt_version, searched)


class Agent1:
    name = "agent1"

    def __init__(self, db: Database, llm: LLMClient | None, settings: dict):
        self.db, self.llm, self.settings = db, llm, settings
        self.system_prompt, self.prompt_version = load_prompt("agent1_gia_hop_dong")

    def _collect_web(self, project, urls, search, years, as_of, raw_dir, sid, res, done, errors) -> None:
        if search:
            try:
                cfg = sources_config()
                found = discover(self.llm, years=years, as_of=as_of, keywords=cfg.get("keywords"),
                                 vendors=cfg.get("vendors"))
                done.append(f"Tự tìm web: {len(found)} đường dẫn")
                urls += [c["url"] for c in found if c["url"] not in urls]
            except LLMError as e:
                errors.append(f"Tự tìm web: {e}")
                res.warnings.append(f"Không tự tìm web được: {e}")
        if not urls:
            return
        rep = collect_urls(self.db, self.llm, project, urls, raw_dir,
                           self.settings.get("search", {}).get("request_delay_seconds", 3), self.system_prompt, sid)
        done.append(f"Web: {rep.fetched} trang đọc được, {rep.tenders} gói, {rep.unit_prices} đơn giá, "
                    f"{len(rep.skipped)} đã có từ trước")
        errors += rep.errors
        if rep.blocked:
            res.warnings.append(f"{len(rep.blocked)} trang không đọc được – mở bằng trình duyệt, lưu vào input/manual/: "
                                + " | ".join(rep.blocked))

    def run(self, project: str, *, boq_path: str | Path | None = None, manual_dir: str | Path = "input/manual",
            output_root: str | Path = "output", as_of: date | None = None, ingest: bool = True,
            search: bool = False, urls: list[str] | None = None,
            raw_dir: str | Path = "data/raw") -> AgentResult:
        as_of = as_of or date.today()
        years = self.settings.get("search", {}).get("lookback_years", 3)
        sid = self.db.start_session(project, self.name, self.prompt_version)
        res = AgentResult(agent=self.name, session_id=sid)
        done, errors = [], []
        if ingest and self.llm and Path(manual_dir).exists():
            rep = ingest_manual(self.db, self.llm, project, manual_dir, self.system_prompt, sid)
            done.append(f"Nạp thủ công: {rep.files} file ({len(rep.skipped)} đã nạp trước), {rep.tenders} gói, "
                        f"{rep.unit_prices} đơn giá, {rep.unverified} bản ghi bằng chứng chưa khớp nguyên văn")
            errors += rep.errors
        if self.llm and (search or urls):
            self._collect_web(project, list(urls or []), search, years, as_of, raw_dir, sid, res, done, errors)
        used = {p["currency"] for p in self.db.unit_prices(project)}
        used |= {fx.currency_code(t.get("currency")) for t in self.db.tenders(project)}
        res.warnings += fx.refresh(self.db, used, as_of)
        boq = read_boq_rows(boq_path) if boq_path else None
        if boq_path:
            done.append(f"Đọc bảng kê {Path(boq_path).name}: {len(boq)} dòng")
        tables = build_tables(self.db, project, boq, years, as_of)
        done.append(f"Bảng A {len(tables['A'])} gói, Bảng B {len(tables['B'])} hạng mục, Bảng C {len(tables['C'])} dòng")
        undated = [t for t in self.db.tenders(project) if not t["approval_date"]]
        if undated:
            res.warnings.append(f"{len(undated)} gói chưa có ngày phê duyệt nên không vào Bảng A: "
                                + "; ".join(t["package_name"][:80] for t in undated[:5]))
        if not tables["A"]:
            res.warnings.append("Chưa có dữ liệu gói thầu: hãy bỏ file KQLCNT/TBMT vào input/manual/ rồi chạy lại.")
        out = Path(output_root) / f"{datetime.now():%Y-%m-%d_%H%M}_{self.name}"
        session = {"Dự án": project, "Agent": self.name, "Phiên bản prompt": self.prompt_version,
                   "Đã làm": "; ".join(done), "Lỗi": "; ".join(errors) or "không",
                   "Việc còn mở": "; ".join(res.warnings) or "Rà soát tay các dòng mức tin cậy Thấp"}
        res.files = export_a1(out, tables, self.db, project, self.prompt_version, session, as_of)
        res.files.append(export_b1(Path(output_root) / "B1_du_lieu", tables, self.db, project, self.prompt_version,
                                   as_of))
        self.db.end_session(sid, done="; ".join(done), errors="; ".join(errors),
                            open_items=session["Việc còn mở"])
        old = sum(1 for p in tables["prices"] if p["extract_version"] < records.EXTRACT_VERSION)
        if old:
            res.warnings.append(f"{old} đơn giá thu thập trước đây thiếu thông tin nên chưa được tính: chạy "
                                "'kaiwos price reextract' để bóc lại từ bản gốc.")
        res.output_dir, res.summary = out, "; ".join(done)
        res.data = {"tables": tables}
        return res
