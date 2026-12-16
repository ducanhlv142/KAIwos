"""Rà soát cuối ngày: sinh file Ra_soat_cuoi_ngay_YYYY-MM-DD.xlsx theo mẫu R1."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import openpyxl

from kaiwos.config import ROOT
from kaiwos.db import Database
from kaiwos.writers import Col, Meta, SheetSpec, write_xlsx

VERDICTS = ("đúng", "sai", "thiếu")


def _day_rows(db: Database, table: str, day: str, project: str | None):
    q = f"SELECT * FROM {table} WHERE substr(created_at,1,10)=?"
    a = [day]
    if project:
        q += " AND project=?"
        a.append(project)
    return [dict(r) for r in db.conn.execute(q, a)]


def _changelog_rows() -> list[dict]:
    p = ROOT / "prompts" / "CHANGELOG.md"
    rows = []
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.startswith("- "):
                rows.append({"entry": line[2:]})
    return rows


def _a2_rows(output_root: Path, day: str) -> list[dict]:
    rows = []
    root = Path(output_root)          # lượt chạy nằm ngay dưới output/ (kiểu cũ) hoặc trong thư mục dự án
    dirs = [*root.glob(f"{day}_*_agent2"), *root.glob(f"*/{day}_*_agent2")]
    for d in sorted(dirs, key=lambda x: x.name):
        f = d / "A2_Checklist_tuan_thu.xlsx"
        if not f.exists():
            continue
        ws = openpyxl.load_workbook(f)["Checklist"]
        hdr = next((r for r in range(1, 15) if ws.cell(r, 1).value == "#"), None)
        for r in range(hdr + 1, ws.max_row + 1) if hdr else []:
            if ws.cell(r, 1).value is not None:
                rows.append({"ref": f"A2:{d.name}:#{ws.cell(r, 1).value}",
                             "summary": f"{ws.cell(r, 3).value} → {ws.cell(r, 5).value}"})
    return rows


def build_review(db: Database, day: date, project: str | None = None, output_root: str | Path = "output",
                 out_dir: str | Path | None = None, prompt_versions: dict | None = None) -> Path:
    d = day.isoformat()
    tenders = _day_rows(db, "tenders", d, project)
    prices = _day_rows(db, "unit_prices", d, project)
    sessions = [dict(r) for r in db.conn.execute("SELECT * FROM sessions WHERE substr(started_at,1,10)=?", (d,))
                if not project or r["project"] == project]
    inacc = [r for r in db.list_inaccessible(project) if r["logged_at"][:10] == d]
    conf = {k: sum(t["confidence"] == k for t in tenders) for k in ("Cao", "Trung bình", "Thấp")}
    unver = [t for t in tenders if "không khớp nguyên văn" in (t.get("notes") or "")]
    a1s = [s for s in sessions if s["agent"] == "agent1"]
    a2s = [s for s in sessions if s["agent"] == "agent2"]

    s1 = SheetSpec("1_Agent1", [Col("Hạng mục", "k", width=55), Col("Số lượng", "n", width=22), Col("Ghi chú", "note", width=60)], [
        {"k": "Gói thầu/hợp đồng AWOS mới thu thập (Bảng A)", "n": len(tenders), "note": ""},
        {"k": "Trong đó mức tin cậy Cao / Trung bình / Thấp",
         "n": f"{conf['Cao']} / {conf['Trung bình']} / {conf['Thấp']}", "note": "Cao = A, Trung bình = B, Thấp = C trong mẫu R1 cũ"},
        {"k": "Manh mối chưa xác minh (bằng chứng không khớp nguyên văn)", "n": len(unver), "note": ""},
        {"k": "Đơn giá hạng mục cập nhật (Bảng B)", "n": len(prices), "note": ""},
        {"k": "Số lần chạy Agent 1 trong ngày (Bảng C)", "n": len(a1s),
         "note": f"Phiên bản prompt: {', '.join(sorted({s['prompt_version'] or '?' for s in a1s})) or '-'}"},
        {"k": "Nguồn không truy cập được trong ngày", "n": len(inacc), "note": "; ".join(r["url"] for r in inacc)[:300]}],
        title=f"1. Kết quả Agent 1 – {day:%d/%m/%Y}")
    s2 = SheetSpec("2_Agent2", [Col("Hạng mục", "k", width=40), Col("Nội dung chính", "v", width=80),
                                Col("Căn cứ đã kiểm tra?", "c", width=20)], [
        {"k": "Lần chạy Agent 2 trong ngày", "v": "; ".join(s["done"] or "" for s in a2s) or "(không có)", "c": ""},
        {"k": "Cảnh báo/việc còn mở", "v": "; ".join(s["open_items"] or "" for s in a2s) or "", "c": ""},
        {"k": "Rủi ro mới phát hiện", "v": "", "c": ""}, {"k": "Phương án chiến lược thay đổi", "v": "", "c": ""}],
        title=f"2. Kết quả Agent 2 – {day:%d/%m/%Y}")
    s3_rows = []
    for s in sessions:
        if s["errors"]:
            s3_rows.append({"agent": s["agent"], "err": "Lỗi phiên", "ex": s["errors"][:300]})
    for t in unver:
        s3_rows.append({"agent": "agent1", "err": "Bằng chứng không khớp nguyên văn", "ex": t["package_name"]})
    for r in inacc:
        s3_rows.append({"agent": "agent1", "err": "Nguồn không truy cập được", "ex": f"{r['url']}: {r['reason']}"})
    s3_rows += [{"agent": "", "err": "", "ex": ""}] * 3
    s3 = SheetSpec("3_Loi_han_che", [Col("Agent", "agent", width=12), Col("Lỗi (bịa số, sai nguồn, thiếu cột, lạc đề, sai điều khoản…)", "err", width=50),
                                    Col("Ví dụ cụ thể", "ex", width=80)], s3_rows,
                   title="3. Lỗi/hạn chế của Agent (đã tự điền các lỗi hệ thống phát hiện; người rà soát bổ sung)")
    s4 = SheetSpec("4_Chinh_prompt", [Col("Agent", "agent", width=12), Col("Đoạn instructions cần sửa", "old", width=50),
                                      Col("Nội dung sửa", "new", width=70), Col("Duyệt (x = duyệt)", "ok", width=16)],
                   [{"agent": "", "old": "", "new": "", "ok": ""}] * 3,
                   title="4. Quyết định chỉnh prompt (người có thẩm quyền duyệt)",
                   note="Dòng đánh dấu x ở cột Duyệt sẽ được nạp bằng 'kaiwos feedback import'.")
    s5 = SheetSpec("5_Viec_ngay_mai", [Col("Mục", "k", width=40), Col("Nội dung", "v", width=80)],
                   [{"k": "Agent 1", "v": ""}, {"k": "Agent 2", "v": ""}, {"k": "Cần lãnh đạo hỗ trợ", "v": ""}],
                   title="5. Việc ngày mai")
    rs = ([{"ref": f"A1:Bang_A:#{t['id']}", "summary": f"{t['package_name']} | giá trúng {t['award_price']} | {t.get('winner') or '?'} | tin cậy {t['confidence']}"} for t in tenders]
          + [{"ref": f"A1:Bang_B:#{p['id']}", "summary": f"{p['category']}: {p['item_name']} = {p['price_orig']} {p['currency'] or '(chưa rõ tiền tệ)'} /{p['unit']}"} for p in prices]
          + _a2_rows(Path(output_root), d))
    s6 = SheetSpec("Ket_qua_ra_soat", [Col("Tham chiếu", "ref", width=38), Col("Kết quả agent", "summary", width=90),
                                      Col("Đúng/Sai/Thiếu", "verdict", width=16), Col("Nhận xét người rà soát", "comment", width=50),
                                      Col("Đề xuất sửa prompt", "sugg", width=50)], rs,
                   title="Rà soát từng kết quả", note="Điền cột 'Đúng/Sai/Thiếu' rồi chạy 'kaiwos feedback import <file>'.")
    s7 = SheetSpec("Nhat_ky_phien_ban_prompt", [Col("Nhật ký", "entry", width=110)], _changelog_rows(), title="Nhật ký phiên bản prompt")
    versions = prompt_versions or {}
    meta = Meta(project=project or "tất cả dự án", prompt_version=", ".join(f"{k} {v}" for k, v in versions.items()) or "-")
    out = Path(out_dir or Path(output_root) / f"{d}_review")
    return write_xlsx(out / f"Ra_soat_cuoi_ngay_{d}.xlsx", [s1, s2, s3, s4, s5, s6, s7], meta)


def _norm_verdict(v) -> str | None:
    import unicodedata
    s = unicodedata.normalize("NFD", str(v or "").strip().lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").replace("đ", "d")
    return {"dung": "đúng", "sai": "sai", "thieu": "thiếu"}.get(s)


def import_feedback(db: Database, path: str | Path, review_date: str | None = None) -> dict:
    """Nạp file rà soát đã điền vào bảng feedback. Trả {'feedback': n, 'prompt_edits': n, 'skipped': [...]}."""
    wb = openpyxl.load_workbook(path)
    day = review_date or (Path(path).stem.rsplit("_", 1)[-1] if Path(path).stem[-10:].count("-") == 2 else date.today().isoformat())
    n_fb = n_pe = 0
    skipped = []

    def rows(name):
        if name not in wb.sheetnames:
            return
        ws = wb[name]
        hdr = next((r for r in range(1, 20) if ws.cell(r, 1).value in ("Tham chiếu", "Agent")), None)
        if hdr is None:
            return
        for r in range(hdr + 1, ws.max_row + 1):
            yield r, [ws.cell(r, c).value for c in range(1, 6)]

    for r, v in rows("Ket_qua_ra_soat") or []:
        if v[0] is None or v[2] in (None, ""):
            continue
        verdict = _norm_verdict(v[2])
        if not verdict:
            skipped.append(f"Ket_qua_ra_soat dòng {r}: '{v[2]}' không phải đúng/sai/thiếu")
            continue
        db.add_feedback(review_date=day, output_ref=str(v[0]), verdict=verdict, comment=v[3] or "",
                        prompt_suggestion=v[4] or "")
        n_fb += 1
    for r, v in rows("4_Chinh_prompt") or []:
        if not (v[1] or v[2]) or str(v[3] or "").strip().lower() not in {"x", "✓", "☑", "có", "co", "duyệt", "duyet"}:
            continue
        agent = str(v[0] or "").strip().lower().replace(" ", "") or "agent1"
        agent = agent if agent.startswith("agent") else f"agent{agent[-1]}" if agent[-1:].isdigit() else agent
        db.add_feedback(review_date=day, output_ref=f"prompt:{agent}", verdict="thiếu", comment=str(v[1] or ""),
                        prompt_suggestion=str(v[2] or ""))
        n_pe += 1
    return {"feedback": n_fb, "prompt_edits": n_pe, "skipped": skipped}
