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

from kaiwos.config import ROOT, settings
from kaiwos.ui_helpers import INPUT_GROUPS, list_inputs, list_outputs, parse_budget, save_upload

st.set_page_config(page_title="KAIwos – hỗ trợ đấu thầu AWOS", page_icon=":material/air:", layout="wide")

AGENTS = {"Agent 1 – Giá hợp đồng": "agent1", "Agent 2 – Chiến lược": "agent2",
          "Agent 3 – Bản chào": "agent3", "Chạy cả ba": "all"}


def get_db():
    """Mỗi lần chạy script mở kết nối riêng: SQLite không dùng chung giữa các luồng của Streamlit."""
    from kaiwos.db import Database
    cfg = settings()
    return Database(ROOT / cfg.get("paths", {}).get("db", "data/kaiwos.db"))


def get_orchestrator():
    from kaiwos.agents.orchestrator import Orchestrator
    from kaiwos.legal import LegalStore
    from kaiwos.llm import make_client
    cfg = settings()
    return Orchestrator(get_db(), make_client(cfg), cfg, LegalStore(ROOT / "data" / "vectorstore"))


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


# ---------------- thanh bên ----------------
with st.sidebar:
    st.title("KAIwos")
    st.caption("Hỗ trợ đấu thầu AWOS – VTD")
    project = st.text_input("Dự án", value="AWOS-04", key="project")
    budget_text = st.text_input("Giá gói thầu (VNĐ, nếu đã có)", key="budget", placeholder="để trống nếu chưa có HSMT")
    st.caption("Tài liệu nội bộ – do AI hỗ trợ soạn, cần người có thẩm quyền rà soát trước khi sử dụng.")

tab_in, tab_run, tab_data, tab_out = st.tabs(["Dữ liệu đầu vào", "Chạy agent", "Dữ liệu giá", "Kết quả"])

# ---------------- đầu vào ----------------
with tab_in:
    st.subheader("Nạp file")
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
    st.subheader("File hiện có")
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
    st.subheader("Chạy agent")
    choice = st.segmented_control("Agent", list(AGENTS), default=list(AGENTS)[0], key="agent_choice")
    boqs = boq_candidates()
    boq_label = st.selectbox("Bảng kê khối lượng (.xlsx)", ["(không dùng)"] + [str(p.relative_to(ROOT)) for p in boqs],
                             help="Cần cho Agent 3 và để Agent 1 dựng Bảng C.")
    boq_extra = st.text_input("…hoặc đường dẫn tới bảng kê khác", placeholder=r"D:\...\Bang_ke.xlsx")
    boq: Path | None = Path(boq_extra) if boq_extra.strip() else (
        ROOT / boq_label if boq_label != "(không dùng)" else None)
    if choice in ("Agent 3 – Bản chào", "Chạy cả ba") and boq is None:
        st.info("Agent 3 cần bảng kê khối lượng; không có thì chỉ chạy được Agent 1 và 2.", title="Thiếu bảng kê")

    search = st.checkbox("Agent 1 tự tìm nguồn giá trên web (mất vài phút)", key="search",
                         help="Claude tìm đường dẫn công khai; KAIwos tải lại từng trang và đối chiếu trích dẫn.")

    if st.button("Chạy", type="primary", icon=":material/play_arrow:", disabled=not choice):
        try:
            budget = parse_budget(budget_text)
            if boq is not None and not boq.is_file():
                raise FileNotFoundError(f"Không tìm thấy bảng kê: {boq}")
            kind = AGENTS[choice]
            orch = get_orchestrator()
            out = ROOT / "output"
            with st.spinner("Đang chạy, có thể mất vài phút khi gọi Claude…"):
                if kind == "agent1":
                    results, errors = [orch.run_agent1(project, boq_path=boq, manual_dir=ROOT / "input/manual",
                                                       output_root=out, as_of=date.today(), search=search,
                                                       raw_dir=ROOT / "data/raw")], []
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
            for r in results:
                with st.container(border=True):
                    st.markdown(f"**{r.agent}**")
                    show_result(r)
            for e in errors:
                st.error(e, title="Một bước bị lỗi")
        except (ValueError, FileNotFoundError) as e:
            st.error(str(e))
        except Exception as e:  # noqa: BLE001 - hiển thị lỗi thay vì làm sập giao diện
            st.error(f"{type(e).__name__}: {e}", title="Lỗi khi chạy")

# ---------------- dữ liệu giá ----------------
with tab_data:
    st.subheader("Gói thầu đã thu thập (3 năm gần nhất)")
    rows = get_db().tenders(project or None, years=settings().get("search", {}).get("lookback_years", 3),
                            as_of=date.today())
    if rows:
        df = pd.DataFrame(rows)
        shown = [c for c in ("package_name", "owner", "airport", "notice_no", "package_price", "award_price",
                             "discount_pct", "winner", "approval_date", "confidence", "conflict") if c in df.columns]
        st.dataframe(df[shown or list(df.columns)], alt="Bảng các gói thầu AWOS đã thu thập từ nguồn có dẫn chứng")
    else:
        st.info("Chưa có dữ liệu giá. Thả file KQLCNT/TBMT vào mục “File tự tải” rồi chạy Agent 1.",
                title="Kho dữ liệu trống")

# ---------------- kết quả ----------------
with tab_out:
    st.subheader("Kết quả đã xuất")
    outs = list_outputs(ROOT)
    if not outs:
        st.caption("Chưa có kết quả.")
    for d, fs in outs:
        with st.expander(f"{d.name} ({len(fs)} file)"):
            if hasattr(os, "startfile"):   # Windows: mở thẳng thư mục, không cần tải
                st.button("Mở thư mục", icon=":material/folder_open:", key=f"open_{d.name}",
                          on_click=os.startfile, args=(str(d),))
            for f in fs:
                download(f.name, f, key=f"out_{d.name}_{f.name}")
