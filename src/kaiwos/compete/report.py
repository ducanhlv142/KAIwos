"""B2_chien_luoc/So_sanh_doi_thu.xlsx và Chien_luoc_canh_tranh.docx."""
from __future__ import annotations

from pathlib import Path

from kaiwos.agents.base import load_prompt
from kaiwos.compete import analysis, facts
from kaiwos.db import Database
from kaiwos.match import report as match_report
from kaiwos.writers import Col, Meta, SheetSpec, write_docx, write_xlsx


def _short(basis: list[str], known: dict) -> str:
    return "; ".join(f"{b}: {known[b].splitlines()[0][:110]}" if b in known else b for b in basis)


def write_all(out_dir: Path, db: Database, project: str) -> list[Path]:
    rows, note = analysis.tactics(db, project), analysis.notes(db, project)
    if not rows:
        raise ValueError(f"Dự án {project} chưa phân tích đối thủ (tab Thiết bị & tiêu chuẩn, mục Đối thủ, nút Phân tích đối thủ)")
    doc, _, _ = match_report.matrix(db, project)
    banner = match_report.banner(doc) if doc else "Chưa đọc BCNCKT/HSMT: phân tích chưa gắn với yêu cầu kỹ thuật"
    all_facts = facts.all_facts(db, project)
    known = note["facts"]
    names = sorted({f["competitor"] for f in all_facts})
    tactics = [r for r in rows if r["kind"] != "khong_dung"]
    usable = [r for r in tactics if r["usable"]]
    flagged = [r for r in rows if "hạn chế cạnh tranh" in r["flag"]]
    summary = [
        ("Căn cứ", banner),
        ("Số đối thủ có dữ liệu", f"{len(names)}: " + "; ".join(n[:60] for n in names[:6])),
        ("Số đòn cạnh tranh có căn cứ", f"{len(usable)}/{len(tactics)}"),
        ("Nhóm đòn dùng được", "; ".join(g for g in analysis.GROUPS if any(r["grp"] == g for r in usable)) or "chưa có"),
        ("Tiêu chí phải chuyển pháp chế", len(flagged)),
        ("Độ tin cậy", "Thấp: dữ liệu đối thủ hoặc kỹ thuật còn thiếu" if note["warnings"] or len(names) < 2 else "Trung bình"),
        ("Việc cần làm tiếp", note["warnings"][0] if note["warnings"] else "Rà soát từng đòn và chuẩn bị bằng chứng")]

    per = []
    for n in names:
        mine = [f for f in all_facts if f["competitor"] == n]
        pick = lambda kind: "; ".join(f["content"] for f in mine if f["kind"] == kind)
        per.append({"name": n, "won": sum(f["kind"] == "gói đã trúng" for f in mine), "price": pick("giá"),
                    "discount": pick("mức giảm giá"), "brand": pick("hãng thiết bị"), "jv": pick("liên danh"),
                    "cap": pick("năng lực")})
    tview = [{**r, "basis_txt": _short(r["basis"], known), "ok": "Có" if r["usable"] else "Không"} for r in rows]
    unclear = [{"what": f"{r['grp']}: {r['title']}", "gap": r["flag"]} for r in rows if not r["usable"]]
    unclear += [{"what": "Dữ liệu chung", "gap": w} for w in note["warnings"]]
    unclear += [{"what": p["name"], "gap": "Chưa có thông tin năng lực (không có nghĩa là yếu)"}
                for p in per if not p["cap"]]

    cols = [Col("Nhóm", "grp", width=24), Col("Đối thủ", "competitor", width=26), Col("Nội dung", "title", width=50),
            Col("Căn cứ", "basis_txt", width=60), Col("Lợi ích", "benefit", width=40), Col("Rủi ro", "risk", width=34),
            Col("Bằng chứng cần chuẩn bị", "evidence_needed", width=36), Col("Việc phải làm", "actions", width=36),
            Col("Dùng được", "ok", width=10), Col("Cảnh báo / lý do", "flag", width=50)]
    xlsx = write_xlsx(Path(out_dir) / "So_sanh_doi_thu.xlsx", [
        SheetSpec("Tom_tat", [Col("Mục", "k", width=40), Col("Kết quả", "v", width=100)],
                  [{"k": k, "v": v} for k, v in summary], title=banner),
        SheetSpec("Doi_thu", [Col("Đối thủ", "name", width=40), Col("Số gói trúng", "won", "int", 12),
                              Col("Giá trúng", "price", width=50), Col("Mức giảm giá", "discount", width=34),
                              Col("Hãng (khả năng)", "brand", width=50), Col("Liên danh", "jv", width=34),
                              Col("Năng lực", "cap", width=50)], per, title="So sánh đối thủ"),
        SheetSpec("Su_kien", [Col("Mã", "id", width=7), Col("Đối thủ", "competitor", width=30), Col("Loại", "kind", width=14),
                              Col("Sự kiện", "content", width=70), Col("Kiểm chứng", "ok", width=18),
                              Col("Trích", "quote", width=50), Col("Nguồn", "source", "link", 50)],
                  [{**f, "ok": "Khớp nguồn" if f["verified"] else "Chưa kiểm chứng"} for f in all_facts],
                  title="Sự kiện và nguồn"),
        SheetSpec("Theo_nhom_yeu_cau", [Col("Nhóm yêu cầu", "device_type", width=22), Col("VTD mạnh hơn", "stronger", width=50),
                                        Col("VTD yếu hơn / khắc phục", "weaker", width=50),
                                        Col("Đối thủ có thể không đạt", "competitor_gap", width=50),
                                        Col("Căn cứ", "basis_txt", width=50)],
                  [{**g, "basis_txt": _short(g["basis"], known) or "Chưa có căn cứ"} for g in note["groups"]],
                  title="Theo nhóm yêu cầu"),
        SheetSpec("Don_canh_tranh", cols, [r for r in tview if r["kind"] != "tieu_chi"], title="Các đòn cạnh tranh"),
        SheetSpec("Tieu_chi_de_nghi", [*cols[2:3], Col("Số hãng đáp ứng", "vendors", "int", 14), cols[3], cols[4], *cols[8:]],
                  [r for r in tview if r["kind"] == "tieu_chi"], title="Tiêu chí đề nghị bổ sung"),
        SheetSpec("Con_chua_ro", [Col("Đối tượng", "what", width=60), Col("Thiếu gì", "gap", width=100)], unclear,
                  title="Còn chưa rõ")], Meta(project=project, prompt_version=load_prompt("b2_canh_tranh")[1]))

    blocks = [("p", banner), ("h", 1, "Tóm tắt"), ("ul", [f"{k}: {v}" for k, v in summary[1:]]),
              ("h", 1, "Đối thủ"),
              ("table", ["Đối thủ", "Số gói trúng", "Mức giảm giá", "Hãng (khả năng)"],
               [[p["name"], p["won"], p["discount"] or "chưa rõ", p["brand"] or "chưa rõ"] for p in per]),
              ("h", 1, "Theo nhóm yêu cầu")]
    for g in note["groups"]:
        blocks += [("h", 2, g["device_type"]), ("ul", [
            f"VTD mạnh hơn: {g['stronger'] or 'chưa rõ'}", f"VTD yếu hơn và khắc phục: {g['weaker'] or 'chưa rõ'}",
            f"Đối thủ có thể không đạt: {g['competitor_gap'] or 'chưa rõ'}",
            f"Căn cứ: {_short(g['basis'], known) or 'chưa có – cần kiểm tra'}"])]
    blocks.append(("h", 1, "Các đòn cạnh tranh"))
    for name in analysis.GROUPS:
        blocks.append(("h", 2, name))
        for r in (r for r in rows if r["grp"] == name):
            if r["kind"] == "khong_dung":
                blocks.append(("p", f"Chưa dùng được: {r['flag']}"))
                continue
            blocks.append(("h", 3, r["title"]))
            blocks.append(("ul", [x for x in (
                f"Đối thủ: {r['competitor']}", f"Căn cứ: {_short(r['basis'], known) or 'chưa có'}",
                r["benefit"] and f"Lợi ích: {r['benefit']}", r["risk"] and f"Rủi ro: {r['risk']}",
                r["evidence_needed"] and f"Bằng chứng cần chuẩn bị: {r['evidence_needed']}",
                r["actions"] and f"Việc phải làm: {r['actions']}", r["flag"] and f"Lưu ý: {r['flag']}") if x]))
    blocks += [("h", 1, "Còn chưa rõ"), ("ul", [f"{u['what']} – {u['gap']}" for u in unclear] or ["Không có"]),
               ("p", "Nội dung pháp lý là nhận định tham khảo, cần bộ phận pháp chế/lãnh đạo xác nhận.")]
    word = write_docx(Path(out_dir) / "Chien_luoc_canh_tranh.docx", "Chiến lược cạnh tranh",
                      Meta(project=project, prompt_version=load_prompt("b2_canh_tranh")[1]), blocks)
    return [xlsx, word]
