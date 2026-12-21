"""Bảng tính chi phí và lãi theo đúng mẫu của VTD (sheet Cal và P&L): tính trên web, xuất vào chính file mẫu.

calc() lặp lại công thức của mẫu để xem ngay; export() chỉ điền số nhập và công thức vào bản sao file mẫu,
nên định dạng giữ nguyên và Excel tự tính lại ra cùng kết quả.
"""
from __future__ import annotations

import io
import math
import re
import unicodedata
from copy import copy
from datetime import date, datetime
from pathlib import Path

import openpyxl

# ô thông tin chung trên sheet P&L
HEADER = {"company": ("B4", "Công ty"), "dept": ("B5", "Phòng"), "seller": ("B6", "Người bán hàng"),
          "city": ("B7", "Tỉnh, thành phố"), "supplier": ("B8", "Nhà cung cấp"), "kind": ("B9", "Loại hợp đồng"),
          "group": ("B10", "Nhóm sản phẩm"), "project_name": ("H4", "Tên dự án trên bảng"),
          "customer": ("H5", "Khách hàng")}
# (khoá, nhãn, mặc định) – tỷ lệ tính theo phần trăm trên giá chào hoặc tiền hàng
RATES = [("fee", "Phí tài chính", 0.02), ("markup", "Hệ số markup", 0.5), ("intl", "Vận chuyển quốc tế", 0.05),
         ("dom", "Vận chuyển nội địa (phân bổ vào giá)", 0.015),
         ("tt", "Chi phí TTHĐ", 0.005), ("survey", "Khảo sát vị trí lắp đặt", 0.005),
         ("supervise", "Giám sát lắp đặt", 0.005), ("accept", "Nghiệm thu hoàn thành", 0.005),
         ("settle", "Thanh quyết toán", 0.01), ("air", "Vận chuyển hàng không", 0.05),
         ("inland", "Vận chuyển nội địa (trong P&L)", 0.01), ("handling", "Chi phí giao nhận", 0.005),
         ("bank", "Phí bảo lãnh ngân hàng", 0.01), ("perf", "Giá trị bảo lãnh thực hiện HĐ", 0.03),
         ("advance", "Giá trị bảo lãnh tạm ứng", 0.15), ("warranty", "Giá trị bảo lãnh bảo hành", 0.05),
         ("loan", "Lãi vay ngân hàng (năm)", 0.08), ("sales", "Chi phí bán hàng", 0.15), ("cit", "Thuế TNDN", 0.2),
         ("bonus", "Thưởng người bán hàng", 0.1)]
NUMBERS = [("rate", "Tỷ giá USD/VNĐ", 26250.0), ("install", "Thuê tháo dỡ, lắp đặt (VNĐ)", 0.0),
           ("bid", "Giá trị bảo đảm dự thầu (VNĐ)", 0.0), ("estimate", "Giá dự toán gồm thuế (VNĐ)", 0.0),
           ("loan_months", "Số tháng vay", 3.0), ("loan_div", "Lãi vay chia cho", 5.0),
           ("acc_div", "Thưởng kế toán = thưởng bán hàng chia cho", 5.0)]
_COLS = 19                                  # cột A..S của sheet Cal
_FIRST, _LAST_SLOT, _SUM = 4, 28, 30        # dòng hàng đầu, dòng hàng cuối, dòng tổng của mẫu


def _norm(v) -> str:
    return " ".join(unicodedata.normalize("NFC", str(v or "")).lower().split())


def _numbers(formula) -> list[float]:
    """Các hằng số trong công thức (bỏ địa chỉ ô); '8%' -> 0.08."""
    if isinstance(formula, (int, float)):
        return [float(formula)]
    bare = re.sub(r"\$?[A-Z]+\$?\d+", "", str(formula or ""))
    return [float(n) / (100 if p else 1) for n, p in re.findall(r"(\d+(?:\.\d+)?)(%?)", bare)]


def check(wb) -> None:
    """Đúng mẫu mới dùng: sai mẫu mà vẫn điền theo địa chỉ ô thì ra số sai."""
    ok = {"Cal", "P&L"} <= set(wb.sheetnames)
    if ok:
        cal, pl = wb["Cal"], wb["P&L"]
        ok = ("exw" in _norm(cal["J2"].value) and "tthđ" in _norm(pl["B29"].value)
              and "bảo lãnh dự thầu" in _norm(pl["B42"].value) and "bán hàng" in _norm(pl["A48"].value)
              and "tndn" in _norm(pl["B52"].value))
    if not ok:
        raise ValueError("File không đúng mẫu bảng tính lãi của VTD (cần sheet Cal và P&L cùng bố cục file BTL)")


def empty_state() -> dict:
    st = {k: d for k, _, d in RATES + NUMBERS}
    st.update({k: "" for k in HEADER}, start=date.today().isoformat(), items=[])
    return st


def load(template: Path, with_contract: bool = False) -> dict:
    """Tỷ lệ lấy từ file mẫu. with_contract: lấy cả hạng mục và số riêng của hợp đồng trong file."""
    wb = openpyxl.load_workbook(template, keep_links=False)
    check(wb)
    cal, pl = wb["Cal"], wb["P&L"]
    st = empty_state()

    def put(key: str, value, pos: int = 0) -> None:
        nums = _numbers(value)
        if len(nums) > pos:
            st[key] = nums[pos]

    put("rate", cal["Q1"].value), put("fee", cal["N3"].value), put("markup", cal["P3"].value)
    for row in range(_FIRST, cal.max_row + 1):
        label = _norm(cal.cell(row, 4).value)
        if label == "vận chuyển qt":
            put("intl", cal.cell(row, 8).value)
        elif label == "vận chuyển nội địa":
            put("dom", cal.cell(row, 8).value)
    for key, cell in (("tt", "A29"), ("survey", "A30"), ("supervise", "A32"), ("accept", "A33"), ("settle", "A34"),
                      ("air", "A37"), ("inland", "D38"), ("handling", "A39"), ("sales", "J49"), ("cit", "H52"),
                      ("bonus", "H53")):
        put(key, pl[cell].value)
    put("bank", pl["D42"].value, 1), put("perf", pl["D43"].value, 2), put("advance", pl["D44"].value, 2)
    put("warranty", pl["D45"].value, 1), put("loan", pl["D47"].value), put("loan_months", pl["D47"].value, 1)
    put("loan_div", pl["D47"].value, 3), put("acc_div", pl["H54"].value)
    if not with_contract:
        return st

    put("install", pl["E31"].value), put("bid", pl["D42"].value), put("estimate", pl["F72"].value)
    for key, (cell, _) in HEADER.items():
        st[key] = str(pl[cell].value or "")
    if isinstance(pl["H9"].value, datetime):
        st["start"] = pl["H9"].value.date().isoformat()
    imported, service = set(), False
    for row in cal.iter_rows(min_row=_FIRST):
        ref = str(row[10].value or "")
        if _norm(row[9].value) == "thiết bị nhập ngoại":
            imported = {int(n) for n in re.findall(r"K(\d+)", ref)}
    for r in range(_FIRST, cal.max_row + 1):
        desc, j = str(cal.cell(r, 2).value or "").strip(), cal.cell(r, 10).value
        if _norm(cal.cell(r, 10).value) == "thiết bị nhập ngoại":
            break
        if j is None:
            service = service or "dịch vụ" in _norm(desc)
            continue
        if not desc:
            continue
        vnd = re.fullmatch(r"=(\d+(?:\.\d+)?)(/\$?Q\$?1)?", str(j))
        item = {"desc": desc, "model": str(cal.cell(r, 3).value or "").strip(),
                "brand": str(cal.cell(r, 4).value or "").strip(), "year": cal.cell(r, 5).value,
                "origin": str(cal.cell(r, 6).value or "").strip(), "maker": str(cal.cell(r, 7).value or "").strip(),
                "unit": str(cal.cell(r, 8).value or "").strip(), "qty": float(cal.cell(r, 9).value or 0),
                "usd": None, "vnd": None, "imported": r in imported, "service": service}
        if vnd and vnd.group(2):
            item["vnd"] = float(vnd.group(1))
        else:
            item["usd"] = (_numbers(j) or [None])[0]
        st["items"].append(item)
    return st


# ---------- tính (cùng công thức với mẫu) ----------
def _exw(item: dict, rate: float) -> float:
    if item.get("vnd"):
        return item["vnd"] / rate
    return float(item.get("usd") or 0)


def calc(st: dict) -> dict:
    rate = st["rate"]
    if not 0 <= st["markup"] < 1 or rate <= 0:
        raise ValueError("Hệ số markup phải nhỏ hơn 100% và tỷ giá phải lớn hơn 0")
    goods = [x for x in st["items"] if not x.get("service")]
    k30 = sum(_exw(x, rate) * (x.get("qty") or 0) for x in goods if x.get("imported"))
    k32 = sum(_exw(x, rate) * (x.get("qty") or 0) for x in goods)
    k31 = k32 - k30
    factor = (k30 * st["intl"] + k32 * st["dom"]) / k30 if k30 > 0 else st["dom"]
    rows, o30, price = [], 0.0, 0.0
    for x in st["items"]:
        exw, qty = _exw(x, rate), x.get("qty") or 0
        if x.get("service"):
            unit = exw * rate
        else:
            cif = exw * (1 + factor)
            o30 += cif * st["fee"] * qty
            unit = math.ceil(round((cif + cif * st["fee"]) / (1 - st["markup"]) * rate / 1000, 6)) * 1000.0
        rows.append({"unit_price": unit, "amount": unit * qty, "has_price": exw > 0})
        price += unit * qty

    h15, h17, bank = k30 * rate, k31 * rate, st["bank"]
    cost = [("Thiết bị nhập khẩu", h15), ("Hàng hóa mua trong nước", h17),
            ("Chi phí TTHĐ", st["tt"] * price), ("Khảo sát vị trí lắp đặt", st["survey"] * price),
            ("Thuê tháo dỡ và lắp đặt", st["install"]), ("Giám sát lắp đặt", st["supervise"] * price),
            ("Nghiệm thu hoàn thành", st["accept"] * price), ("Thanh quyết toán", st["settle"] * price),
            ("Vận chuyển hàng không", st["air"] * k30 * rate),
            ("Vận chuyển nội địa", (k30 + k31) * st["inland"] * rate),
            ("Chi phí giao nhận", k30 * st["handling"] * rate), ("Bảo lãnh dự thầu", st["bid"] * bank),
            ("Bảo lãnh thực hiện HĐ", price * 1.1 * bank * st["perf"]),
            ("Bảo lãnh tạm ứng", price * 1.1 * bank * st["advance"]),
            ("Bảo lãnh bảo hành", price * 1.1 * st["warranty"] * bank), ("Đảm bảo tỷ giá", o30 * rate),
            ("Lãi vay tạm tính", (h15 + h17) * st["loan"] * st["loan_months"] / 12 / st["loan_div"]),
            ("Chi phí bán hàng", price * st["sales"]),
            ("Thuế TNDN", (price * st["sales"] + st["install"]) * st["cit"])]
    total = sum(v for _, v in cost)
    gross = price - total
    seller = gross * st["bonus"]
    acc = seller / st["acc_div"]
    net = gross - seller - acc
    share = (sum(st[k] for k in ("tt", "survey", "supervise", "accept", "settle"))
             + 1.1 * bank * (st["perf"] + st["advance"] + st["warranty"]) + st["sales"] * (1 + st["cit"]))
    on_price = sum(st[k] * price for k in ("tt", "survey", "supervise", "accept", "settle")) \
        + 1.1 * bank * (st["perf"] + st["advance"] + st["warranty"]) * price + st["sales"] * price * (1 + st["cit"])
    breakeven = (total - on_price) / (1 - share) if share < 1 else None
    return {"rows": rows, "factor": factor, "price": price, "cost": cost, "total_cost": total, "gross": gross,
            "gross_pct": gross / price if price else None, "seller": seller, "accountant": acc, "net": net,
            "net_pct": net / price if price else None, "breakeven": breakeven,
            "missing": sum(not r["has_price"] for r in rows)}


# ---------- xuất vào file mẫu ----------
def _f(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else repr(round(float(x), 10))


def _write_cal(cal, st: dict) -> int:
    """Điền sheet Cal; thiếu dòng thì đẩy khối tổng xuống. Trả số dòng của khối tổng."""
    goods = [x for x in st["items"] if not x.get("service")]
    services = [x for x in st["items"] if x.get("service")]
    styles = {name: ([copy(cal.cell(r, c)._style) for c in range(1, _COLS + 1)], cal.row_dimensions[r].height)
              for name, r in (("head", 4), ("goods", 5), ("head2", 26), ("service", 27))}
    plan = [("head", None)] + [("goods", x) for x in goods] + [("head2", None)] + [("service", x) for x in services]
    extra = max(0, len(plan) - (_LAST_SLOT - _FIRST + 1))
    if extra:
        heights = {r: cal.row_dimensions[r].height for r in range(_LAST_SLOT + 1, cal.max_row + 1)}
        cal.move_range(f"A{_LAST_SLOT + 1}:{openpyxl.utils.get_column_letter(cal.max_column)}{cal.max_row}", rows=extra)
        for r, h in heights.items():
            cal.row_dimensions[r + extra].height = h
    s = _SUM + extra
    k = f"$K${s + 6}"
    imported, svc_head, n = [], _FIRST, 0
    for r in range(_FIRST, _LAST_SLOT + extra + 1):
        i = r - _FIRST
        for c in range(1, _COLS + 1):
            cal.cell(r, c).value = None
        cal.row_dimensions[r].hidden = i >= len(plan)
        if i >= len(plan):
            continue
        kind, x = plan[i]
        style, height = styles[kind]
        for c in range(1, _COLS + 1):
            cal.cell(r, c)._style = copy(style[c - 1])
        cal.row_dimensions[r].height = height
        if x is None:
            cal.cell(r, 1, "I" if kind == "head" else "II")
            cal.cell(r, 2, "Thiết bị" if kind == "head" else "Dịch vụ")
            if kind == "head2":
                svc_head, n = r, 0
            continue
        n += 1
        exw = f"={_f(x['vnd'])}/Q1" if x.get("vnd") else (x.get("usd") or 0)
        values = [n, x.get("desc"), x.get("model") or None, x.get("brand") or None, x.get("year") or None,
                  x.get("origin") or None, x.get("maker") or x.get("brand") or None, x.get("unit") or None,
                  x.get("qty") or 0, exw, f"=I{r}*J{r}"]
        for c, v in enumerate(values, 1):
            cal.cell(r, c, v)
        if kind == "goods":
            if x.get("imported"):
                imported.append(r)
            for col, f in (("L", f"=J{r}*(1+{k})"), ("M", f"=L{r}*I{r}"), ("N", f"=L{r}*$N$3"), ("O", f"=N{r}*I{r}"),
                           ("P", f"=(L{r}+N{r})/(1-$P$3)"), ("Q", f"=P{r}*I{r}"), ("R", f"=ROUNDUP(P{r}*$Q$1,-3)"),
                           ("S", f"=I{r}*R{r}")):
                cal[f"{col}{r}"] = f
        else:
            cal[f"R{r}"], cal[f"S{r}"] = f"=J{r}*$Q$1", f"=I{r}*R{r}"
    cal["Q1"], cal["N3"], cal["P3"] = st["rate"], st["fee"], st["markup"]
    last = _LAST_SLOT + extra + 1
    cal[f"K{s}"] = ("=" + "+".join(f"K{r}" for r in imported)) if imported else 0
    cal[f"K{s + 1}"] = f"=K{s + 2}-K{s}"
    cal[f"K{s + 2}"] = f"=SUM(K{_FIRST}:K{svc_head})"
    for col in "MNOQS":
        cal[f"{col}{s}"] = f"=SUM({col}5:{col}{last})"
    cal[f"J{s + 4}"] = f"=SUM(J{s + 5}:J{s + 6})"
    cal[f"H{s + 5}"], cal[f"J{s + 5}"] = st["intl"], f"=K{s}*H{s + 5}"
    cal[f"H{s + 6}"], cal[f"J{s + 6}"] = st["dom"], f"=(K{s}+K{s + 1})*H{s + 6}"
    cal[f"K{s + 6}"] = f"=IF(K{s}>0,J{s + 4}/K{s},H{s + 6})"
    cal.print_area = f"A1:K{s + 6}"
    return s


def export(template: Path, st: dict) -> bytes:
    calc(st)                                                  # số nhập sai thì báo ngay, không xuất file hỏng
    wb = openpyxl.load_workbook(template, keep_links=False)   # bỏ liên kết tới file khác còn sót trong mẫu
    check(wb)
    for name in [n for n, d in wb.defined_names.items() if "[" in str(d.attr_text)]:
        del wb.defined_names[name]
    cal, pl = wb["Cal"], wb["P&L"]
    s = _write_cal(cal, st)
    for key, (cell, _) in HEADER.items():                     # ô không nhập thì để trống, không giữ của dự án cũ
        pl[cell] = st.get(key) or None
    pl["H9"] = datetime.fromisoformat(st.get("start") or date.today().isoformat())
    pl["C74"] = st.get("seller") or None
    for cell, key in (("A29", "tt"), ("A30", "survey"), ("A32", "supervise"), ("A33", "accept"), ("A34", "settle"),
                      ("A37", "air"), ("A38", "dom"), ("A39", "handling"), ("J49", "sales")):
        pl[cell] = st[key]
    pl["C15"], pl["E17"] = f"=Cal!K{s}", f"=Cal!K{s + 1}"
    pl["E31"] = f"={_f(st['install'])}"
    pl["D38"] = f"=(C15+E17)*{_f(st['inland'])}"
    bank = _f(st["bank"])
    pl["D42"] = f"={_f(st['bid'])}*{bank}"
    pl["D43"] = f"=C67*1.1*{bank}*{_f(st['perf'])}"
    pl["D44"] = f"=C67*1.1*{bank}*{_f(st['advance'])}"
    pl["D45"] = f"=C67*1.1*{_f(st['warranty'])}*{bank}"
    pl["D46"] = f"=Cal!O{s}*Cal!Q1"
    pl["D47"] = f"=(SUM(H15:H18))*{_f(st['loan'])}*{_f(st['loan_months'])}/12/{_f(st['loan_div'])}"
    pl["H52"] = f"=(H49+H31)*{_f(st['cit'])}"
    pl["H53"] = f"=H61*{_f(st['bonus'])}"
    pl["H54"] = f"=H53/{_f(st['acc_div'])}"
    pl["F72"] = st["estimate"] or None
    pl["F76"] = f"=Cal!S{s}"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
