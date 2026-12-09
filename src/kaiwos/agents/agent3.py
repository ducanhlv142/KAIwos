"""Agent 3 – Bản chào đa phương án. Giá do công thức Excel tính từ dữ liệu Agent 1; LLM chỉ viết nhận định."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from openpyxl.utils import get_column_letter

from kaiwos.agents.base import AgentResult, load_prompt
from kaiwos.llm import LLMClient
from kaiwos.writers import Col, Formula, Meta, SheetSpec, first_data_row, write_docx, write_xlsx

# (mã, tên, khoá giá tham chiếu, hệ số mặc định)
OPTIONS = [("tiet_kiem", "Phương án tiết kiệm", "ref_min", 1.0),
           ("can_bang", "Phương án cân bằng", "ref_price", 1.0),
           ("ky_thuat_cao", "Phương án kỹ thuật cao", "ref_max", 1.0)]

_PROMPT = """Viết phần nhận định cho 3 phương án chào giá dưới đây. Trả JSON:
{{"options": [{{"code": "tiet_kiem"|"can_bang"|"ky_thuat_cao", "configuration": "mô tả cấu hình thiết bị đề xuất \
(định tính, cần xác nhận kỹ thuật/báo giá hãng)", "pros": [str], "cons": [str], "evaluation_risk": [str]}}],
 "recommendation": str, "open_questions": [str]}}

=== SỐ LIỆU DO HỆ THỐNG TÍNH (không được sửa) ===
{numbers}

=== KẾT QUẢ AGENT 2 (nếu có) ===
{a2}

=== THỐNG KÊ AGENT 1 ===
{a1}"""


def _priced(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("qty") is not None and r.get("unit")]


def compute_totals(rows: list[dict], factors: dict[str, float]) -> dict:
    """Tính ở phía Python để kiểm chứng công thức Excel và để docx dùng cùng số."""
    out = {}
    for code, _, key, _f in OPTIONS:
        total, missing = 0.0, 0
        for r in _priced(rows):
            ref = r.get(key)
            if ref is None:
                missing += 1
            else:
                total += r["qty"] * ref * factors[code]
        out[code] = {"total": total, "missing": missing}
    return out


def build_workbook(out_dir: Path, project: str, prompt_version: str, rows: list[dict], budget: float | None,
                   narrative: dict, factors: dict[str, float]) -> Path:
    meta = Meta(project=project, prompt_version=prompt_version)
    # --- Tham_so: ô người dùng sửa được (giá gói thầu, hệ số từng phương án) ---
    params = SheetSpec(
        "Tham_so", [Col("Tham số", "k", width=46), Col("Giá trị", "v", "num", 22), Col("Ghi chú", "n", width=70)],
        [{"k": "Giá gói thầu (VNĐ) – nhập khi có HSMT", "v": budget,
          "n": "Để trống nếu chưa có; các cột chênh lệch sẽ để trống"}]
        + [{"k": f"Hệ số điều chỉnh – {name}", "v": factors[code],
            "n": "Nhân vào đơn giá tham chiếu (1,00 = đúng tham chiếu). Sửa được."} for code, name, _, _ in OPTIONS],
        title="Tham số bản chào")
    p0 = first_data_row(params)
    budget_ref = f"Tham_so!$B${p0}"
    factor_ref = {code: f"Tham_so!$B${p0 + 1 + i}" for i, (code, _, _, _) in enumerate(OPTIONS)}

    # --- Chi_tiet: dòng bảng kê, 3 đơn giá tham chiếu, 3 thành tiền bằng công thức ---
    price_cols = [Col("Đơn giá tham chiếu thấp (tiết kiệm)", "ref_min", "vnd", 18),
                  Col("Đơn giá tham chiếu trung vị (cân bằng)", "ref_price", "vnd", 18),
                  Col("Đơn giá tham chiếu cao (kỹ thuật cao)", "ref_max", "vnd", 18)]
    amt_cols = [Col(f"Thành tiền – {name}", f"amt_{code}", "vnd", 20,
                    formula='=IF(AND(ISNUMBER({qty}),ISNUMBER({%s})),{qty}*{%s}*%s,"")' % (key_, key_, factor_ref[code]))
                for code, name, key_, _ in OPTIONS]
    detail_cols = ([Col("Sân bay", "airport", width=14), Col("STT", "stt", width=7), Col("Hạng mục", "item", width=58),
                    Col("ĐVT", "unit", width=8), Col("Khối lượng", "qty", "num", 11)]
                   + price_cols + amt_cols + [Col("Ghi chú", "note", width=40)])
    drows = []
    for r in _priced(rows):
        note = "Cần báo giá hãng" if r.get("ref_price") is None else (
            f"Chỉ {r['ref_n']} mẫu tham chiếu – ba mức giá có thể trùng nhau" if (r.get("ref_n") or 0) < 3 else "")
        drows.append({**r, "note": note})
    detail = SheetSpec("Chi_tiet", detail_cols, drows, title="Chi tiết theo bảng kê (đơn giá lấy từ Agent 1)",
                       note="Không có dòng tổng riêng ở sheet này; tổng nằm ở sheet So_sanh.")
    col = {c.key: get_column_letter(i) for i, c in enumerate(detail_cols, 1)}

    # --- So_sanh: tổng, chênh lệch so với giá gói thầu, số hạng mục chưa có giá (đều là công thức) ---
    cmp_cols = [Col("Phương án", "name", width=30), Col("Tổng giá (VNĐ)", "total", "vnd", 22),
                Col("Chênh lệch so với giá gói thầu (VNĐ)", "diff", "vnd", 26,
                    formula='=IF(ISNUMBER(%s),{total}-%s,"")' % (budget_ref, budget_ref)),
                Col("Chênh lệch (%)", "pct", "pct", 16,
                    formula='=IF(AND(ISNUMBER(%s),%s>0),({total}-%s)/%s,"")' % ((budget_ref,) * 4)),
                Col("Số hạng mục chưa có đơn giá", "missing", "int", 20)]
    crow = []
    for code, name, key_, _ in OPTIONS:
        a, k, q = col[f"amt_{code}"], col[key_], col["qty"]
        crow.append({"name": name, "total": Formula(f"=SUM(Chi_tiet!{a}:{a})"),
                     "missing": Formula(f'=COUNTIFS(Chi_tiet!{q}:{q},">0",Chi_tiet!{k}:{k},"")')})
    cmp_ = SheetSpec("So_sanh", cmp_cols, crow, title="So sánh các phương án",
                     note="Tổng giá tính bằng công thức từ sheet Chi_tiet; chênh lệch cần nhập giá gói thầu ở sheet Tham_so.")

    nar = {o.get("code"): o for o in (narrative or {}).get("options", [])}

    def txt(code, key):
        v = nar.get(code, {}).get(key)
        return chr(10).join(f"- {x}" for x in v) if isinstance(v, list) else (v or "Chưa có nhận định")

    qual = SheetSpec("Nhan_dinh", [Col("Phương án", "name", width=26), Col("Cấu hình thiết bị (đề xuất, cần xác nhận)", "cfg", width=55),
                                   Col("Ưu điểm", "pros", width=45), Col("Nhược điểm", "cons", width=45),
                                   Col("Rủi ro khi chấm thầu", "risk", width=50)],
                     [{"name": n, "cfg": txt(c, "configuration"), "pros": txt(c, "pros"), "cons": txt(c, "cons"),
                       "risk": txt(c, "evaluation_risk")} for c, n, _, _ in OPTIONS],
                     title="Nhận định định tính (do AI soạn, cần rà soát)")
    return write_xlsx(out_dir / "A3_Ban_chao_da_phuong_an.xlsx", [cmp_, detail, qual, params], meta)


def build_docx(out_dir: Path, project: str, prompt_version: str, totals: dict, budget: float | None, narrative: dict,
               rows: list[dict], warnings: list[str]) -> Path:
    meta = Meta(project=project, prompt_version=prompt_version)
    nar = {o.get("code"): o for o in (narrative or {}).get("options", [])}
    money = lambda v: f"{v:,.0f}".replace(",", ".") + " ₫"
    blocks = [("h", 1, "1. So sánh tổng quan"),
              ("p", "Tổng giá của từng phương án được tính bằng công thức trong file A3_Ban_chao_da_phuong_an.xlsx từ đơn giá tham chiếu của Agent 1 "
                    "(thấp, trung vị, cao). Con số dưới đây trùng với file Excel tại thời điểm xuất."),
              ("table", ["Phương án", "Tổng giá", "Chênh lệch so với giá gói thầu", "Hạng mục chưa có đơn giá"],
               [[n, money(totals[c]["total"]),
                 (money(totals[c]["total"] - budget) + f" ({(totals[c]['total'] - budget) / budget:+.1%})") if budget else "Chưa có giá gói thầu",
                 totals[c]["missing"]] for c, n, _, _ in OPTIONS])]
    if warnings:
        blocks += [("p", "Lưu ý về dữ liệu:"), ("ul", warnings)]
    for i, (c, n, _, _) in enumerate(OPTIONS, 2):
        o = nar.get(c, {})
        blocks += [("h", 1, f"{i}. {n}"), ("p", f"Cấu hình thiết bị (đề xuất định tính, cần xác nhận kỹ thuật/báo giá hãng): {o.get('configuration') or 'chưa có'}"),
                   ("p", "Ưu điểm:"), ("ul", o.get("pros") or ["(chưa có)"]), ("p", "Nhược điểm:"), ("ul", o.get("cons") or ["(chưa có)"]),
                   ("p", "Rủi ro khi chấm thầu:"), ("ul", o.get("evaluation_risk") or ["(chưa có)"])]
    blocks += [("h", 1, "5. Khuyến nghị và câu hỏi mở"), ("p", (narrative or {}).get("recommendation") or "Chưa đủ dữ liệu để khuyến nghị."),
               ("ul", (narrative or {}).get("open_questions") or ["(không)"])]
    return write_docx(out_dir / "A3_Ban_chao_da_phuong_an.docx", f"Bản chào đa phương án – {project}", meta, blocks)


class Agent3:
    name = "agent3"

    def __init__(self, llm: LLMClient, settings: dict | None = None):
        self.llm, self.settings = llm, settings or {}
        self.system_prompt, self.prompt_version = load_prompt("agent3_ban_chao")

    def run(self, project: str, *, tables: dict, a2_data: dict | None = None, budget: float | None = None,
            factors: dict[str, float] | None = None, output_root: str | Path = "output") -> AgentResult:
        res = AgentResult(agent=self.name)
        rows = [r for r in tables.get("C", [])]
        factors = {**{c: f for c, _, _, f in OPTIONS}, **(factors or {})}
        if not _priced(rows):
            raise ValueError("Chưa có bảng kê khối lượng (Bảng C trống): chạy Agent 1 với --boq trước")
        totals = compute_totals(rows, factors)
        n_missing = totals["can_bang"]["missing"]
        with_ref = [r for r in _priced(rows) if r.get("ref_price") is not None]
        if not with_ref:
            res.warnings.append("Chưa có đơn giá tham chiếu cho hạng mục nào (Bảng B trống): tổng giá = 0, cần báo giá hãng/nạp dữ liệu cho Agent 1.")
        elif sum(1 for r in with_ref if (r.get("ref_n") or 0) >= 3) < len(with_ref) / 2:
            res.warnings.append("Phần lớn đơn giá tham chiếu chỉ có dưới 3 mẫu: ba phương án có thể gần như trùng giá, độ tin cậy thấp.")
        if n_missing:
            res.warnings.append(f"{n_missing} hạng mục chưa có đơn giá tham chiếu – chưa tính vào tổng (cần báo giá hãng).")
        if budget is None:
            res.warnings.append("Chưa có giá gói thầu: cột chênh lệch để trống (nhập ở sheet Tham_so khi có HSMT).")
        strat = (a2_data or {}).get("strategy") or {}
        a2_txt = (f"Khuyến nghị: {strat.get('recommendation')}\nRủi ro: " + "; ".join(x.get('risk', '') for x in strat.get('risks', []))
                  if strat else "Chưa có kết quả Agent 2.")
        numbers = "\n".join(f"- {n}: tổng {totals[c]['total']:,.0f} VNĐ; {totals[c]['missing']} hạng mục chưa có giá; hệ số {factors[c]}"
                            for c, n, _, _ in OPTIONS) + f"\n- Giá gói thầu: {budget if budget else 'chưa có'}"
        a1_txt = f"{len(with_ref)}/{len(_priced(rows))} hạng mục có đơn giá tham chiếu; " + \
                 "; ".join(f"{r['item'][:50]}: min {r.get('ref_min')}, trung vị {r.get('ref_price')}, max {r.get('ref_max')} ({r.get('ref_n')} mẫu)"
                           for r in with_ref[:25])
        narrative = self.llm.complete_json(_PROMPT.format(numbers=numbers, a2=a2_txt, a1=a1_txt), system=self.system_prompt, max_tokens=6000)
        if not isinstance(narrative, dict):
            narrative = {}
        out = Path(output_root) / f"{datetime.now():%Y-%m-%d_%H%M}_{self.name}"
        x = build_workbook(out, project, self.prompt_version, rows, budget, narrative, factors)
        d = build_docx(out, project, self.prompt_version, totals, budget, narrative, rows, res.warnings)
        res.files, res.output_dir = [x, d], out
        res.summary = "; ".join(f"{n}: {totals[c]['total']:,.0f} ₫" for c, n, _, _ in OPTIONS)
        res.data = {"totals": totals}
        return res
