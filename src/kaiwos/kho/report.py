"""B1_du_lieu/Kho_thiet_bi.xlsx và Kho_tieu_chuan.xlsx."""
from __future__ import annotations

from pathlib import Path

from kaiwos.db import Database
from kaiwos.kho import documents as docs
from kaiwos.kho import equipment, standards
from kaiwos.legal import Registry
from kaiwos.pricing.records import STATUS_VI
from kaiwos.writers import Col, Meta, SheetSpec, write_xlsx

_VERSION = "kho v1"


def _link(row: dict) -> str:
    if row.get("url"):
        return row["url"]
    path = Path(row["file_path"])
    return path.resolve().as_uri() if path.exists() else str(path)


def _doc_sheet(rows: list[dict]) -> SheetSpec:
    return SheetSpec("Tai_lieu", [
        Col("Tài liệu", "title", width=48), Col("Số trang", "pages", "int", 9), Col("Đã đọc", "read", width=18),
        Col("Cảnh báo khi đọc", "warnings", width=50), Col("Nguồn", "link", "link", 60)],
        [{**d, "read": "Đọc hết" if d["done"] else f"Mới tới trang {d['next_page'] - 1}", "link": _link(d)}
         for d in rows], title="Tài liệu trong kho")


def _summary(rows: list[tuple[str, object]], title: str) -> SheetSpec:
    return SheetSpec("Tom_tat", [Col("Mục", "k", width=52), Col("Kết quả", "v", width=70)],
                     [{"k": k, "v": v} for k, v in rows], title=title)


def _unclear(rows: list[dict]) -> SheetSpec:
    return SheetSpec("Con_chua_ro", [
        Col("Đối tượng", "what", width=44), Col("Thiếu gì / câu hỏi", "gap", width=70),
        Col("Đã tìm ở đâu", "where", width=44), Col("Ảnh hưởng", "impact", width=40), Col("Cần hỏi ai", "who", width=30)],
        rows, title="Còn chưa rõ")


def equipment_book(out_dir: Path, db: Database, project: str) -> Path:
    rows = equipment.find(db)
    files = docs.documents(db, "thiet_bi")

    def count(status: str) -> int:
        return sum(r["status"] == status for r in rows)

    models = {(r["vendor"], r["model"], r["version"]) for r in rows if r["vendor"] and r["model"]}
    unclear = []
    for r in rows:
        what = " ".join(filter(None, (*equipment.shown(r).values(), r["version"], r["name"])))
        gaps = list(r["missing"])
        if r["status"] == "MAU_THUAN":
            gaps.append(f"Các tài liệu nêu khác nhau (ở đây: {r['value']} {r['unit'] or ''}): giá trị nào đúng?")
        if gaps:
            unclear.append({"what": what, "gap": " ".join(gaps), "where": f"{r['document']}, trang {r['page'] or '?'}",
                            "impact": "Chưa dùng được để kết luận đáp ứng kỹ thuật", "who": "Hãng sản xuất hoặc đại lý"})
    unclear += [{"what": d["title"], "gap": "Chưa đọc hết tài liệu", "where": f"tới trang {d['next_page'] - 1}/{d['pages']}",
                 "impact": "Có thể thiếu thông số", "who": "Bấm “Đọc file mới vào kho thiết bị” lần nữa"}
                for d in files if not d["done"]]
    params = SheetSpec("Thong_so", [
        Col("#", "id", "int", 6), Col("Trạng thái", "status_vi", width=13), Col("Hãng", "vendor", width=18),
        Col("Model", "model", width=18), Col("Phiên bản", "version", width=11), Col("Part number", "part_number", width=14),
        Col("Loại thiết bị", "device_type", width=18), Col("Thông số", "name", width=24), Col("Giá trị", "value", width=20),
        Col("Đơn vị", "unit", width=9), Col("Điều kiện đo", "condition", width=28), Col("Trang", "page", "int", 7),
        Col("Trích nguyên văn", "quote", width=55), Col("Tài liệu", "document", width=34), Col("Nguồn", "link", "link", 50)],
        [{**r, **equipment.shown(r), "status_vi": STATUS_VI[r["status"]], "link": _link(r)} for r in rows], title="Thông số thiết bị")
    if unclear:
        todo = f"Xem {len(unclear)} dòng ở sheet Con_chua_ro"
    else:
        todo = "Không còn câu hỏi mở" if files else "Nạp datasheet/manual vào input/equipment/"
    summary = _summary([
        ("Số tài liệu trong kho", len(files)), ("Số model", len(models)), ("Số thông số", len(rows)),
        ("Dùng được", count("DUNG_DUOC")), ("Tham khảo (thiếu thông tin)", count("THAM_KHAO")),
        ("Mâu thuẫn giữa các tài liệu", count("MAU_THUAN")), ("Việc cần làm tiếp", todo)], "Tóm tắt kho thiết bị")
    return write_xlsx(Path(out_dir) / "Kho_thiet_bi.xlsx", [summary, params, _doc_sheet(files), _unclear(unclear)],
                      Meta(project=project, prompt_version=_VERSION))


def standard_book(out_dir: Path, db: Database, project: str, registry: Registry | None = None) -> Path:
    registry = registry or Registry(standards.REGISTRY_PATH)
    files = docs.documents(db, "tieu_chuan")
    rows = standards.clauses(db)
    books, have, unclear = [], set(), []
    for d in files:
        m = d["meta"]
        number = m.get("number") or d["title"]
        entry = standards.registry_entry(registry, number)
        if entry:
            have.add(entry["doc_no"])
        ok, status = standards.status_text(registry, number)
        books.append({"number": number, "title": m.get("title"), "edition": m.get("edition"),
                      "effective": m.get("effective_date"), "status": status, "file": d["title"], "link": _link(d)})
        if not ok:
            unclear.append({"what": number, "gap": "Phiên bản và hiệu lực chưa được người có thẩm quyền xác nhận",
                            "where": d["title"], "impact": "Chỉ tham khảo, chưa dùng làm căn cứ",
                            "who": "Pháp chế / kỹ thuật"})
    for entry in registry.docs.values():
        if entry["doc_no"] not in have:
            books.append({"number": entry["doc_no"], "title": entry.get("title"), "edition": entry.get("edition"),
                          "effective": entry.get("effective_date"), "status": registry.check(entry["doc_no"]).message,
                          "file": "Chưa có văn bản", "link": entry.get("source_url")})
            unclear.append({"what": entry["doc_no"], "gap": "Chưa có văn bản trong kho. " + (entry.get("note") or ""),
                            "where": entry.get("source_url") or "chưa tìm", "impact": "Chưa đối chiếu được điều khoản",
                            "who": "Người dùng nạp bản có quyền sử dụng vào input/standards/"})
    unclear += [{"what": f"{r['number']} {r['clause'] or ''}", "gap": "Trích dẫn không tìm thấy trong tài liệu",
                 "where": r["document"], "impact": "Không dẫn điều khoản này", "who": "Kỹ thuật kiểm tra tay"}
                for r in rows if not r["page"]]
    summary = _summary([
        ("Số văn bản đã nạp", len(files)), ("Số điều khoản đã trích", len(rows)),
        ("Văn bản trong danh mục chưa có file", sum(b["file"] == "Chưa có văn bản" for b in books)),
        ("Độ tin cậy", "Chỉ tham khảo tới khi phiên bản được xác nhận" if unclear else "Đã xác nhận"),
        ("Việc cần làm tiếp", f"Xem {len(unclear)} dòng ở sheet Con_chua_ro" if unclear else "Không còn câu hỏi mở")],
        "Tóm tắt kho tiêu chuẩn")
    sheets = [summary,
              SheetSpec("Van_ban", [Col("Số hiệu", "number", width=22), Col("Tên", "title", width=52),
                                    Col("Phiên bản", "edition", width=20), Col("Ngày áp dụng", "effective", width=13),
                                    Col("Tình trạng", "status", width=50), Col("File trong kho", "file", width=34),
                                    Col("Nguồn", "link", "link", 50)], books, title="Văn bản"),
              SheetSpec("Dieu_khoan", [Col("Số hiệu", "number", width=20), Col("Điều khoản", "clause", width=12),
                                       Col("Loại thiết bị", "device_type", width=20), Col("Yêu cầu", "requirement", width=55),
                                       Col("Giá trị", "value", width=16), Col("Đơn vị", "unit", width=9),
                                       Col("Điều kiện", "condition", width=26), Col("Trang", "page", "int", 7),
                                       Col("Trích nguyên văn", "quote", width=55), Col("Nguồn", "link", "link", 45)],
                        [{**r, "link": _link(r)} for r in rows], title="Điều khoản theo loại thiết bị"),
              _unclear(unclear)]
    return write_xlsx(Path(out_dir) / "Kho_tieu_chuan.xlsx", sheets, Meta(project=project, prompt_version=_VERSION))
