"""Đòn cạnh tranh và tiêu chí đề nghị. Đối thủ là hãng sản xuất; nhà thầu chỉ cho dữ liệu giá.

LLM đề xuất; code kiểm căn cứ và đếm số hãng đáp ứng."""
from __future__ import annotations

import json
import re
from datetime import datetime

from kaiwos.compete import facts, hang
from kaiwos.db import Database
from kaiwos.kho import equipment, standards, vendors
from kaiwos.legal import Registry
from kaiwos.llm import LLMClient, LLMError
from kaiwos.match import compare
from kaiwos.match import report as match_report

GROUPS = ["Làm nổi điểm mạnh", "Đánh vào điểm yếu đối thủ", "Giá", "Cấu hình", "Liên danh, thầu phụ", "Dịch vụ",
          "Góp ý, làm rõ HSMT", "Sau mở thầu"]
COMPANY_CHARS = 30000
MAX_MATRIX_LINES = 150
_MADE_FOR = "hang_phan_tich"              # phân tích gần nhất làm khi chào hãng nào
_PRICE_KINDS = ("gói đã trúng", "giá", "mức giảm giá")


def _context(db: Database, project: str, company: str) -> tuple[str, dict[str, str], list[str]]:
    """(dữ liệu gửi LLM, {mã F: nội dung}, cảnh báo)."""
    warnings, lines = [], {}
    n = 0
    for f in facts.all_facts(db, project):
        if f["kind"] in _PRICE_KINDS:
            n += 1
            note = "" if f["verified"] else " (chưa kiểm chứng được)"
            lines[f"F{n}"] = f"Giá nhà thầu – {f['competitor']}: {f['content']}{note}"
    mine = hang.mine_of(db, project)
    compared = hang.overview(db, project, mine)
    for kind, key in (("mình hơn", "strengths"), ("mình yếu", "weaknesses")):
        for x in (x for res in compared for x in res[key]):
            n += 1
            lines[f"F{n}"] = f"So kỹ thuật, {kind} – {x['device_type']}: {x['text']} (nguồn: {x['basis']})"
    if not any(res["rivals"] for res in compared):
        warnings.append("Chưa có datasheet của hãng đối thủ nào: chưa so được kỹ thuật (tab Thiết bị & tiêu chuẩn, mục "
                        "Đối thủ, nút Tìm datasheet hãng đối thủ).")
    _, _, rows = match_report.matrix(db, project)
    said = {(r["code"], r["model"], r["result"]) for r in rows}      # biến thể cùng kết luận với model gốc: bỏ, đỡ tốn token
    known = [r for r in rows if r["result"] != "CHUA_RO" and (r["code"], r["base"], r["result"]) not in said]
    for r in known[:MAX_MATRIX_LINES]:
        n += 1
        why = f"; lý do: {r['reason'][:200]}" if r.get("reason") and r["result"] != "DAT" else ""
        lines[f"F{n}"] = f"Đối chiếu kỹ thuật: {r['model']} – {r['result_vi']} – yêu cầu '{r['requirement'][:300]}'{why}"
    if len(known) > MAX_MATRIX_LINES:
        warnings.append(f"Ma trận có {len(known)} dòng đã kết luận, chỉ gửi {MAX_MATRIX_LINES} dòng đầu.")
    if not known:
        warnings.append("Ma trận kỹ thuật chưa có dòng nào kết luận được (thiếu datasheet hoặc chưa đọc BCNCKT).")
    if company:
        n += 1
        if len(company) > COMPANY_CHARS:
            warnings.append(f"Hồ sơ năng lực dài {len(company):,} ký tự, chỉ gửi {COMPANY_CHARS:,} ký tự đầu.")
        lines[f"F{n}"] = "Hồ sơ năng lực VTD:\n" + company[:COMPANY_CHARS]
    else:
        warnings.append("Chưa có hồ sơ năng lực công ty (input/company/).")
    device_types = sorted({r["device_type"] for r in rows})
    text = (f"HÃNG MÌNH CHÀO: {mine or 'chưa chọn'}\nNHÓM ĐÒN: " + "; ".join(GROUPS) + "\nNHÓM YÊU CẦU: " + "; ".join(device_types)
            + "\nTIÊU CHUẨN ĐƯỢC VIỆN DẪN: " + "; ".join(d["doc_no"] for d in Registry(standards.REGISTRY_PATH).docs.values())
            + "\n\n=== SỰ KIỆN ===\n" + "\n".join(f"[{k}] {v}" for k, v in lines.items()))
    return text, lines, warnings


def vendors_meeting(db: Database, device_type: str, conditions: list[dict]) -> int:
    """Số công ty (hãng cùng tập đoàn tính một) có ít nhất một model trong kho đạt mọi điều kiện đề nghị."""
    models: dict[tuple, list] = {}
    for p in equipment.per_model(equipment.find(db)):
        if p["device_type"] == device_type and p["vendor"] and p["model"]:
            models.setdefault((p["vendor"], p["model"], p["version"]), []).append(p)
    ok = {vendors.company(k[0]) for k, params in models.items() if conditions and
          compare.combine("VÀ", [compare.check(c, params) for c in conditions]) in ("DAT", "CO_DIEU_KIEN")}
    return len(ok)


def _criterion(db: Database, c: dict, registry: Registry) -> dict:
    flags = []
    if not str(c.get("reason") or "").strip():
        flags.append("Thiếu lý do vận hành/an toàn")
    if not standards.registry_entry(registry, c.get("standard")):
        flags.append("Chưa rõ tiêu chuẩn viện dẫn (không có trong danh mục tiêu chuẩn)")
    n = vendors_meeting(db, c.get("device_type") or "", [x for x in c.get("conditions") or [] if isinstance(x, dict)])
    if n == 1:
        flags.append("CẢNH BÁO hạn chế cạnh tranh: chỉ một hãng trong kho đáp ứng – chuyển pháp chế xem, "
                     "không đưa vào phương án nào")
    elif n == 0:
        flags.append("Chưa xác định được hãng nào đáp ứng (kho thiếu datasheet) – chưa dùng")
    need = "; ".join(" ".join(str(x.get(k)) for k in ("param", "op", "value", "value_max", "unit") if x.get(k))
                     for x in c.get("conditions") or [] if isinstance(x, dict))
    return {"kind": "tieu_chi", "grp": "Góp ý, làm rõ HSMT", "competitor": "chung",
            "title": f"{c.get('title')} ({need})", "basis": [str(c.get("standard") or "")],
            "benefit": str(c.get("reason") or ""), "risk": "", "evidence_needed": "Datasheet của các hãng đáp ứng",
            "actions": "Đề nghị bổ sung đúng thủ tục và thời hạn làm rõ HSMT", "vendors": n,
            "usable": int(not flags), "flag": "; ".join(flags)}


def _prose(text, known: dict) -> str:
    """Bỏ mã sự kiện khỏi câu chữ cho người đọc; căn cứ đã có cột riêng."""
    code = "(?:" + "|".join(sorted(known, key=len, reverse=True)) + r")\b" if known else r"(?!)"
    text = re.sub(rf"\s*[(\[]\s*{code}(?:\s*[,;]\s*{code})*\s*[)\]]", "", str(text or ""))
    return re.sub(rf"\s*\b{code}", "", text).strip()


def run(db: Database, llm: LLMClient, project: str, *, company: str, system: str) -> list[str]:
    context, known, warnings = _context(db, project, company)
    data = llm.complete_json(context, system=system, max_tokens=16000)
    if not isinstance(data, dict):
        raise LLMError("LLM không trả về object JSON")
    rows = []
    for t in data.get("tactics") or []:
        if not isinstance(t, dict) or t.get("group") not in GROUPS or not t.get("title"):
            continue
        basis = [b for b in t.get("basis") or [] if b in known]
        rows.append({"kind": "don", "grp": t["group"], "competitor": t.get("competitor") or "chung",
                     "title": _prose(t["title"], known), "basis": basis, "vendors": None,
                     **{k: _prose(t.get(k), known) for k in ("benefit", "risk", "evidence_needed", "actions")},
                     "usable": int(bool(basis)), "flag": "" if basis else "Chưa có căn cứ – chưa đưa vào phương án"})
    registry = Registry(standards.REGISTRY_PATH)
    rows += [_criterion(db, c, registry) for c in data.get("criteria") or [] if isinstance(c, dict) and c.get("title")]
    why = {u.get("group"): u.get("why") for u in data.get("unused_groups") or [] if isinstance(u, dict)}
    for g in GROUPS:
        if not any(r["grp"] == g for r in rows):
            rows.append({"kind": "khong_dung", "grp": g, "competitor": "", "title": "Chưa dùng được", "basis": [],
                         "benefit": "", "risk": "", "evidence_needed": "", "actions": "", "vendors": None, "usable": 0,
                         "flag": _prose(why.get(g), known) or "Chưa đủ dữ liệu để đề xuất"})
    groups = [{**{k: _prose(x.get(k), known) for k in ("device_type", "stronger", "weaker", "competitor_gap")},
               "basis": [b for b in x.get("basis") or [] if b in known]}
              for x in data.get("groups") or [] if isinstance(x, dict) and x.get("device_type")]

    now = datetime.now().isoformat(timespec="seconds")
    with db._tx() as c:
        c.execute("DELETE FROM tactics WHERE project=?", (project,))
        for r in rows:
            c.execute("INSERT INTO tactics(project,kind,grp,competitor,title,basis,benefit,risk,evidence_needed,actions,"
                      "vendors,usable,flag,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (project, r["kind"], r["grp"], r["competitor"], r["title"],
                       json.dumps(r["basis"], ensure_ascii=False), r["benefit"], r["risk"], r["evidence_needed"],
                       r["actions"], r["vendors"], r["usable"], r["flag"], now))
        c.execute("INSERT OR REPLACE INTO b2_notes(project,facts,groups,warnings,created_at) VALUES (?,?,?,?,?)",
                  (project, json.dumps(known, ensure_ascii=False), json.dumps(groups, ensure_ascii=False),
                   json.dumps(warnings, ensure_ascii=False), now))
    hang.save_setting(db, project, _MADE_FOR, hang.mine_of(db, project))
    return warnings


def outdated(db: Database, project: str) -> str | None:
    """Phân tích đang lưu làm cho hãng khác hãng đang chọn: trả tên hãng đó; còn dùng được hoặc chưa phân tích thì None.
    Bản cũ chưa ghi hãng (hồi còn coi nhà thầu là đối thủ) cũng không dùng."""
    made = hang.setting(db, project, _MADE_FOR)
    if (made and made == hang.mine_of(db, project)) or not db.conn.execute("SELECT 1 FROM tactics WHERE project=?", (project,)).fetchone():
        return None
    return made or "hãng khác (bản cũ chưa ghi tên)"


def tactics(db: Database, project: str) -> list[dict]:
    if outdated(db, project):                 # điểm mạnh, yếu của hãng khác thì không đem dùng
        return []
    out = []
    for r in db.conn.execute("SELECT * FROM tactics WHERE project=? ORDER BY id", (project,)):
        d = dict(r)
        d["basis"] = json.loads(d["basis"])
        out.append(d)
    return out


def notes(db: Database, project: str) -> dict:
    """Sự kiện, nhận định theo nhóm yêu cầu và cảnh báo của lần phân tích gần nhất."""
    r = db.conn.execute("SELECT * FROM b2_notes WHERE project=?", (project,)).fetchone()
    if not r or outdated(db, project):
        return {"facts": {}, "groups": [], "warnings": []}
    return {k: json.loads(r[k]) for k in ("facts", "groups", "warnings")}
