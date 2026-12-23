"""Tab "Bảng tính lãi": nhập số, xem lời lỗ ngay, xuất đúng file mẫu của công ty."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from kaiwos.agents.agent1 import read_boq_rows
from kaiwos.config import ROOT, project_file
from kaiwos.plans import btl

TEMPLATE = ROOT / "input" / "templates" / "bang_tinh_lai.xlsx"
# cột bảng hạng mục: (khoá, nhãn)
COLUMNS = [("desc", "Mô tả hạng mục"), ("model", "Ký mã hiệu"), ("brand", "Nhãn hiệu"), ("origin", "Xuất xứ"),
           ("year", "Năm SX"), ("unit", "ĐVT"), ("qty", "Số lượng"), ("usd", "Giá mua (USD)"),
           ("vnd", "Hoặc giá mua (VNĐ)"), ("imported", "Nhập khẩu"), ("service", "Dịch vụ")]
PERCENT_KEYS = [k for k, _, _ in btl.RATES]


def _money(x) -> str:
    return "—" if x is None else f"{x:,.0f}".replace(",", ".")


def _template(project: str) -> Path | None:
    """File mẫu đã nạp; chưa nạp thì dùng gia_von.xlsx nếu nó đúng mẫu."""
    for path in (TEMPLATE, project_file(project, "gia_von.xlsx")):
        if path.is_file():
            try:
                btl.load(path)
                return path
            except ValueError:
                continue
    return None


def _clean(records: list[dict]) -> list[dict]:
    out = []
    for r in records:
        r = {k: (None if pd.isna(v) else v) for k, v in r.items()}
        if not str(r.get("desc") or "").strip():
            continue
        r.update(qty=float(r.get("qty") or 0), imported=bool(r.get("imported")), service=bool(r.get("service")))
        out.append(r)
    return out


def _reset(state: dict, project: str) -> None:
    """Nạp bộ số mới vào form: đổi số phiên bản để mọi ô nhận giá trị mới."""
    st.session_state["btl"] = {"project": project, "state": state,
                               "version": st.session_state.get("btl", {}).get("version", 0) + 1}


def render(paths, project: str) -> None:
    st.caption("Sửa giá mua hay hệ số là lời lỗ đổi ngay. Xuất ra đúng file mẫu (sheet Cal, P&L, có công thức).")
    upload = st.file_uploader("Nạp file mẫu bảng tính lãi (.xlsx) — chỉ cần làm một lần", type=["xlsx"], key="btl_tpl")
    if upload and st.session_state.get("btl_tpl_id") != upload.file_id:
        TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
        tmp = TEMPLATE.with_name("bang_tinh_lai_moi.xlsx")
        tmp.write_bytes(upload.getvalue())
        try:
            btl.load(tmp)
            tmp.replace(TEMPLATE)
            st.session_state.pop("btl", None)
        except ValueError as e:
            tmp.unlink()
            st.error(str(e))
        st.session_state["btl_tpl_id"] = upload.file_id
    template = _template(project)
    if template is None:
        st.info("Chưa có file mẫu. Nạp một file bảng tính lãi (BTL) của công ty ở ô trên.")
        return

    folder = paths.project(project) / "B3_gia"
    saved = folder / "bang_tinh_lai.json"
    if st.session_state.get("btl", {}).get("project") != project:
        _reset(json.loads(saved.read_text(encoding="utf-8")) if saved.is_file() else btl.load(template), project)

    with st.container(horizontal=True):
        boq = project_file(project, "bang_ke.xlsx")
        if st.button("Lấy hạng mục từ bảng kê", icon=":material/list:", key="btl_boq", disabled=not boq.is_file()):
            current = st.session_state["btl"]["state"]
            items = [{"desc": r["item"], "unit": r.get("unit") or "", "qty": r.get("qty") or 0, "imported": True,
                      "service": False} for r in read_boq_rows(boq) if r.get("qty")]
            _reset({**current, "items": items}, project)
        if st.button("Lấy cả hạng mục trong file mẫu", icon=":material/content_copy:", key="btl_sample",
                     help="Dùng khi sửa lại đúng hợp đồng của file mẫu"):
            _reset(btl.load(template, with_contract=True), project)
        if st.button("Làm lại từ đầu", icon=":material/restart_alt:", key="btl_clear"):
            _reset(btl.load(template), project)

    form = st.session_state["btl"]
    base, v = form["state"], form["version"]
    state = dict(base)
    results = st.container()           # kết quả nằm trên cùng nhưng tính sau khi đọc hết ô nhập

    with st.expander("Thông tin chung", icon=":material/badge:"):
        cols = st.columns(3)
        for i, (key, (_, label)) in enumerate(btl.HEADER.items()):
            state[key] = cols[i % 3].text_input(label, value=base.get(key) or "", key=f"btl_{key}_{v}")
        state["start"] = cols[0].date_input("Ngày bắt đầu", value=date.fromisoformat(base["start"]),
                                            key=f"btl_start_{v}", format="DD/MM/YYYY").isoformat()

    st.markdown("**Hạng mục và giá mua**")
    table = pd.DataFrame([{k: x.get(k) for k, _ in COLUMNS} for x in base["items"]], columns=[k for k, _ in COLUMNS])
    text, number, check = st.column_config.TextColumn, st.column_config.NumberColumn, st.column_config.CheckboxColumn
    config = {k: (number if k in ("qty", "usd", "vnd", "year") else check if k in ("imported", "service") else text)(
        label, **({"width": "large"} if k == "desc" else {"default": k == "imported"} if k in ("imported", "service") else {}))
        for k, label in COLUMNS}
    for k in ("qty", "year", "usd", "vnd"):
        table[k] = pd.to_numeric(table[k], errors="coerce")
    for k in ("imported", "service"):
        table[k] = table[k].fillna(False).astype(bool)
    for k in ("desc", "model", "brand", "origin", "unit"):
        table[k] = table[k].fillna("").astype(str)
    edited = st.data_editor(table, column_config=config, num_rows="dynamic", hide_index=True, width="stretch",
                            key=f"btl_items_{v}")
    state["items"] = _clean(edited.to_dict("records"))

    st.markdown("**Hệ số và chi phí**")
    cols = st.columns(4)
    for i, (key, label, _) in enumerate(btl.NUMBERS):
        money = key in ("rate", "install", "bid", "estimate")
        state[key] = cols[i % 4].number_input(label, value=float(base[key]), min_value=0.0 if key != "loan_div" else 1.0,
                                              step=1000000.0 if key in ("install", "bid", "estimate") else 1.0,
                                              format="%.0f" if money else "%g", key=f"btl_{key}_{v}")
        if key in ("install", "bid", "estimate"):
            cols[i % 4].caption(f"{_money(state[key])} ₫")
    with st.expander("Tỷ lệ phần trăm", icon=":material/percent:", expanded=True):
        cols = st.columns(4)
        for i, (key, label, _) in enumerate(btl.RATES):
            value = cols[i % 4].number_input(f"{label} (%)", value=round(base[key] * 100, 6), min_value=0.0, step=0.5,
                                             format="%g", key=f"btl_{key}_{v}")
            state[key] = value / 100

    with results:
        try:
            _results(st, state)
        except (ValueError, ZeroDivisionError) as e:
            st.error(str(e) or "Số nhập không hợp lệ")
            return

    if st.button("Lưu và lập file Excel", type="primary", icon=":material/save:", key="btl_save"):
        folder.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        out = folder / f"BTL_{project}_{date.today():%y%m%d}.xlsx"
        try:
            out.write_bytes(btl.export(template, state))
            st.success(f"Đã lưu {out}")
        except PermissionError:
            st.error(f"File {out.name} đang mở trong Excel. Đóng lại rồi bấm lần nữa.")
    out = folder / f"BTL_{project}_{date.today():%y%m%d}.xlsx"
    if out.is_file():
        st.download_button("Tải file Excel", out.read_bytes(), file_name=out.name, icon=":material/download:",
                           key="btl_download")
        st.caption("File ứng với lần bấm Lưu gần nhất; sửa số xong thì bấm Lưu lại.")


def _results(box, state: dict) -> None:
    r = btl.calc(state)
    with box.container(horizontal=True):
        box_price = state["estimate"] / 1.1 if state["estimate"] else None
        st.metric("Giá chào (chưa VAT)", _money(r["price"]), border=True,
                  delta=f"{r['price'] / box_price - 1:+.1%} so dự toán" if box_price else None, delta_color="inverse")
        st.metric("Tổng chi phí", _money(r["total_cost"]), border=True)
        st.metric("Lãi gộp", _money(r["gross"]), border=True,
                  delta=f"{r['gross_pct']:.1%}" if r["gross_pct"] is not None else None, delta_color="off")
        st.metric("Lãi tính toán (sau thưởng)", _money(r["net"]), border=True,
                  delta=f"{r['net_pct']:.1%}" if r["net_pct"] is not None else None)
        st.metric("Giá hoà vốn", _money(r["breakeven"]), border=True, help="Chào thấp hơn mức này là lỗ")
    if r["net"] < 0:
        st.error(f"Đang LỖ {_money(-r['net'])} ₫")
    if r["missing"]:
        st.warning(f"{r['missing']} hạng mục chưa có giá mua: số trên chưa đủ.")
    with st.expander("Đơn giá chào từng hạng mục và chi tiết chi phí", icon=":material/table_chart:"):
        st.dataframe(pd.DataFrame([{"Hạng mục": x["desc"], "SL": x["qty"], "Đơn giá chào": _money(u["unit_price"]),
                                    "Thành tiền": _money(u["amount"])} for x, u in zip(state["items"], r["rows"])]),
                     hide_index=True, width="stretch")
        st.dataframe(pd.DataFrame([{"Khoản chi phí": n, "Số tiền": _money(a)} for n, a in r["cost"]]),
                     hide_index=True, width="stretch")
