"""Agent 2 – Đánh giá gói thầu & đề xuất chiến lược (chỉ đánh giá, không viết hồ sơ dự thầu)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from kaiwos.agents.base import AgentResult, load_prompt
from kaiwos.agents.extract import chunk_text, verify_evidence
from kaiwos.db import Database
from kaiwos.legal import LegalStore, Registry
from kaiwos.llm import LLMClient, LLMError
from kaiwos.pricing import describe
from kaiwos.readers import read_any
from kaiwos.writers import Col, Meta, SheetSpec, write_docx, write_xlsx

CATEGORIES = ["tư cách hợp lệ", "năng lực tài chính", "kinh nghiệm / hợp đồng tương tự", "nhân sự chủ chốt",
              "yêu cầu kỹ thuật", "tiến độ", "bảo đảm dự thầu / thực hiện", "phương pháp đánh giá", "khác"]
STATUSES = ["Đạt", "Chưa đạt", "Cần bổ sung"]
LEGAL_NOTE = "Nhận định tham khảo, cần bộ phận pháp chế/lãnh đạo xác nhận."
PROFILE_CHARS, STRATEGY_CHARS = 40000, 12000

_REQ_PROMPT = """Từ tài liệu dự án dưới đây ({source}), trích các YÊU CẦU liên quan đến việc dự thầu \
(tư cách, năng lực tài chính, kinh nghiệm, nhân sự, kỹ thuật, tiến độ, bảo đảm, phương pháp đánh giá). \
Trả JSON: {{"requirements": [{{"category": một trong {cats}, "requirement": "tóm tắt ngắn", \
"quote": "trích nguyên văn", "page": số trang hoặc null}}]}}. Không có thì trả {{"requirements": []}}.

--- TÀI LIỆU ---
{text}"""

_ASSESS_PROMPT = """Đánh giá từng yêu cầu dưới đây so với HỒ SƠ NĂNG LỰC của VTD và các đoạn trích pháp luật.
Với mỗi yêu cầu trả: {{"id": số, "status": "Đạt"|"Chưa đạt"|"Cần bổ sung", "evidence": "trích NGUYÊN VĂN từ hồ sơ \
năng lực (rỗng nếu không có)", "basis": ["L1",...] (chỉ mã đoạn trích đã cho, có thể rỗng), "legal_note": \
"nhận xét pháp lý ngắn, không nêu số điều từ trí nhớ", "restrictive": true|false (có dấu hiệu hạn chế cạnh tranh/bất \
thường cần kiến nghị làm rõ), "note": "ghi chú/hành động"}}.
Trả JSON {{"assessments": [...]}}.

=== HỒ SƠ NĂNG LỰC VTD ===
{profile}

=== ĐOẠN TRÍCH PHÁP LUẬT ===
{legal}

=== YÊU CẦU ===
{reqs}"""

_STRATEGY_PROMPT = """Dựa trên dữ liệu dưới đây (tóm tắt gói thầu, kết quả đánh giá yêu cầu, thống kê giá từ Agent 1, \
bất thường bảng kê), lập phần đánh giá và chiến lược. Trả JSON:
{{"summary": "tóm tắt gói thầu 4-6 câu (chỉ từ dữ liệu cho)",
 "risks": [{{"risk": str, "likelihood": "Thấp|Trung bình|Cao", "impact": "Thấp|Trung bình|Cao", "mitigation": str}}],
 "competitors": [{{"name": str, "basis": "căn cứ từ dữ liệu Agent 1"}}],
 "strategies": [{{"option": "Độc lập|Liên danh|Thầu phụ", "conditions": str, "pros": str, "cons": str,
   "price_approach": str, "legal_risk": str}}],
 "recommendation": str, "technical_differentiators": [str], "timeline": [str], "open_questions": [str],
 "todo": [str]}}
Không bịa đối thủ/giá: danh sách đối thủ chỉ lấy từ dữ liệu Agent 1; thiếu dữ liệu thì để trống và nêu trong open_questions.

{context}"""


@dataclass
class Requirement:
    id: int
    category: str
    requirement: str
    quote: str
    page: int | None
    source: str
    status: str = "Cần bổ sung"
    evidence: str = ""
    basis: list[str] = field(default_factory=list)       # trích dẫn đầy đủ (đã ánh xạ từ [Ln])
    legal_note: str = ""
    restrictive: bool = False
    note: str = ""
    quote_verified: bool = True


def load_text(paths: list[Path]) -> str:
    parts = []
    for p in paths:
        d = read_any(p)
        t = "\n\n".join(f"[trang {pg.number}]\n{pg.text}" for pg in d.pages if pg.text)
        for tb in d.tables:
            t += "\n" + "\n".join(" | ".join(r) for r in tb.rows)
        parts.append(f"##### {p.name}\n{t}")
    return "\n\n".join(parts)


def _page_of(chunk: str, quote: str) -> int | None:
    """Tìm số trang chứa đoạn trích trong chunk có dấu [trang N]."""
    i = chunk.lower().find(re.sub(r"\s+", " ", quote).strip().lower()[:60]) if quote else -1
    if i < 0:
        return None
    ms = list(re.finditer(r"\[trang (\d+)\]", chunk[:i]))
    return int(ms[-1].group(1)) if ms else None


def extract_requirements(llm: LLMClient, text: str, source: str, system: str,
                         max_chunks: int | None = None) -> list[Requirement]:
    reqs: list[Requirement] = []
    seen = set()
    for chunk in chunk_text(text)[:max_chunks]:
        data = llm.complete_json(_REQ_PROMPT.format(source=source, cats=CATEGORIES, text=chunk), system=system,
                                 max_tokens=6000)
        for r in (data or {}).get("requirements", []):
            key = re.sub(r"\W+", "", (r.get("requirement") or "").lower())[:80]
            if not key or key in seen:
                continue
            seen.add(key)
            v = verify_evidence({"evidence": r.get("quote", ""), "confidence": "Cao"}, text)
            cat = r.get("category") if r.get("category") in CATEGORIES else "khác"
            reqs.append(Requirement(id=len(reqs) + 1, category=cat, requirement=r.get("requirement", ""),
                                    quote=r.get("quote", ""), page=r.get("page") or _page_of(chunk, r.get("quote", "")),
                                    source=source, quote_verified=not v.get("_evidence_unverified")))
    return reqs


def gather_legal(store: LegalStore | None, registry: Registry, reqs: list[Requirement], k: int = 2):
    """Với mỗi yêu cầu lấy đoạn luật liên quan; trả (bảng [Ln] -> Hit+hiệu lực, map id yêu cầu -> các mã Ln)."""
    table: dict[str, dict] = {}
    by_req: dict[int, list[str]] = {}
    if store is None or store.count() == 0:
        return table, by_req
    index: dict[tuple, str] = {}
    for r in reqs:
        by_req[r.id] = []
        for h in store.search(f"{r.category}: {r.requirement}", k=k):
            key = (h.doc_no, h.article, h.clause, h.page)
            if key not in index:
                v = registry.check(h.doc_no)
                index[key] = f"L{len(index) + 1}"
                table[index[key]] = {"hit": h, "validity": v}
            by_req[r.id].append(index[key])
    return table, by_req


def _fmt_legal(table: dict) -> str:
    if not table:
        return "(Kho văn bản pháp luật chưa có dữ liệu – mọi căn cứ pháp lý phải ghi 'CẦN KIỂM TRA')"
    out = []
    for ln, e in table.items():
        h, v = e["hit"], e["validity"]
        flag = "" if v.citable else " [CHƯA XÁC MINH HIỆU LỰC – chỉ tham khảo]"
        out.append(f"[{ln}] {h.citation()}{flag}\n{h.text}")
    return "\n\n".join(out)


def assess_requirements(llm: LLMClient, reqs: list[Requirement], profile: str, table: dict, by_req: dict,
                        system: str, batch: int = 15) -> None:
    for i in range(0, len(reqs), batch):
        part = reqs[i:i + batch]
        rtxt = "\n".join(f"{r.id}. [{r.category}] {r.requirement} (trích: \"{r.quote[:200]}\"; gợi ý đoạn luật: "
                         f"{', '.join(by_req.get(r.id, [])) or 'không có'})" for r in part)
        try:
            data = llm.complete_json(_ASSESS_PROMPT.format(profile=profile[:PROFILE_CHARS], legal=_fmt_legal(table), reqs=rtxt),
                                     system=system, max_tokens=8000)
        except LLMError as e:
            if len(part) > 1:                       # chia nhỏ lô để chỉ mất phần hỏng, không mất cả lượt chạy
                assess_requirements(llm, part, profile, table, by_req, system, batch=(len(part) + 1) // 2)
            else:
                part[0].status, part[0].note = "Cần bổ sung", f"Chưa đánh giá được (lỗi LLM: {str(e)[:120]}). "
            continue
        by_id = {r.id: r for r in part}
        for a in (data or {}).get("assessments", []):
            r = by_id.get(a.get("id"))
            if not r:
                continue
            ev = verify_evidence({"evidence": a.get("evidence", ""), "confidence": "Cao"}, profile)
            status = a.get("status") if a.get("status") in STATUSES else "Cần bổ sung"
            r.evidence = a.get("evidence", "") if a.get("evidence") and not ev.get("_evidence_unverified") else ""
            if status in ("Đạt", "Chưa đạt") and not r.evidence:      # không có bằng chứng thật -> không kết luận
                status, r.note = "Cần bổ sung", "Không có bằng chứng nguyên văn trong hồ sơ năng lực. "
            r.status = status
            for ln in a.get("basis") or []:
                e = table.get(ln)
                if e:
                    suffix = "" if e["validity"].citable else " [chưa xác minh hiệu lực – tham khảo]"
                    r.basis.append(e["hit"].citation() + suffix)
            r.legal_note = a.get("legal_note", "")
            r.restrictive = bool(a.get("restrictive"))
            r.note += a.get("note", "") or ""


def price_context(db: Database, project: str, years: int, as_of: date) -> str:
    tn = db.tenders(project, years=years, as_of=as_of)
    if not tn:
        return "Agent 1: CHƯA CÓ dữ liệu gói thầu tham chiếu."
    disc = [t["discount_pct"] for t in tn if t["discount_pct"] is not None and t["comparable"]]
    rows = [f"- {t['package_name']} | {t.get('airport') or '?'} | giá gói {t['package_price']} | trúng {t['award_price']}"
            f" | {t.get('winner') or '?'} | {t.get('equipment_brand') or '?'} | nguồn #{t['source_id']} | tin cậy {t['confidence']}"
            for t in tn[:40]]
    return (f"Agent 1: {len(tn)} gói; giảm giá {describe(disc)}\n" + "\n".join(rows))


def write_a2(out_dir: Path, project: str, prompt_version: str, reqs: list[Requirement], strat: dict, legal_table: dict,
             price_ctx: str, boq_anoms: list[str]) -> list[Path]:
    meta = Meta(project=project, prompt_version=prompt_version)
    s = strat or {}
    laws = {}
    for e in legal_table.values():
        laws[e["hit"].doc_no] = e["validity"]
    reg = Registry()
    for d in reg.docs.values():
        laws.setdefault(d["doc_no"], reg.check(d["doc_no"]))
    status_n = {k: sum(r.status == k for r in reqs) for k in STATUSES}
    blocks = [
        ("h", 1, "1. Tóm tắt gói thầu"), ("p", s.get("summary") or "Chưa đủ dữ liệu để tóm tắt."),
        ("h", 1, "2. Căn cứ pháp lý áp dụng và tình trạng hiệu lực"),
        ("p", f"{LEGAL_NOTE} Chỉ văn bản có ngày kiểm tra hiệu lực mới được coi là căn cứ."),
        ("table", ["Văn bản", "Tình trạng", "Có thể dùng làm căn cứ"],
         [[no, v.message, "Có" if v.citable else "Không (tham khảo)"] for no, v in laws.items()]),
        ("h", 1, "3. Checklist tư cách hợp lệ và năng lực"),
        ("p", f"Tổng {len(reqs)} yêu cầu: Đạt {status_n['Đạt']}, Chưa đạt {status_n['Chưa đạt']}, "
              f"Cần bổ sung {status_n['Cần bổ sung']}. Chi tiết trong A2_Checklist_tuan_thu.xlsx."),
        ("table", ["#", "Nhóm", "Yêu cầu", "Mức đáp ứng"],
         [[r.id, r.category, r.requirement, r.status] for r in reqs if r.category != "yêu cầu kỹ thuật"] or [["", "", "(chưa có)", ""]]),
        ("h", 1, "4. Đánh giá yêu cầu kỹ thuật so với khả năng VTD/liên danh"),
        ("table", ["#", "Yêu cầu", "Mức đáp ứng", "Ghi chú"],
         [[r.id, r.requirement, r.status, r.note] for r in reqs if r.category == "yêu cầu kỹ thuật"] or [["", "(chưa có)", "", ""]]),
    ]
    flagged = [r for r in reqs if r.restrictive]
    if flagged or boq_anoms:
        blocks.append(("p", "Điểm cần kiến nghị làm rõ (dấu hiệu hạn chế cạnh tranh hoặc bất thường, nhận định tham khảo):"))
        blocks.append(("ul", [f"Yêu cầu #{r.id}: {r.requirement} — {r.legal_note}" for r in flagged] +
                       [f"Bảng kê: {a}" for a in boq_anoms[:15]]))
    blocks += [
        ("h", 1, "5. Ma trận rủi ro"),
        ("table", ["Rủi ro", "Khả năng", "Mức độ", "Biện pháp"],
         [[x.get("risk"), x.get("likelihood"), x.get("impact"), x.get("mitigation")] for x in s.get("risks", [])] or [["(chưa có)", "", "", ""]]),
        ("h", 1, "6. Nhà thầu từng trúng gói tương tự (so về giá)"),
        ("p", "Chỉ liệt kê nhà thầu có căn cứ từ dữ liệu Agent 1. So kỹ thuật với hãng sản xuất: xem So_sanh_doi_thu.xlsx."),
        ("table", ["Nhà thầu", "Căn cứ"], [[x.get("name"), x.get("basis")] for x in s.get("competitors", [])] or [["(chưa có dữ liệu)", price_ctx[:120]]]),
        ("h", 1, "7. Đề xuất chiến lược"),
        ("table", ["Phương án", "Điều kiện", "Ưu điểm", "Nhược điểm", "Hướng giá", "Rủi ro pháp lý"],
         [[x.get("option"), x.get("conditions"), x.get("pros"), x.get("cons"), x.get("price_approach"), x.get("legal_risk")]
          for x in s.get("strategies", [])] or [["(chưa có)", "", "", "", "", ""]]),
        ("p", f"Khuyến nghị: {s.get('recommendation') or 'chưa đủ dữ liệu'}"),
        ("p", "Điểm khác biệt kỹ thuật đề xuất:"), ("ul", s.get("technical_differentiators") or ["(chưa có)"]),
        ("p", "Lịch trình:"), ("ul", s.get("timeline") or ["(chưa có)"]),
        ("h", 1, "8. Việc cần làm"),
        ("table", ["Việc cần làm", "Người chịu trách nhiệm", "Hạn"], [[t, "", ""] for t in (s.get("todo") or ["(chưa có)"])]),
        ("p", "Câu hỏi mở:"), ("ul", s.get("open_questions") or ["(không)"]),
        ("p", LEGAL_NOTE),
    ]
    docx_p = write_docx(out_dir / "A2_Danh_gia_va_chien_luoc.docx", f"Đánh giá gói thầu và đề xuất chiến lược – {project}", meta, blocks)
    cols = [Col("#", "id", "int", 5), Col("Nhóm", "category", width=22), Col("Yêu cầu", "requirement", width=50),
            Col("Căn cứ (văn bản – điều – khoản)", "basis", width=45), Col("Trạng thái", "status", width=14),
            Col("Bằng chứng", "evidence", width=50), Col("Ghi chú", "note", width=45),
            Col("Nguồn yêu cầu (trích dẫn)", "quote", width=50), Col("Trang", "page", "int", 7),
            Col("Nhận định pháp lý (tham khảo)", "legal_note", width=45)]
    rows = [{"id": r.id, "category": r.category, "requirement": r.requirement,
             "basis": "; ".join(r.basis) or "CẦN KIỂM TRA", "status": r.status, "evidence": r.evidence,
             "note": (r.note + ("" if r.quote_verified else " [trích dẫn chưa khớp nguyên văn]") +
                      (" [Dấu hiệu hạn chế cạnh tranh – cân nhắc kiến nghị]" if r.restrictive else "")).strip(),
             "quote": r.quote, "page": r.page, "legal_note": r.legal_note or LEGAL_NOTE} for r in reqs]
    xlsx_p = write_xlsx(out_dir / "A2_Checklist_tuan_thu.xlsx",
                        [SheetSpec("Checklist", cols, rows, title="Checklist tuân thủ",
                                   note="Mức đáp ứng 'Đạt/Chưa đạt' chỉ khi có bằng chứng nguyên văn trong hồ sơ năng lực.")], meta)
    return [docx_p, xlsx_p]


class Agent2:
    name = "agent2"

    def __init__(self, db: Database, llm: LLMClient, settings: dict, store: LegalStore | None = None,
                 registry: Registry | None = None):
        self.db, self.llm, self.settings = db, llm, settings
        self.store, self.registry = store, registry or Registry()
        self.system_prompt, self.prompt_version = load_prompt("agent2_chien_luoc")

    def run(self, project: str, *, project_files: list[Path], company_files: list[Path],
            boq_anomalies: list[str] | None = None, output_root: str | Path = "output",
            as_of: date | None = None) -> AgentResult:
        as_of = as_of or date.today()
        years = self.settings.get("search", {}).get("lookback_years", 3)
        sid = self.db.start_session(project, self.name, self.prompt_version)
        res = AgentResult(agent=self.name, session_id=sid)
        text = load_text(project_files)
        profile = load_text(company_files) if company_files else ""
        if not profile:
            res.warnings.append("Chưa có hồ sơ năng lực công ty (input/company/): mọi yêu cầu để 'Cần bổ sung'.")
        if self.store is None or self.store.count() == 0:
            res.warnings.append("Kho văn bản pháp luật trống (input/legal/): căn cứ pháp lý ghi 'CẦN KIỂM TRA'.")
        if len(profile) > PROFILE_CHARS:
            res.warnings.append(f"Hồ sơ năng lực dài {len(profile):,} ký tự: khi đánh giá chỉ xem {PROFILE_CHARS:,} "
                                "ký tự đầu, phần sau chưa được xét.")
        if len(text) > STRATEGY_CHARS:
            res.warnings.append(f"Phần chiến lược chỉ xem {STRATEGY_CHARS:,}/{len(text):,} ký tự đầu của tài liệu dự án "
                                "(yêu cầu thì được trích từ toàn bộ tài liệu).")
        reqs = extract_requirements(self.llm, text, ", ".join(p.name for p in project_files), self.system_prompt)
        table, by_req = gather_legal(self.store, self.registry, reqs)
        if reqs and profile:
            assess_requirements(self.llm, reqs, profile, table, by_req, self.system_prompt)
        pctx = price_context(self.db, project, years, as_of)
        if pctx.startswith("Agent 1: CHƯA"):
            res.warnings.append("Chưa có kết quả Agent 1: phần giá/đối thủ để trống.")
        ctx = (f"=== TÀI LIỆU DỰ ÁN (trích) ===\n{text[:STRATEGY_CHARS]}\n\n=== ĐÁNH GIÁ YÊU CẦU ===\n" +
               "\n".join(f"{r.id}. [{r.category}] {r.requirement} -> {r.status}" for r in reqs) +
               f"\n\n=== AGENT 1 ===\n{pctx}\n\n=== BẤT THƯỜNG BẢNG KÊ ===\n" + "\n".join((boq_anomalies or [])[:30]))
        strat = self.llm.complete_json(_STRATEGY_PROMPT.format(context=ctx), system=self.system_prompt, max_tokens=8000)
        out = Path(output_root) / f"{datetime.now():%Y-%m-%d_%H%M}_{self.name}"
        res.files = write_a2(out, project, self.prompt_version, reqs, strat if isinstance(strat, dict) else {},
                             table, pctx, boq_anomalies or [])
        done = f"{len(reqs)} yêu cầu, {sum(r.status == 'Đạt' for r in reqs)} đạt, {len(table)} đoạn luật tham chiếu"
        self.db.end_session(sid, done=done, open_items="; ".join(res.warnings))
        res.output_dir, res.summary = out, done
        res.data = {"strategy": strat if isinstance(strat, dict) else {}, "requirements": reqs}
        return res
