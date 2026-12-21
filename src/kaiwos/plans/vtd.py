"""Cách tính giá của VTD theo "Bảng tính chi phí và lãi": sheet Cal (giá từng món) và P&L (chi phí, lãi).

Mọi tỷ lệ đọc từ file người dùng đưa (mỗi hợp đồng một khác), không ghi cứng. Khoản riêng từng hợp đồng
(thuê lắp đặt, bảo lãnh dự thầu) không mang sang: để trống cho người làm giá nhập.
"""
from __future__ import annotations

import math
import re
import unicodedata
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

_FIXED = ("thuê", "bảo lãnh dự thầu")


def _norm(value) -> str:
    return " ".join(unicodedata.normalize("NFC", str(value or "")).lower().split())


def _num(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _find(ws, text: str):
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and text in _norm(c.value):
                return c
    return None


def _right(ws, cell) -> float | None:
    """Số đầu tiên bên phải nhãn."""
    if cell is None:
        return None
    return next((n for i in range(1, 8) if (n := _num(ws.cell(cell.row, cell.column + i).value)) is not None), None)


def _items(ws, formulas) -> list[dict]:
    head = _find(ws, "exw price")
    cols = {name: next((c.column for c in ws[head.row] if _norm(c.value).startswith(name)), None)
            for name in ("tt", "mô tả", "ký mã hiệu", "nhãn hiệu", "hãng sản xuất", "unit", "qty", "exw price")}
    label = _find(formulas, "thiết bị nhập ngoại")
    refs = str(formulas.cell(label.row, label.column + 1).value) if label else ""
    imported = {int(n) for n in re.findall(r"[A-Z]+(\d+)", refs)}
    out, service = [], False
    for r in range(head.row + 1, ws.max_row + 1):
        get = lambda k: ws.cell(r, cols[k]).value if cols[k] else None
        desc, exw = str(get("mô tả") or "").strip(), _num(get("exw price"))
        if exw is None:
            if desc:
                service = "dịch vụ" in _norm(desc)
            continue
        if not desc or exw <= 0:
            continue
        out.append({"desc": desc, "model": str(get("ký mã hiệu") or "").strip(),
                    "brand": str(get("nhãn hiệu") or get("hãng sản xuất") or "").strip(),
                    "unit": str(get("unit") or "").strip(), "qty": _num(get("qty")) or 0, "exw": exw,
                    "imported": r in imported, "service": service})
    return out


def _rates(ws) -> dict:
    """Tỷ lệ chi phí suy ra từ số đã tính trong P&L của file."""
    def label_of(r):
        own = str(ws.cell(r, 2).value or ws.cell(r, 1).value or "").strip()
        if own or ws.cell(r - 1, 8).value is not None:
            return own
        return str(ws.cell(r - 1, 1).value or "").strip()      # "Chi phí bán hàng": nhãn nằm ở dòng trên số tiền

    def amount(text: str) -> float:
        return next((_num(ws.cell(r, 8).value) or 0 for r in range(12, 60) if text in _norm(label_of(r))), 0)

    price = _right(ws, _find(ws, "giá bản chào đầu")) or 0
    imported, domestic = amount("thiết bị nhập khẩu"), amount("mua trong nước")
    goods = imported + domestic
    if not price or not goods:
        raise ValueError("Sheet P&L thiếu giá bản chào hoặc tiền hàng: không suy ra được tỷ lệ chi phí")
    out = {"price": {}, "goods": {}, "imported": {}, "fixed": [], "sales": 0.0, "cit": 0.0, "bonus": 0.0,
           "bonus_acc": 0.0}
    install = 0.0
    for r in range(19, 53):
        label, value = label_of(r), _num(ws.cell(r, 8).value)
        low = _norm(label)
        if not low or value is None or low.startswith("thuế"):
            continue
        if any(x in low for x in _FIXED):
            out["fixed"].append(label)
            install += value if "thuê" in low else 0
        elif "bán hàng" in low:
            out["sales"] = value / price
        elif value:
            if "hàng không" in low or "giao nhận" in low:
                out["imported"][label] = value / imported if imported else 0
            elif "vận chuyển" in low or "lãi vay" in low or "tỷ giá" in low:
                out["goods"][label] = value / goods
            else:
                out["price"][label] = value / price
    cit_base = out["sales"] * price + install
    out["cit"] = amount("thuế tndn") / cit_base if cit_base else 0.0
    profit, seller, acc = (_num(ws.cell(r, 8).value) or 0 for r in (61, 53, 54))
    out["bonus"] = seller / profit if profit else 0.0
    out["bonus_acc"] = acc / seller if seller else 0.0
    return out


def load(path: Path) -> dict | None:
    """None nếu không phải bảng tính lãi (không có sheet Cal và P&L)."""
    path = Path(path)
    if not path.is_file() or path.suffix.lower() not in (".xlsx", ".xlsm"):
        return None
    values = openpyxl.load_workbook(path, data_only=True)
    if "Cal" not in values.sheetnames or "P&L" not in values.sheetnames:
        return None
    formulas = openpyxl.load_workbook(path)
    cal, pl = values["Cal"], values["P&L"]
    head = _find(cal, "exw price")
    if head is None:
        return None
    under = lambda text: next((n for r in (1, 2) if (c := _find(cal, text))
                               and (n := _num(cal.cell(c.row + r, c.column).value)) is not None), None)
    cfg = {"rate": _right(cal, _find(cal, "tỷ giá usd")), "fee": under("financial fee"), "markup": under("markup"),
           "intl": _right(cal, _find(cal, "vận chuyển qt")), "dom": _right(cal, _find(cal, "vận chuyển nội địa"))}
    missing = [k for k, v in cfg.items() if v is None]
    if missing or not cfg["markup"] < 1:
        raise ValueError(f"Sheet Cal thiếu hoặc sai thông số: {', '.join(missing) or 'markup'}")
    return {**cfg, "items": _items(cal, formulas["Cal"]), "pnl": _rates(pl), "file": path.name}


# ---------- tính ----------
def factor(cfg: dict, goods: list[tuple]) -> float:
    """Hệ số phân bổ vận chuyển như ô K36: goods = [(exw, số lượng, nhập khẩu)]."""
    imported = sum(e * q for e, q, i in goods if i)
    total = sum(e * q for e, q, _ in goods)
    return (imported * cfg["intl"] + total * cfg["dom"]) / imported if imported else cfg["dom"]


def unit_price(cfg: dict, exw: float, k: float, service: bool = False) -> float:
    """Đơn giá VNĐ, làm tròn lên nghìn đồng như ROUNDUP(..,-3). Dịch vụ: chỉ đổi tỷ giá."""
    usd = exw if service else exw * (1 + k) * (1 + cfg["fee"]) / (1 - cfg["markup"])
    raw = usd * cfg["rate"]
    return float(round(raw)) if service else float(math.ceil(round(raw / 1000, 6)) * 1000)


def pnl(cfg: dict, price: float, imported: float, domestic: float, fixed: dict) -> dict:
    r, goods = cfg["pnl"], imported + domestic
    lines = {"Thiết bị nhập khẩu": imported, "Hàng hóa mua trong nước": domestic}
    lines.update({k: v * price for k, v in r["price"].items()})
    lines.update({k: v * goods for k, v in r["goods"].items()})
    lines.update({k: v * imported for k, v in r["imported"].items()})
    lines.update({k: float(fixed.get(k, 0)) for k in r["fixed"]})
    lines["Chi phí bán hàng"] = r["sales"] * price
    install = sum(float(fixed.get(k, 0)) for k in r["fixed"] if "thuê" in _norm(k))
    lines["Thuế TNDN"] = r["cit"] * (lines["Chi phí bán hàng"] + install)
    total = sum(lines.values())
    profit = price - total
    return {"lines": lines, "total_cost": total, "gross": profit, "net": profit * (1 - r["bonus"] * (1 + r["bonus_acc"]))}


# ---------- xuất hai sheet Cal và P&L có công thức sống ----------
_BOLD = Font(bold=True)
_INPUT = PatternFill("solid", fgColor="FFF2CC")
_HEAD = PatternFill("solid", fgColor="DDEBF7")
_MONEY = "#,##0"


def _row(ws, r: int, values: list, fmt: dict | None = None, font=None) -> None:
    for i, v in enumerate(values, 1):
        c = ws.cell(r, i, v)
        if font:
            c.font = font
    for col, f in (fmt or {}).items():
        ws.cell(r, col).number_format = f


def write_sheets(wb, cfg: dict, rows: list[dict], title: str) -> None:
    """rows: {item, model, vendor, unit, qty, exw|None, imported, service}."""
    cal = wb.create_sheet("Cal")
    cal["A1"], cal["A1"].font = f"BẢNG TÍNH GIÁ – {title}", Font(bold=True, size=13)
    params = (("Tỷ giá USD/VNĐ", cfg["rate"], _MONEY), ("Phí tài chính", cfg["fee"], "0.0%"),
              ("Hệ số markup", cfg["markup"], "0.0%"), ("Vận chuyển quốc tế", cfg["intl"], "0.0%"),
              ("Vận chuyển nội địa", cfg["dom"], "0.0%"))
    for i, (label, value, fmt) in enumerate(params, 2):
        cal.cell(i, 2, label)
        c = cal.cell(i, 3, value)
        c.number_format, c.fill = fmt, _INPUT
    head = ["TT", "Hạng mục", "Ký mã hiệu", "Hãng", "Nhập khẩu (x)", "ĐVT", "SL", "Giá exw (USD)", "Tổng exw (USD)",
            "Đơn giá CIF (USD)", "Tổng CIF (USD)", "Phí tài chính (USD)", "Đơn giá bán (USD)", "Đơn giá VNĐ",
            "Thành tiền VNĐ", "Ghi chú"]
    top = 10
    _row(cal, top, head, font=_BOLD)
    first, last = top + 1, top + max(len(rows), 1)
    for c in range(1, len(head) + 1):
        cal.cell(top, c).fill = _HEAD
        cal.cell(top, c).alignment = Alignment(wrap_text=True, vertical="center")
    goods_i = f'SUMPRODUCT((E{first}:E{last}="x")*ISNUMBER(H{first}:H{last}),G{first}:G{last},H{first}:H{last})'
    cal["B7"], cal["C7"] = "Hệ số phân bổ vận chuyển", f"=IF({goods_i}>0,({goods_i}*C5+SUM(I{first}:I{last})*C6)/{goods_i},C6)"
    cal["C7"].number_format = "0.00%"
    for n, row in enumerate(rows):
        r = first + n
        known = f"ISNUMBER(H{r})"
        if row.get("service"):
            sell, vnd = [f'=""', f'=""', f'=""', f'=""'], f'=IF({known},ROUND(H{r}*$C$2,0),"")'
            total_exw = f'=""'
        else:
            total_exw = f'=IF({known},G{r}*H{r},"")'
            sell = [f'=IF({known},H{r}*(1+$C$7),"")', f'=IF({known},J{r}*G{r},"")', f'=IF({known},J{r}*$C$3,"")',
                    f'=IF({known},(J{r}+L{r})/(1-$C$4),"")']
            vnd = f'=IF({known},ROUNDUP(M{r}*$C$2,-3),"")'
        _row(cal, r, [n + 1, row["item"], row["model"], row["vendor"], "x" if row.get("imported") else "", row["unit"],
                      row["qty"], row.get("exw"), total_exw, *sell, vnd, f'=IF({known},N{r}*G{r},"")',
                      "" if row.get("exw") else "Chưa có giá vốn: nhập giá exw"],
             {8: "#,##0.00", 9: "#,##0.00", 10: "#,##0.00", 11: "#,##0.00", 12: "#,##0.00", 13: "#,##0.00",
              14: _MONEY, 15: _MONEY})
        cal.cell(r, 8).fill = _INPUT
    _row(cal, last + 1, ["", "TỔNG CỘNG (chỉ các dòng đã có giá)"], font=_BOLD)
    for col, fmt in (("I", "#,##0.00"), ("K", "#,##0.00"), ("O", _MONEY)):
        cal[f"{col}{last + 1}"] = f"=SUM({col}{first}:{col}{last})"
        cal[f"{col}{last + 1}"].number_format, cal[f"{col}{last + 1}"].font = fmt, _BOLD
    for i, w in enumerate((5, 46, 18, 20, 9, 7, 7, 12, 12, 12, 12, 12, 12, 15, 17, 28), 1):
        cal.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    cal.freeze_panes = cal.cell(first, 3)

    ws = wb.create_sheet("P&L")
    ws["A1"], ws["A1"].font = f"BẢNG TÍNH CHI PHÍ VÀ LÃI – {title}", Font(bold=True, size=13)
    ws["A2"] = f"Tỷ lệ lấy từ {cfg['file']}. Ô vàng là khoản riêng của hợp đồng: nhập cho gói này."
    rates, price = cfg["pnl"], f"Cal!$O${last + 1}"
    mark = f'Cal!$E${first}:$E${last}'
    exw, qty = f"Cal!$H${first}:$H${last}", f"Cal!$G${first}:$G${last}"
    _row(ws, 3, ["Giá chào (chưa VAT)", "", f"={price}"], {3: _MONEY}, _BOLD)
    _row(ws, 5, ["Khoản chi phí", "Tỷ lệ", "Số tiền (VNĐ)", "Tính trên"], font=_BOLD)
    for c in range(1, 5):
        ws.cell(5, c).fill = _HEAD
    imp = f'SUMPRODUCT(({mark}="x")*ISNUMBER({exw}),{qty},{exw})*Cal!$C$2'
    all_goods = f"Cal!$I${last + 1}*Cal!$C$2"
    lines = [("Thiết bị nhập khẩu", None, f"={imp}", "giá exw"),
             ("Hàng hóa mua trong nước", None, f"={all_goods}-C6", "giá exw")]
    lines += [(k, v, "=B{r}*$C$3", "giá chào") for k, v in rates["price"].items()]
    lines += [(k, v, "=B{r}*($C$6+$C$7)", "tiền hàng") for k, v in rates["goods"].items()]
    lines += [(k, v, "=B{r}*$C$6", "hàng nhập") for k, v in rates["imported"].items()]
    lines += [(k, None, None, "nhập cho gói này") for k in rates["fixed"]]
    lines += [("Chi phí bán hàng", rates["sales"], "=B{r}*$C$3", "giá chào")]
    r = 6
    sales_row, install_rows = 0, []
    for label, ratio, formula, base in lines:
        _row(ws, r, [label, ratio, formula.format(r=r) if formula else None, base], {2: "0.000%", 3: _MONEY})
        if formula is None:
            ws.cell(r, 3).fill = _INPUT
            if "thuê" in _norm(label):
                install_rows.append(r)
        if label == "Chi phí bán hàng":
            sales_row = r
        r += 1
    cit_base = "+".join(f"C{x}" for x in [sales_row, *install_rows])
    _row(ws, r, ["Thuế TNDN", rates["cit"], f"=B{r}*({cit_base})", "bán hàng + thuê lắp đặt"], {2: "0.0%", 3: _MONEY})
    total, gross, seller, acc, net = r + 1, r + 2, r + 3, r + 4, r + 5
    _row(ws, total, ["TỔNG CHI PHÍ", "", f"=SUM(C6:C{r})"], {3: _MONEY}, _BOLD)
    _row(ws, gross, ["Lãi định mức (GP)", f'=IF(C3>0,C{gross}/C3,"")', f"=C3-C{total}"], {2: "0.0%", 3: _MONEY})
    _row(ws, seller, ["Thưởng người bán hàng", rates["bonus"], f"=MAX(0,B{seller}*C{gross})"], {2: "0.0%", 3: _MONEY})
    _row(ws, acc, ["Thưởng kế toán", rates["bonus_acc"], f"=B{acc}*C{seller}"], {2: "0.0%", 3: _MONEY})
    _row(ws, net, ["Lãi tính toán (dự tính)", f'=IF(C3>0,C{net}/C3,"")', f"=C{gross}-C{seller}-C{acc}"],
         {2: "0.0%", 3: _MONEY}, _BOLD)
    fixed = "+".join(f"C{x}" for x in range(6 + 2 + len(rates["price"]) + len(rates["goods"]) + len(rates["imported"]),
                                            sales_row)) or "0"
    install = "+".join(f"C{x}" for x in install_rows) or "0"
    goods_based = "+".join(f"C{x}" for x in [6, 7,
                           *range(8 + len(rates["price"]), 8 + len(rates["price"]) + len(rates["goods"]) + len(rates["imported"]))])
    share = sum(rates["price"].values()) + rates["sales"] * (1 + rates["cit"])
    _row(ws, net + 2, ["Giá hoà vốn (không được chào thấp hơn)", "",
                       f"=({goods_based}+{fixed}+{rates['cit']}*({install}))/(1-{share})"], {3: _MONEY}, _BOLD)
    for col, w in zip("ABCD", (48, 12, 20, 26)):
        ws.column_dimensions[col].width = w
