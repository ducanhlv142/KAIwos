"""B2_chien_luoc/So_sanh_doi_thu.xlsx (hãng mình với hãng đối thủ) và Chien_luoc_canh_tranh.docx."""
from __future__ import annotations

from pathlib import Path

from kaiwos.agents.base import load_prompt
from kaiwos.compete import analysis, hang, nha_thau
from kaiwos.db import Database
from kaiwos.kho import standards
from kaiwos.legal import Registry
from kaiwos.match import report as match_report
from kaiwos.match import requirements as rq
from kaiwos.match.compare import RESULT_VI
from kaiwos.writers import Col, Meta, SheetSpec, write_docx, write_xlsx

NO_RIVAL = "(chưa có datasheet hãng đối thủ)"


def _short(basis: list[str], known: dict) -> str:
    return "; ".join(f"{b}: {known[b].splitlines()[0][:110]}" if b in known else b for b in basis)


def _value(cell: dict) -> str:
    return " – ".join(x for x in (cell["model"], cell["text"]) if x) or "Chưa rõ"


def long_rows(compared: list[dict]) -> list[dict]:
    """Mỗi (thông số, hãng đối thủ) một dòng để lọc trong Excel."""
    out = []
    for res in compared:
        for r in res["rows"]:
            base = {"device_type": r["device_type"], "source": r["source"], "title": r["title"], "need": r["need"],
                    "where": r["where"], "mine": _value(r["mine"]), "mine_where": r["mine"]["where"],
                    "mine_result": RESULT_VI.get(r["mine"]["result"], "")}
            for v in r["rivals"] or {NO_RIVAL: None}:
                other = r["rivals"].get(v)
                out.append({**base, "vendor": v, "other": _value(other) if other else "",
                            "other_where": other["where"] if other else "",
                            "other_result": RESULT_VI.get(other["result"], "") if other else "",
                            "verdict": hang.VERDICT[r["verdicts"].get(v)],
                            "reason": r["reasons"].get(v) or (r["mine"]["reason"] if r["verdicts"].get(v) is None else "")})
    return out


def write_compare(out_dir: Path, db: Database, project: str) -> Path:
    """So sánh hãng luôn lập được (không gọi Claude); đã phân tích thì kèm các đòn cạnh tranh."""
    mine = hang.mine_of(db, project)
    if not mine:
        raise ValueError(hang.NOT_CHOSEN)
    compared = hang.overview(db, project, mine)
    rows, note = analysis.tactics(db, project), analysis.notes(db, project)
    doc, _ = rq.active(db, project)
    banner = match_report.banner(doc) if doc else "Chưa đọc BCNCKT/HSMT: phân tích chưa gắn với yêu cầu kỹ thuật"
    lines = long_rows(compared)
    strong, weak = ([x for res in compared for x in res[k]] for k in ("strengths", "weaknesses"))
    rivals = sorted({v for res in compared for v in res["rivals"]})
    known = note["facts"]
    prices = [{"device_type": res["device_type"], "vendor": v, **p} for res in compared
              for v, ps in res["prices"].items() for p in ps or [{}]]              # chưa có giá: vẫn có dòng, ô giá để trống
    priced = sum(1 for p in prices if p.get("price"))

    unclear = [{"what": f"{r['device_type']}: {r['title']} ({r['vendor']})", "gap": r["reason"] or "Chưa so được"}
               for r in lines if r["verdict"] == "Chưa rõ" and r["title"].split(" – ")[0] not in (
                   "Nguồn", "Giao tiếp", "Ngõ ra")]
    unclear += [{"what": res["device_type"], "gap": f"Kho chưa có datasheet của {mine} cho loại này"}
                for res in compared if not res["model"]]
    unclear += [{"what": res["device_type"], "gap": "Chưa có datasheet của hãng đối thủ nào cho loại này"}
                for res in compared if not res["rivals"]]
    registry = Registry(standards.REGISTRY_PATH)
    for number in sorted({c["number"] for c in standards.clauses(db) if standards.limits(c)["conditions"]}):
        ok, status = standards.status_text(registry, number)
        if not ok:
            unclear.append({"what": number, "gap": f"Tiêu chuẩn chỉ để tham khảo: {status}"})
    unclear += [{"what": f"{r['grp']}: {r['title']}", "gap": r["flag"]} for r in rows if not r["usable"]]
    unclear += [{"what": "Dữ liệu chung", "gap": w} for w in note["warnings"]]

    usable = [r for r in rows if r["usable"]]
    summary = [("Căn cứ", banner), ("Hãng mình chào", mine),
               ("Hãng đối thủ đã có datasheet", "; ".join(rivals) or "Chưa có: cần tìm datasheet hãng đối thủ"),
               ("Số điểm mình hơn (có trang datasheet)", len(strong)), ("Số điểm mình yếu cần khắc phục", len(weak)),
               ("Số dòng chưa so được", len(unclear)),
               ("Giá thiết bị", f"{priced} mức giá đã có; hãng chưa có giá thì để trống"),
               ("Số đòn cạnh tranh có căn cứ", len(usable) if rows else "Chưa phân tích")]
    c = {k: Col(h, k, width=w) for k, h, w in (
        ("grp", "Nhóm", 24), ("competitor", "Đối thủ", 26), ("title", "Nội dung", 50), ("basis_txt", "Căn cứ", 60),
        ("benefit", "Lợi ích", 40), ("risk", "Rủi ro", 34), ("evidence_needed", "Bằng chứng cần chuẩn bị", 36),
        ("actions", "Việc phải làm", 36), ("ok", "Dùng được", 10), ("flag", "Cảnh báo / lý do", 50))}
    points = [Col("Loại thiết bị", "device_type", width=20), Col("So với hãng", "vendor", width=24),
              Col("Nội dung", "text", width=80), Col("Trang datasheet", "basis", width=60), Col("Việc cần làm", "action", width=48)]
    sheets = [
        SheetSpec("Tom_tat", [Col("Mục", "k", width=40), Col("Kết quả", "v", width=100)],
                  [{"k": k, "v": v} for k, v in summary], title=banner),
        SheetSpec("So_sanh_ky_thuat", [
            Col("Loại thiết bị", "device_type", width=18), Col("So theo", "source", width=20), Col("Thông số", "title", width=34),
            Col("Mức cần đạt", "need", width=26), Col("Nơi quy định", "where", width=36), Col(f"Mình: {mine}", "mine", width=36),
            Col("Mình đạt?", "mine_result", width=12), Col("Trang datasheet của mình", "mine_where", width=32),
            Col("Hãng đối thủ", "vendor", width=24), Col("Đối thủ", "other", width=36), Col("Đối thủ đạt?", "other_result", width=12),
            Col("Trang datasheet đối thủ", "other_where", width=32), Col("Nhận xét", "verdict", width=13),
            Col("Vì sao chưa rõ", "reason", width=50)], lines, title="So kỹ thuật với hãng đối thủ",
            note="Lấy giá trị bất lợi nhất của mình và tốt nhất của đối thủ. Thiếu số liệu thì ghi Chưa rõ."),
        SheetSpec("Diem_manh", points, strong, title="Điểm mạnh để nêu trong hồ sơ"),
        SheetSpec("Diem_yeu", points, weak, title="Điểm yếu cần khắc phục"),
        SheetSpec("Gia_thiet_bi", [
            Col("Loại thiết bị", "device_type", width=18), Col("Hãng", "vendor", width=24), Col("Model", "model", width=24),
            Col("Hạng mục", "item", width=44), Col("Giá gốc", "price", width=22), Col("Người bán", "seller", width=20), Col("Quy ra VNĐ", "price_vnd", "vnd", 18),
            Col("Loại giá", "kind", width=16), Col("Ngày/năm", "date", width=12), Col("Trạng thái", "status", width=13),
            Col("Còn thiếu gì", "missing", width=60), Col("Nguồn", "source", "link", 50)], prices, title="Giá thiết bị đã có",
            note="Ô giá trống là chưa tìm được giá. Giá niêm yết, giá hợp đồng khác phạm vi nên chỉ để tham khảo."),
        *nha_thau.sheets(nha_thau.packages(db, project))]
    if rows:
        view = [{**r, "basis_txt": _short(r["basis"], known), "ok": "Có" if r["usable"] else "Không"} for r in rows]
        sheets += [
            SheetSpec("Theo_nhom_yeu_cau", [Col("Loại thiết bị", "device_type", width=22), Col("Mình hơn", "stronger", width=50),
                                            Col("Mình kém / khắc phục", "weaker", width=50),
                                            Col("Hãng đối thủ có thể không đạt", "competitor_gap", width=50), c["basis_txt"]],
                      [{**g, "basis_txt": _short(g["basis"], known) or "Chưa có căn cứ"} for g in note["groups"]],
                      title="Nhận định theo loại thiết bị"),
            SheetSpec("Don_canh_tranh", list(c.values()), [r for r in view if r["kind"] != "tieu_chi"], title="Các đòn cạnh tranh"),
            SheetSpec("Tieu_chi_de_nghi", [c["title"], Col("Số hãng đáp ứng", "vendors", "int", 14), c["basis_txt"], c["benefit"],
                                           c["ok"], c["flag"]], [r for r in view if r["kind"] == "tieu_chi"],
                      title="Tiêu chí đề nghị bổ sung"),
            SheetSpec("Can_cu", [Col("Mã", "id", width=8), Col("Nội dung", "text", width=140)],
                      [{"id": k, "text": v[:1500]} for k, v in known.items()], title="Căn cứ đã dùng khi phân tích")]
    sheets.append(SheetSpec("Con_chua_ro", [Col("Đối tượng", "what", width=60), Col("Thiếu gì", "gap", width=100)], unclear,
                            title="Còn chưa rõ"))
    return write_xlsx(Path(out_dir) / "So_sanh_doi_thu.xlsx", sheets,
                      Meta(project=project, prompt_version=load_prompt("b2_canh_tranh")[1]))


def write_all(out_dir: Path, db: Database, project: str) -> list[Path]:
    rows, note = analysis.tactics(db, project), analysis.notes(db, project)
    if not rows:
        raise ValueError(f"Dự án {project} chưa phân tích cách cạnh tranh (tab Thiết bị & tiêu chuẩn, mục Đối thủ, "
                         "nút Phân tích cách cạnh tranh)")
    known = note["facts"]
    compared = hang.overview(db, project)
    doc, _ = rq.active(db, project)
    banner = match_report.banner(doc) if doc else "Chưa đọc BCNCKT/HSMT: phân tích chưa gắn với yêu cầu kỹ thuật"
    files = [write_compare(out_dir, db, project)]
    strong, weak = ([x for res in compared for x in res[k]] for k in ("strengths", "weaknesses"))
    rivals = sorted({v for res in compared for v in res["rivals"]})
    usable = [r for r in rows if r["usable"]]
    point = lambda x: f"{x['device_type']} – {x['text']}. Nguồn: {x['basis']}. {x['action']}"
    bidders = nha_thau.summary(nha_thau.packages(db, project))
    money = lambda v: f"{v:,.0f}" if v else ""
    blocks = [("p", banner), ("h", 1, "Tóm tắt"), ("ul", [
        f"Hãng mình chào: {hang.mine_of(db, project) or 'chưa chọn'}",
        f"Hãng đối thủ đã có datasheet: {'; '.join(rivals) or 'chưa có'}",
        f"Mình hơn {len(strong)} điểm, cần khắc phục {len(weak)} điểm (đều có trang datasheet)",
        f"Đòn cạnh tranh có căn cứ: {len(usable)}"]),
        ("h", 1, "Điểm mạnh kỹ thuật để nêu trong hồ sơ"), ("ul", [point(x) for x in strong] or ["Chưa có điểm nào đủ bằng chứng"]),
        ("h", 1, "Điểm yếu kỹ thuật cần khắc phục"), ("ul", [point(x) for x in weak] or ["Chưa phát hiện từ số liệu đang có"]),
        ("h", 1, "Nhận định theo loại thiết bị")]
    for g in note["groups"]:
        blocks += [("h", 2, g["device_type"]), ("ul", [
            f"Mình hơn: {g['stronger'] or 'chưa rõ'}", f"Mình kém và cách khắc phục: {g['weaker'] or 'chưa rõ'}",
            f"Hãng đối thủ có thể không đạt: {g['competitor_gap'] or 'chưa rõ'}",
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
    if bidders:
        blocks += [("h", 1, "Giá của các nhà thầu"), ("p", nha_thau.NOTE),
                   ("table", ["Nhà thầu", "Số gói trúng", "Giá trúng thấp nhất", "Giá trúng cao nhất", "Mức giảm (trung vị)"],
                    [[b["name"], b["won"], money(b["low"]), money(b["high"]), f"{b['cut']:.1%}" if b["cut"] is not None else ""]
                     for b in bidders])]
    gaps = [f"{r['grp']}: {r['title']} – {r['flag']}" for r in rows if not r["usable"]] + note["warnings"]
    blocks += [("h", 1, "Còn chưa rõ"), ("ul", gaps or ["Không có"]),
               ("p", "Nội dung pháp lý là nhận định tham khảo, cần bộ phận pháp chế/lãnh đạo xác nhận.")]
    return files + [write_docx(Path(out_dir) / "Chien_luoc_canh_tranh.docx", "Chiến lược cạnh tranh",
                               Meta(project=project, prompt_version=load_prompt("b2_canh_tranh")[1]), blocks)]
