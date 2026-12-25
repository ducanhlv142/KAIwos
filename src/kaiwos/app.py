"""Giao diện Streamlit cho KAIwos: nạp file, chạy agent, xem bảng, tải kết quả.

Chạy:  streamlit run src/kaiwos/app.py
Giao diện chỉ gọi lại Orchestrator (cùng logic với CLI), không thêm xử lý nghiệp vụ.
"""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from kaiwos.plans import btl_ui
from kaiwos import flow
from kaiwos.compete import hang
from kaiwos.config import ROOT, get_paths, settings
from kaiwos.kho import ui as kho_ui
from kaiwos.pricing import fx, records
from kaiwos.storage import list_runs, open_database
from kaiwos.ui_theme import agent_cards_html, hero_html, last_runs, loading_html
from kaiwos.ui_helpers import INPUT_GROUPS, list_inputs, parse_budget, save_upload

st.set_page_config(page_title="KAIwos – hỗ trợ đấu thầu AWOS", page_icon=":material/air:", layout="wide")

AGENTS = {"Agent 1 – Giá hợp đồng": "agent1", "Agent 2 – Chiến lược": "agent2",
          "Agent 3 – Bản chào": "agent3", "Chạy cả ba": "all"}


def get_db():
    """Mỗi lần chạy script mở kết nối riêng: SQLite không dùng chung giữa các luồng của Streamlit."""
    return open_database(get_paths())


def get_orchestrator():
    from kaiwos.agents.orchestrator import Orchestrator
    from kaiwos.legal import LegalStore
    from kaiwos.llm import make_client
    cfg = settings()
    database = get_db()          # trước LegalStore: lần đầu còn phải chuyển dữ liệu cũ
    return Orchestrator(database, make_client(cfg), cfg, LegalStore(get_paths().vectorstore))


def boq_candidates() -> list[Path]:
    return [p for p in list_inputs(ROOT, "project") + list_inputs(ROOT, "manual") if p.suffix.lower() == ".xlsx"]


def download(label: str, path: Path, key: str) -> None:
    """data là hàm: chỉ đọc file khi bấm. Truyền thẳng nội dung thì trình duyệt tự gọi file ngay khi nút hiện ra,
    khiến trình quản lý tải (IDM…) bật hộp lưu cho từng file."""
    st.download_button(label, path.read_bytes, file_name=path.name, icon=":material/download:", on_click="ignore",
                       key=key)


def show_result(res) -> None:
    st.success(res.summary or f"{res.agent} xong")
    for w in res.warnings:
        st.warning(w)
    if res.output_dir:
        st.caption(f"File đã lưu sẵn trên máy tại: `{res.output_dir}`")
    for f in res.files:
        download(f"Tải {f.name}", f, key=f"dl_{res.agent}_{f}")


def run_kind(choice: str, boq: Path | None, search: bool) -> None:
    """Chạy một agent (hoặc cả ba) và hiện kết quả; dùng chung cho hai tab."""
    try:
        budget = parse_budget(st.session_state.get("budget", ""))
        if boq is not None and not boq.is_file():
            raise FileNotFoundError(f"Không tìm thấy bảng kê: {boq}")
        kind = AGENTS[choice]
        orch = get_orchestrator()
        out = get_paths().project(project)
        loading = st.empty()
        loading.html(loading_html(f"{choice} đang chạy"))
        try:
            if kind == "agent1":
                results, errors = [orch.run_agent1(project, boq_path=boq, manual_dir=ROOT / "input/manual",
                                                   output_root=out, as_of=date.today(), search=search,
                                                   raw_dir=get_paths().raw)], []
            elif kind == "agent2":
                results, errors = [orch.run_agent2(project, project_dir=ROOT / "input/project",
                                                   company_dir=ROOT / "input/company", boq_path=boq,
                                                   output_root=out)], []
            elif kind == "agent3":
                results, errors = [orch.run_agent3(project, boq_path=boq, budget=budget, output_root=out)], []
            else:
                results, errors = orch.run_all(project, project_dir=ROOT / "input/project",
                                               company_dir=ROOT / "input/company", boq_path=boq,
                                               manual_dir=ROOT / "input/manual", budget=budget, output_root=out,
                                               search=search)
        finally:
            loading.empty()
            st.caption(orch.llm.usage_summary())
        for r in results:
            with st.container(border=True):
                st.markdown(f":material/check_circle: **{r.agent}**")
                show_result(r)
        for e in errors:
            st.error(e, title="Một bước bị lỗi")
    except (ValueError, FileNotFoundError) as e:
        st.error(str(e))
    except Exception as e:  # noqa: BLE001 - hiển thị lỗi thay vì làm sập giao diện
        st.error(f"{type(e).__name__}: {e}", title="Lỗi khi chạy")


# ---------------- thanh bên ----------------
with st.sidebar:
    st.title("KAIwos", anchor=False)
    st.caption("Hỗ trợ đấu thầu AWOS – VTD")
    project = st.text_input("Dự án", value="AWOS-04", key="project", icon=":material/flight_takeoff:")
    budget_text = st.text_input("Giá gói thầu (VNĐ, nếu đã có)", key="budget", icon=":material/payments:",
                                placeholder="để trống nếu chưa có HSMT")
    st.caption(":material/shield: Tài liệu nội bộ – do AI hỗ trợ soạn, cần người có thẩm quyền rà soát trước khi sử dụng.")

# ---------------- header + chỉ số (lấy từ dữ liệu thật) ----------------
st.html(hero_html(project))

db = get_db()
years = settings().get("search", {}).get("lookback_years", 3)
tenders = db.tenders(project or None, years=years, as_of=date.today())
prices = records.evaluate(db.unit_prices(project), fx.rates(db))
for note in db.notes:
    st.toast(note)
outs = list_runs(get_paths(), project)

with st.container(horizontal=True):
    st.metric("Gói thầu đã thu thập", len(tenders), border=True,
              help=f"Trong {years} năm gần nhất. {sum(1 for t in tenders if t.get('award_price'))} gói có giá trúng thầu.")
    st.metric("Đơn giá hạng mục", len(prices), border=True, help=f"{sum(p['status'] == 'DUNG_DUOC' for p in prices)} giá đủ thông tin để đưa vào thống kê")
    st.metric("Tài liệu đầu vào", sum(len(list_inputs(ROOT, g)) for g in INPUT_GROUPS.values()), border=True)
    st.metric("Bộ kết quả đã xuất", len(outs), border=True)
    role, hsmt_title = flow.mode(db, project)
    st.metric("Căn cứ", {"HSMT": "HSMT", "BCNCKT": "BCNCKT"}.get(role, "Chưa có"), border=True,
              help=hsmt_title or "BCNCKT là phân tích sơ bộ; HSMT chỉ tính sau khi bạn xác nhận (nút Xác nhận ở tab Thiết bị & tiêu chuẩn, mục Đối chiếu).")
    base = flow.baseline(db, project)
    st.metric("Baseline", base[0] + (" (tạm)" if base[2] else "") if base else "Chưa có", border=True,
              help=base[1] if base else "Chạy bước Phương án hồ sơ để có baseline.")
    used = flow.tokens(db, project)
    st.metric("Token đã dùng", f"{used['total']:,}".replace(",", "."), border=True,
              help=f"{used['calls']} lượt gọi Claude của dự án này; gồm cả đọc và ghi cache.")

tab_flow, tab_btl, tab_run, tab_in, tab_data, tab_kho, tab_out = st.tabs([":material/route: Luồng làm việc",
                                              ":material/calculate: Bảng tính lãi",
                                              ":material/radar: Chạy agent", ":material/upload_file: Dữ liệu đầu vào",
                                              ":material/query_stats: Dữ liệu giá",
                                              ":material/inventory_2: Thiết bị & tiêu chuẩn", ":material/folder_open: Kết quả"])

# ---------------- bảng tính lãi ----------------
with tab_btl:
    btl_ui.render(get_paths(), project)

# ---------------- luồng làm việc ----------------
with tab_flow:
    st.caption("Làm lần lượt từ trên xuống. Mỗi bước có nút chạy riêng, file đã có và những điều còn chưa rõ.")
    default = ROOT / "input" / "project" / "bang_ke.xlsx"
    flow_boq = default if default.is_file() else (boq_candidates() or [None])[0]
    flow_steps = flow.steps(db, project, get_paths().project(project))
    for n, step in enumerate(flow_steps, 1):
        with st.container(border=True):
            head, badge = st.columns([5, 1], vertical_alignment="center")
            head.markdown(f"**{n}. {step['title']}**")
            badge.badge(step["status"], color="green" if step["status"] != "Chưa làm" else "gray")
            key = step["key"]
            if key in ("b1", "b2", "b3"):
                kind = {"b1": "Agent 1 – Giá hợp đồng", "b2": "Agent 2 – Chiến lược", "b3": "Agent 3 – Bản chào"}[key]
                if key == "b3" and flow_boq is None:
                    st.info("Cần bảng kê khối lượng trong input/project.")
                if st.button(f"Chạy {kind}", key=f"flow_{key}", icon=":material/play_arrow:",
                             disabled=key == "b3" and flow_boq is None):
                    run_kind(kind, flow_boq, False)
                if key == "b2" and st.button("Phân tích cách cạnh tranh với hãng đối thủ", key="flow_compete",
                                               icon=":material/swords:", disabled=not hang.mine_of(db, project),
                                               help="Chọn hãng mình chào ở tab Thiết bị & tiêu chuẩn, mục Đối thủ trước."):
                    from kaiwos.compete.cli import analyse
                    from kaiwos.llm import make_client

                    llm = make_client(settings())
                    llm.step, llm.project, llm.on_usage = "compete_run", project, db.add_llm_usage
                    with st.spinner("Đang phân tích…"):
                        for w in analyse(db, llm, get_paths(), project)[0]:
                            st.warning(w)
                    st.rerun()
                if key == "b1":
                    st.caption("Đọc yêu cầu và datasheet ở tab Thiết bị & tiêu chuẩn: mục Đối chiếu và mục Thiết bị.")
            elif key == "plans":
                kho_ui._plans(db, get_paths(), project)
            else:
                kho_ui._statement(db, get_paths(), project)
            if step["files"]:
                with st.expander(f"File đã có ({len(step['files'])})", icon=":material/folder_open:"):
                    for f in step["files"]:
                        download(f.name, f, key=f"flow_dl_{key}_{f}")
            if step["unclear"]:
                with st.expander(f"Còn chưa rõ ({len(step['unclear'])})", icon=":material/help:"):
                    for line in step["unclear"]:
                        st.markdown(f"- {line}")

# ---------------- đầu vào ----------------
with tab_in:
    st.subheader("Nạp file", anchor=False)
    with st.form("upload", clear_on_submit=True):
        label = st.selectbox("Loại tài liệu", list(INPUT_GROUPS))
        files = st.file_uploader("Chọn file (PDF, DOCX, XLSX, CSV, MD, TXT, HTML, ZIP)", accept_multiple_files=True)
        go = st.form_submit_button("Lưu vào thư mục input", icon=":material/upload:")
    if go:
        if not files:
            st.error("Chưa chọn file nào.")
        for f in files:
            try:
                dest = save_upload(ROOT, INPUT_GROUPS[label], f.name, f.getvalue())
                st.success(f"Đã lưu {dest.relative_to(ROOT)}")
            except ValueError as e:
                st.error(str(e))
    st.subheader("File hiện có", anchor=False)
    for label, grp in INPUT_GROUPS.items():
        items = list_inputs(ROOT, grp)
        with st.expander(f"{label} ({len(items)})"):
            if items:
                st.table(pd.DataFrame({"File": [p.name for p in items],
                                       "Dung lượng (KB)": [round(p.stat().st_size / 1024) for p in items]}))
            else:
                st.caption("Chưa có file.")
    st.caption("Văn bản pháp luật chỉ được dùng làm căn cứ sau khi người có thẩm quyền xác nhận hiệu lực "
               "(`kaiwos legal check`).")

# ---------------- chạy agent ----------------
with tab_run:
    choice = st.segmented_control("Chọn agent", list(AGENTS), default=list(AGENTS)[0], key="agent_choice")
    st.html(agent_cards_html(AGENTS.get(choice), last_runs([d.name for d, _ in outs])))
    boqs = boq_candidates()
    left, right = st.columns(2, vertical_alignment="bottom")
    boq_label = left.selectbox("Bảng kê khối lượng (.xlsx)", ["(không dùng)"] + [str(p.relative_to(ROOT)) for p in boqs],
                             help="Cần cho Agent 3 và để Agent 1 dựng Bảng C.")
    boq_extra = right.text_input("…hoặc đường dẫn tới bảng kê khác", placeholder=r"D:\...\Bang_ke.xlsx")
    boq: Path | None = Path(boq_extra) if boq_extra.strip() else (
        ROOT / boq_label if boq_label != "(không dùng)" else None)
    if choice in ("Agent 3 – Bản chào", "Chạy cả ba") and boq is None:
        st.info("Agent 3 cần bảng kê khối lượng; không có thì chỉ chạy được Agent 1 và 2.", title="Thiếu bảng kê")

    search = st.checkbox("Agent 1 tự tìm nguồn giá trên web (mất vài phút)", key="search",
                         help="Claude tìm đường dẫn công khai; KAIwos tải lại từng trang và đối chiếu trích dẫn.")

    if st.button("Chạy", type="primary", icon=":material/rocket_launch:", disabled=not choice, key="run_button"):
        run_kind(choice, boq, search)

# ---------------- dữ liệu giá ----------------
with tab_data:
    usable = [p for p in prices if p["status"] == "DUNG_DUOC"]
    if prices:
        st.subheader("Đơn giá thiết bị", anchor=False)
        if usable:
            frame = pd.DataFrame({"nhóm": [f"{p['item_name'][:40]} · {records.SCOPE_LEVELS[p['scope_level']]}, {p['vat_basis']}"
                                           for p in usable], "gia": [p["compare_price"] for p in usable]})
            chart = frame.groupby("nhóm", as_index=False)["gia"].median().sort_values("gia")
            chart["triệu đồng"] = (chart.pop("gia") / 1e6).round(1)
            st.echarts_chart(
                {"dataset": {"source": chart},
                 "grid": {"left": 8, "right": 60, "top": 8, "bottom": 8, "containLabel": True},
                 "tooltip": {"trigger": "item"}, "xAxis": {"type": "value", "name": "triệu"}, "yAxis": {"type": "category"},
                 "series": [{"type": "bar", "encode": {"x": "triệu đồng", "y": "nhóm"},
                             "label": {"show": True, "position": "right"}}]},
                height=60 + 30 * len(chart),
                alt=f"Trung vị đơn giá theo nhóm tương đương, {len(chart)} nhóm")
            st.caption("Trung vị theo nhóm cùng thiết bị, cùng phạm vi, cùng cơ sở VAT; đơn vị triệu đồng.")
        else:
            st.info("Chưa có giá nào đủ thông tin để thống kê. Xem file Chi_tiet_gia.xlsx để biết còn thiếu gì; "
                    "dữ liệu cũ cần chạy `kaiwos price reextract`.", title="Chưa vẽ được mặt bằng giá")
        with st.expander(f"Bảng chi tiết {len(prices)} mức giá", icon=":material/table_chart:"):
            table = pd.DataFrame([{"Trạng thái": records.STATUS_VI[p["status"]], "Tên theo nguồn": p["item_name"],
                                   "Hãng": p["vendor"], "Giá gốc": p["price_orig"], "Tiền tệ": p["currency"],
                                   "Quy đổi (VNĐ)": p["price_vnd"], "Còn thiếu": " ".join(q for _, q in p["missing"])}
                                  for p in prices])
            st.dataframe(table, hide_index=True, placeholder="—", alt="Danh sách mức giá và thông tin còn thiếu",
                         column_config={"Giá gốc": st.column_config.NumberColumn(format="localized"),
                                        "Quy đổi (VNĐ)": st.column_config.NumberColumn(format="localized")})

    with st.expander("Tỷ giá", icon=":material/currency_exchange:"):
        for r in fx.rates(db).values():
            st.markdown(f"**{r['currency']}** = {r['rate']:,.2f} VNĐ · ngày {r['rate_date']} · {r['source']}"
                        + (" · *sửa tay*" if r["manual"] else ""))
        with st.form("rate", clear_on_submit=True):
            c1, c2, c3 = st.columns([1, 2, 3])
            code = c1.selectbox("Loại tiền", ["USD", "EUR", "JPY", "GBP"])
            value = c2.number_input("Tỷ giá (VNĐ)", min_value=0.0, step=10.0)
            note = c3.text_input("Căn cứ", placeholder="ví dụ: theo HSMT")
            left, right = st.columns(2)
            save = left.form_submit_button("Lưu tỷ giá sửa tay", icon=":material/save:")
            auto = right.form_submit_button("Dùng lại tỷ giá Vietcombank", icon=":material/refresh:")
        if save:
            if value > 0:
                fx.set_rate(db, code, value, note or "người dùng nhập")
                st.rerun()
            st.error("Tỷ giá phải lớn hơn 0.")
        if auto:
            fx.clear_manual(db, code)
            for w in fx.refresh(db, {code}):
                st.warning(w)
            st.rerun()
        st.caption("Mặc định lấy giá bán ra của Vietcombank tại thời điểm chạy agent.")

    st.subheader(f"Gói thầu đã thu thập ({years} năm gần nhất)", anchor=False)
    if tenders:
        df = pd.DataFrame(tenders)
        names = {"package_name": "Gói thầu", "owner": "Chủ đầu tư", "airport": "Sân bay", "notice_no": "Số TBMT",
                 "package_price": "Giá gói thầu", "award_price": "Giá trúng", "discount_pct": "Giảm giá (%)",
                 "winner": "Nhà thầu", "approval_date": "Ngày phê duyệt", "confidence": "Tin cậy"}
        st.dataframe(df[[c for c in names if c in df.columns]], hide_index=True, placeholder="—",
                     column_config={**names, "package_price": st.column_config.NumberColumn(names["package_price"],
                                                                                           format="localized"),
                                    "award_price": st.column_config.NumberColumn(names["award_price"],
                                                                                 format="localized")},
                     alt="Bảng các gói thầu AWOS đã thu thập từ nguồn có dẫn chứng")
    else:
        st.info("Chưa có gói thầu nào trong khung thời gian. Bật tự tìm web hoặc thả file KQLCNT/TBMT vào "
                "mục “File tự tải” rồi chạy Agent 1.", title="Chưa có dữ liệu gói thầu")

# ---------------- kết quả ----------------
with tab_kho:
    kho_ui.render(db, get_paths(), project)

with tab_out:
    st.subheader("Kết quả đã xuất", anchor=False)
    outs = list_runs(get_paths(), project)   # đọc lại: lượt chạy vừa xong phải hiện ngay
    if not outs:
        st.caption("Chưa có kết quả.")
    for d, fs in outs:
        with st.expander(f"{d.name} ({len(fs)} file)"):
            if hasattr(os, "startfile"):   # Windows: mở thẳng thư mục, không cần tải
                st.button("Mở thư mục", icon=":material/folder_open:", key=f"open_{d}",
                          on_click=os.startfile, args=(str(d),))
            for f in fs:
                download(f.name, f, key=f"out_{f}")
