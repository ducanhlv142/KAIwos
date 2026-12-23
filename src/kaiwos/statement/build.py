"""Điều kiện chạy, nội dung từng dòng (do code quyết định theo ma trận) và xuất file có số phiên bản."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import docx
import yaml

from kaiwos.db import Database
from kaiwos.kho import equipment
from kaiwos.kho.documents import page_texts
from kaiwos.readers import read_any
from kaiwos.match import compare, reviews
from kaiwos.match import requirements as rq
from kaiwos.statement import template as tp
from kaiwos.statement.template import MARK, package_text
from kaiwos.writers import Col, Meta, SheetSpec, write_xlsx

_VERSION = "tuyen_bo v1"
_PARAMS = {"measurement_range": "Dải đo", "accuracy": "Độ chính xác", "resolution": "Độ phân giải",
           "output": "Đầu ra", "communication_interface": "Giao tiếp", "power_supply": "Nguồn cấp",
           "operating_temperature": "Nhiệt độ làm việc", "protection_rating": "Cấp bảo vệ",
           "start_threshold": "Ngưỡng khởi động"}


def _label(name: str) -> str:
    """Tên thông số cho người đọc; chưa có trong bảng thì ghi chung, chi tiết nằm ở file truy vết."""
    return _PARAMS.get(name, "Thông số theo yêu cầu")


class Unsure(ValueError):
    """Không chắc cột nào là cột nào: người dùng phải xác nhận."""


def _last_run(db: Database, project: str):
    return db.conn.execute("SELECT * FROM plan_runs WHERE project=? AND done=1 ORDER BY id DESC LIMIT 1",
                           (project,)).fetchone()


def approve(db: Database, project: str, code: str) -> str:
    run = _last_run(db, project)
    if run is None:
        raise ValueError("Chưa có lượt lập phương án nào xong (bước Phương án hồ sơ, nút Lập và so phương án)")
    plan = next((p for p in json.loads(run["plans"]) if p["code"] == code.upper()), None)
    if plan is None:
        raise ValueError(f"Lượt mới nhất không có phương án {code}")
    db.conn.execute("INSERT INTO plan_approvals(project,run_id,code,approved_at) VALUES (?,?,?,?)",
                    (project, run["id"], plan["code"], datetime.now().isoformat(timespec="seconds")))
    db.conn.commit()
    return f"{plan['code']} – {plan['name']}"


def approved(db: Database, project: str) -> tuple[dict, dict] | None:
    row = db.conn.execute(
        "SELECT a.code, r.snapshot, r.plans FROM plan_approvals a JOIN plan_runs r ON r.id=a.run_id "
        "WHERE a.project=? ORDER BY a.id DESC LIMIT 1", (project,)).fetchone()
    if row is None:
        return None
    return next(p for p in json.loads(row["plans"]) if p["code"] == row["code"]), json.loads(row["snapshot"])


def _templates(folder: Path) -> list[Path]:
    return sorted(p for p in Path(folder).glob("*.docx") if not p.name.startswith("~$"))


def missing(db: Database, project: str, folder: Path, template: Path | None = None) -> list[str]:
    out = []
    doc, _ = rq.active(db, project)
    if doc is None or doc["role"] != "HSMT":
        out.append("Chưa có HSMT chính thức được xác nhận (vào tab Thiết bị & tiêu chuẩn, mục Đối chiếu: đọc file, đánh dấu “Đây là HSMT”, rồi bấm nút Xác nhận)")
    chosen = approved(db, project)
    if chosen is None:
        out.append("Chưa có phương án hồ sơ được duyệt (ở bước Phương án hồ sơ bấm “Lập và so phương án”, rồi chọn một phương án ngay tại đây và bấm “Duyệt phương án này”)")
    elif chosen[1]["mode"] != "HSMT":
        out.append("Phương án đã duyệt được lập theo BCNCKT: bấm “Lập và so phương án” lại rồi duyệt lại")
    files = [Path(template)] if template else _templates(folder)
    if not files or not files[0].is_file():
        out.append(f"Chưa có file mẫu .docx của dự án tương tự trong {folder}")
    elif len(files) > 1:
        out.append(f"Có {len(files)} file mẫu trong {folder}: chọn một bằng --mau")
    return out


def _located(reqs: list[dict], lines: list[str]) -> list[tuple[dict, str]]:
    """(yêu cầu, số hiệu) theo thứ tự trong HSMT. Cùng một câu lặp ở nhiều mục: lần thứ k ứng với lần xuất hiện
    thứ k; dòng không định vị được đi ngay sau dòng trước nó."""
    flat = [" ".join(x.split()).lower() for x in lines]
    seen: dict[str, int] = {}
    last, keyed = 0, []
    for i, r in enumerate(reqs):
        head = " ".join(r["quote"].split())[:30].lower()
        hits = [n for n, line in enumerate(flat) if head and head in line]
        number = ""
        if hits:
            k = seen.get(head, 0)
            seen[head] = k + 1
            last = hits[min(k, len(hits) - 1)]
            m = re.match(r"^((?:\d+(?:\.\d+)*|[ivxl]+|[a-z])[.)]?)\s+", flat[last])
            number = m[1].rstrip(".)") if m else ""
        keyed.append((last, i, r, number))
    return [(r, number) for _, _, r, number in sorted(keyed, key=lambda x: x[:2])]


def _rows(db: Database, project: str) -> tuple[dict, list[dict]]:
    doc, reqs = rq.active(db, project)
    plan, snap = approved(db, project)
    cands = {c["id"]: c for cs in snap["candidates"].values() for c in cs}
    chosen: dict[str, dict] = {}
    for ln in snap["lines"]:
        cid = plan["config"].get(ln["key"])
        if cid in cands:
            chosen[ln["device_type"]] = cands[cid]
    params: dict[str, list] = {}
    for p in equipment.find(db):
        params.setdefault(" ".join(filter(None, (p["vendor"], p["model"], p["version"]))), []).append(p)
    located: list[tuple[dict, str]] = []
    for path in dict.fromkeys(r["doc_path"] for r in reqs):          # số hiệu và thứ tự tính trong từng file HSMT
        source = Path(path)
        lines = [x for _, text in page_texts(read_any(source)) for x in text.split("\n")] if source.is_file() else []
        located += _located([r for r in reqs if r["doc_path"] == path], lines)
    several = len({r["doc_path"] for r in reqs}) > 1
    out, settled = [], reviews.load(db, project)
    for i, (r, number) in enumerate(located, 1):
        model = chosen.get(r["device_type"])
        have = [p for p in params.get(model["id"], []) if p["device_type"] == r["device_type"]] if model else []
        got = reviews.judge(r, have, model["id"] if model else reviews.NO_MODEL, settled)
        parts, used, result, review = got["parts"], got["used"], got["result"], got["review"]
        reason = got["reason"] or "Phương án đã duyệt chưa có model cho loại thiết bị này"
        offered = "; ".join(" ".join(filter(None, (_label(p["name"]), p["value"], p["unit"],
                                                   f"({p['condition']})" if p["condition"] else ""))) for p in used)
        proof = "; ".join(dict.fromkeys(f"{p['document']}, trang {p['page']}" for p in used))
        if review:                       # chỉ ghi phần người duyệt cho phép đưa vào hồ sơ, không ghi căn cứ nội bộ
            offered, proof = review["offer"] or offered, review["proof"] or proof
        verbatim = bool(r["page"] or r["line"])
        open_points = ", ".join(dict.fromkeys(
            _label(c["param"]).lower() for c, x in zip(r["conditions"], parts) if x["result"] != "DAT")) or "yêu cầu này"
        ask = "chỉ đáp ứng có điều kiện" if result == "CO_DIEU_KIEN" else "xác nhận mức đáp ứng"
        verdict = {"DAT": "Đáp ứng", "KHONG_DAT": "Không đáp ứng"}.get(result, f"[{MARK}: {ask} – {open_points}]")
        if not verbatim:
            verdict = f"[{MARK}: đối chiếu nguyên văn với HSMT] " + ("" if verdict == "Đáp ứng" else verdict)
        out.append({
            "stt": number or str(i), "group": r["item"] or r["device_type"], "code": r["code"],
            "yeu_cau": r["quote"] if verbatim else r["requirement"],
            "chao_so": offered or f"[{MARK}: thông số chào]",
            "model": model["id"] if model else "—" if review else f"[{MARK}: model]",
            "tai_lieu": proof or f"[{MARK}: tài liệu chứng minh kèm số trang]", "ket_qua": verdict.strip(),
            "matrix": compare.RESULT_VI[result], "reason": reason, "verbatim": "Có" if verbatim else "Không",
            "where": (f"{r['doc_title']}, " if several else "") + (f"trang {r['page']}" if r["page"] else f"dòng {r['line']}" if r["line"] else "không khớp"),
            "page": used[0]["page"] if used else None, "device_type": r["device_type"]})
    return doc, out


def _fill(rows: list[dict], fields: set[str]) -> list[dict]:
    """Mẫu thiếu cột nào thì nội dung đó ghi chung vào ô thông số chào, không bỏ mất."""
    out = []
    for r in rows:
        extra = [r["chao_so"]]
        if "model" not in fields:
            extra.append(f"Model: {r['model']}")
        if "tai_lieu" not in fields:
            extra.append(f"Tài liệu: {r['tai_lieu']}")
        if "ket_qua" not in fields:
            extra.append(r["ket_qua"])
        out.append({**r, "chao": ". ".join(extra)})
    return out


def _next(out_dir: Path, project: str) -> str:
    safe = re.sub(r"[^\w\-]+", "_", project)
    used = [int(m[1]) for f in out_dir.glob(f"Tuyen_bo_dap_ung_{safe}_v*")
            if (m := re.search(r"_v(\d+)", f.name))]
    return f"Tuyen_bo_dap_ung_{safe}_v{max(used, default=0) + 1:02d}"


def make(db: Database, project: str, folder: Path, out_dir: Path, *, template: Path | None = None,
         columns: str | None = None, project_name: str | None = None) -> dict:
    lacking = missing(db, project, folder, template)
    if lacking:
        raise ValueError("\n".join(lacking))
    path = Path(template) if template else _templates(folder)[0]
    document = docx.Document(str(path))
    side = path.with_suffix(".yaml")
    declared = (yaml.safe_load(side.read_text(encoding="utf-8")) or {}) if side.is_file() else {}

    tables = [(t, *tp.guess(tp.headers(t))) for t in document.tables]
    if columns:
        table = max(document.tables, key=lambda t: len(t.rows), default=None)
    else:
        table = max(tables, key=lambda x: (len(x[1]), len(x[0].rows)), default=(None,))[0]
    if table is None:
        raise ValueError("Mẫu không có bảng nào")
    if columns:
        cols = tp.parse_columns(columns, len(table.rows[0].cells))
    else:
        cols, doubts = next((c, d) for t, c, d in tables if t._tbl is table._tbl)
        if doubts:
            listing = "; ".join(f"{i + 1}: {t or '(trống)'}" for i, t in enumerate(tp.headers(table)))
            raise Unsure(f"Chưa chắc cột của mẫu ({'; '.join(doubts)}). Các cột: {listing}. "
                         "Xác nhận bằng --cot, ví dụ: --cot \"1=stt,2=yeu_cau,3=chao,4=model,5=ket_qua\"")

    doc, rows = _rows(db, project)
    name = project_name or project
    old = tp.old_strings(document, table, cols, [str(x) for x in declared.get("cu") or []])
    new_values = {str(k): str(v).replace("{ten_du_an}", name) for k, v in (declared.get("thay") or {}).items()}
    labelled = [m.strip(" .;") for m in tp._LABEL.findall(package_text(document))]
    mapping = {s: new_values.get(s) or (name if s in labelled else f"[{MARK}]") for s in {*old, *new_values}}
    mapping = dict(sorted(mapping.items(), key=lambda kv: -len(kv[0])))
    images = tp.strip_traces(document)
    tp.replace_text(document, mapping)                  # thay trước, để không đụng nội dung mới ghi vào bảng
    tp.replace_rows(table, cols, _fill(rows, set(cols.values())))
    everything = package_text(document)
    leftover = [s for s in old if s in everything and s not in mapping.values() and s not in name]

    failed = [r for r in rows if r["matrix"] == compare.RESULT_VI["KHONG_DAT"]]
    pending = [r for r in rows if MARK in " ".join((r["ket_qua"], r["chao_so"], r["model"], r["tai_lieu"]))]
    draft = bool(failed or pending or leftover or MARK in everything)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = _next(out_dir, project)
    target = out_dir / f"{stem}{'_NHAP' if draft else ''}.docx"
    document.save(target)

    header_images = sum(len(list(s.header._element.iter(tp.qn("w:drawing")))) +
                        len(list(s.footer._element.iter(tp.qn("w:drawing")))) for s in document.sections)
    summary = [
        ("Trạng thái", "BẢN NHÁP – chưa được nộp" if draft else "Đủ bằng chứng, chờ người có thẩm quyền rà soát"),
        ("HSMT", doc["title"]), ("Phương án đã duyệt", approved(db, project)[0]["code"]), ("File mẫu", path.name),
        ("Số yêu cầu", len(rows)), ("Đáp ứng", sum(r["ket_qua"] == "Đáp ứng" for r in rows)),
        ("Không đáp ứng", len(failed)), ("Còn cần bổ sung", len(pending)),
        ("Lưu ý về đủ dòng", "Danh sách yêu cầu do AI trích từ HSMT: phải đối chiếu lại với HSMT trước khi nộp"),
        ("Ảnh đã xoá khỏi thân file (chữ ký, con dấu)", images),
        ("Ảnh còn ở đầu/chân trang (cần kiểm tra)", header_images),
        ("Chuỗi dự án cũ đã thay", "; ".join(mapping) or "không nhận ra chuỗi nào"),
        ("Chuỗi dự án cũ còn sót", "; ".join(leftover) or "không thấy"),
        ("Cách rà dữ liệu cũ", "Tên có nhãn Dự án/Gói thầu, số hợp đồng, model trong bảng mẫu, và danh sách trong "
                               f"{side.name}; tên riêng khác phải tự đọc lại")]
    cols_x = [Col("Số hiệu", "stt", width=9), Col("Mã yêu cầu", "code", width=13), Col("Yêu cầu", "yeu_cau", width=50),
              Col("Nguyên văn", "verbatim", width=11), Col("Vị trí HSMT", "where", width=13),
              Col("Model", "model", width=24), Col("Thông số chào", "chao_so", width=36),
              Col("Kết quả đối chiếu", "matrix", width=16), Col("Ghi trong tuyên bố", "ket_qua", width=40),
              Col("Tài liệu chứng minh", "tai_lieu", width=36), Col("Lý do", "reason", width=50)]
    trace = write_xlsx(out_dir / f"{stem}{'_NHAP' if draft else ''}_truy_vet.xlsx", [
        SheetSpec("Tom_tat", [Col("Mục", "k", width=44), Col("Kết quả", "v", width=90)],
                  [{"k": k, "v": v} for k, v in summary], title="Truy vết tuyên bố đáp ứng"),
        SheetSpec("Truy_vet", cols_x, rows, title="Từng dòng yêu cầu"),
        SheetSpec("Khong_dap_ung", cols_x, failed, title="Dòng không đáp ứng"),
        SheetSpec("Can_bo_sung", cols_x, pending, title="Dòng cần bổ sung")],
        Meta(project=project, prompt_version=_VERSION))
    return {"docx": target, "xlsx": trace, "rows": len(rows), "failed": len(failed), "pending": len(pending),
            "leftover": leftover, "images": images, "draft": draft}
