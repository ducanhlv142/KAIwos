"""Tab "Thiết bị & tiêu chuẩn": nạp, tra, mở đúng trang nguồn."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from kaiwos import tong_hop
from kaiwos.config import ROOT, project_file, project_folder, settings
from kaiwos.kho import documents as docs
from kaiwos.kho import duyet_ui, equipment, report, standards
from kaiwos.pricing.records import STATUS_VI


def _search(db, paths, kind: str, **kw) -> None:
    """Claude tìm đường dẫn công khai, KAIwos tải về rồi đọc vào kho. Câu tìm không có tên dự án hay giá."""
    from kaiwos.kho import search
    from kaiwos.llm import make_client

    llm = make_client(settings())
    llm.step, llm.project, llm.on_usage = f"{kind}_search", None, db.add_llm_usage
    try:
        with st.spinner("Đang tìm và tải tài liệu công khai… mất vài phút"):
            find, folder = ((search.equipment, paths.kho_thiet_bi) if kind == "equipment" else
                            (search.standards, paths.kho_tieu_chuan))
            got, blocked, urls = find(db, llm, folder, **kw)
        st.info(f"Tải được {len(got)} tài liệu. {llm.usage_summary()}")
        for x in blocked:
            st.warning(x)
        _ingest(db, paths, kind, urls)
    except Exception as e:  # noqa: BLE001 - hết hạn đăng nhập, mất mạng: hiện lỗi thay vì sập trang
        st.error(f"{type(e).__name__}: {e}")


def _confirm_standard(db) -> None:
    from kaiwos.legal import Registry
    from kaiwos.legal.registry import STATUS_VN

    registry = Registry(standards.REGISTRY_PATH)
    waiting = [n for n in dict.fromkeys(d["meta"].get("number") or d["title"] for d in docs.documents(db, "tieu_chuan"))
               if not standards.status_text(registry, n)[0]]
    if not waiting:
        return
    with st.expander(f"Xác nhận hiệu lực ({len(waiting)} văn bản chờ)", icon=":material/verified:"):
        with st.form("std_confirm", border=False):
            number = st.selectbox("Văn bản đã có file trong kho", waiting, key="std_number")
            status = st.selectbox("Tình trạng", [s for s in STATUS_VN if s != "chua_xac_minh"], format_func=STATUS_VN.get,
                                  key="std_status")
            source = st.text_input("Nơi đã kiểm tra (đường dẫn hoặc tên cơ quan)", key="std_source_url")
            sure = st.checkbox("Tôi có thẩm quyền và đã kiểm tra văn bản này", key="std_sure")
            go = st.form_submit_button("Xác nhận", icon=":material/check:")
        if go and not (sure and source.strip()):
            st.error("Cần đánh dấu ô xác nhận và ghi nơi đã kiểm tra.")
        elif go:
            st.success(standards.confirm(db, registry, number, status, source.strip()))


def _ingest(db, paths, kind: str, urls: dict | None = None) -> None:
    from kaiwos.llm import make_client

    llm = make_client(settings())
    llm.step, llm.project, llm.on_usage = f"{kind}_ingest", None, db.add_llm_usage
    with st.spinner("Claude đang đọc tài liệu… (mỗi đoạn mất khoảng 1–2 phút)"):
        if kind == "equipment":
            rep = equipment.ingest(db, llm, [ROOT / "input" / "equipment", paths.kho_thiet_bi], paths.kho_thiet_bi,
                                   max_chunks=20, urls=urls)
        else:
            from kaiwos.legal import LegalStore

            rep = standards.ingest(db, llm, [ROOT / "input" / "standards", paths.kho_tieu_chuan],
                                   paths.kho_tieu_chuan, store=LegalStore(paths.vectorstore, collection="standards"),
                                   max_chunks=20, urls=urls)
    st.success(f"Đọc xong {rep.documents} tài liệu, {rep.params + rep.clauses} dòng mới. {llm.usage_summary()}")
    for x in rep.pending + rep.errors:
        st.warning(x)


def _source(db, rows: list[dict], key: str) -> None:
    """Chọn một dòng rồi xem đúng trang PDF gốc."""
    with_page = [r for r in rows if r["page"]]
    if not with_page:
        return
    pick = st.selectbox("Xem trang nguồn", with_page, index=None, key=key, placeholder="chọn một dòng",
                        format_func=lambda r: f"#{r['id']} · {r['document']} · trang {r['page']}")
    if pick:
        st.caption(f"Trích: {pick['quote']}")
        image = docs.page_image(db, pick["document_id"], pick["page"])
        if image:
            st.image(image, width=700, alt=f"Trang {pick['page']} của {pick['document']}")
        else:
            st.caption(f"Không hiển thị được trang (không phải PDF). File: `{pick['file_path']}`")


def _download(path: Path) -> None:
    st.download_button(f"Tải {path.name}", path.read_bytes, file_name=path.name, icon=":material/download:",
                       on_click="ignore", key=f"kho_{path.name}")


def _match(db, out: Path, project: str) -> None:
    from kaiwos.match import report as mr
    from kaiwos.match import requirements as rq

    with st.expander("Đọc BCNCKT / HSMT", icon=":material/description:"):
        files = sorted(f for f in project_folder(project).glob("*") if f.suffix.lower() in {".pdf", ".docx", ".txt", ".md"})
        pick = st.selectbox(f"File của dự án {project}", files, index=None, format_func=lambda f: f.name, key="req_file")
        hsmt = st.checkbox("Đây là HSMT", key="req_hsmt")
        if st.button("Trích yêu cầu (gọi Claude)", icon=":material/play_arrow:", disabled=pick is None):
            from kaiwos.llm import make_client

            llm = make_client(settings())
            llm.step, llm.project, llm.on_usage = "match_read", project, db.add_llm_usage
            with st.spinner("Claude đang đọc… tài liệu dài có thể mất vài chục phút"):
                rep = rq.read(db, llm, project, pick, role="HSMT" if hsmt else "BCNCKT", max_chunks=40)
            st.success(f"Thêm {rep.added} yêu cầu. {llm.usage_summary()}")
            for x in [rep.pending, *rep.errors]:
                if x:
                    st.warning(x)
        waiting = [d for d in rq.docs(db, project) if d["role"] == "HSMT" and not d["confirmed"] and d["done"]]
        for d in waiting:
            if st.button(f"Xác nhận {d['title']} là HSMT chính thức", icon=":material/verified:", key=f"cf_{d['id']}"):
                rq.confirm(db, project, d["title"])
                st.rerun()
        read_files = rq.docs(db, project)
        if read_files:
            st.markdown(f"**File đã đọc của dự án {project}**")
            for d in read_files:
                state = "HSMT đã xác nhận" if d["role"] == "HSMT" and d["confirmed"] else d["role"]
                st.caption(f"{d['title']} · {state}" + ("" if d["done"] else " · chưa đọc hết"))
            bad = st.selectbox("Gỡ file đọc nhầm", [d["title"] for d in read_files], index=None, key="req_remove")
            sure = st.checkbox("Tôi chắc chắn gỡ (phải đọc lại nếu cần, tốn token)", key="req_remove_ok")
            if st.button("Gỡ file", icon=":material/delete:", disabled=not (bad and sure)):
                rq.remove(db, project, bad)
                st.rerun()

    doc, reqs, rows = mr.matrix(db, project)
    if doc is None:
        st.info("Chưa đọc BCNCKT/HSMT nào.", icon=":material/info:")
        return
    st.warning(mr.banner(doc), icon=":material/gavel:")
    st.caption(f"{len(reqs)} yêu cầu từ {doc['title']}" + ("" if doc["done"] else " · CHƯA đọc hết"))
    if rows:
        st.dataframe(pd.DataFrame([{"Mã": r["code"], "Kết quả": r["result_vi"], "Loại thiết bị": r["device_type"],
                                    "Yêu cầu": r["requirement"], "Model": r["model"], "Lý do": r["reason"]}
                                   for r in rows]), hide_index=True, placeholder="—", alt="Ma trận đáp ứng kỹ thuật")
        duyet_ui.review_form(db, project, rows)
    if st.button("Lập file Ma_tran_dap_ung_ky_thuat.xlsx", icon=":material/table_view:"):
        for f in mr.write_all(out, db, project):
            _download(f)


def _compete(db, paths, project: str) -> None:
    from kaiwos.compete import analysis, facts
    from kaiwos.compete import report as cr
    from kaiwos.compete.cli import analyse

    st.caption("Không bắt buộc có tài liệu: hệ thống dùng nhà thầu đã trúng các gói cũ. Có thể gõ thêm tên đối thủ "
               "để tìm thông tin công khai. Tài liệu (nếu có) nạp ở tab Dữ liệu đầu vào, loại “Đối thủ”.")
    names = st.text_input("Tên đối thủ (cách nhau bằng dấu ;)", key="rival_names")
    if st.button("Tìm trên mạng rồi phân tích (gọi Claude, tải trang công khai)", icon=":material/travel_explore:"):
        from kaiwos.compete.cli import search_and_analyse
        from kaiwos.llm import make_client

        llm = make_client(settings())
        llm.step, llm.project, llm.on_usage = "compete_search", project, db.add_llm_usage
        try:
            with st.spinner("Đang tìm và phân tích… mất vài phút"):
                warnings, _ = search_and_analyse(db, llm, paths, project, names.split(";"))
            st.success(f"Xong. {llm.usage_summary()}")
            for x in warnings:
                st.warning(x)
        except Exception as e:  # noqa: BLE001 - hiện lỗi (hết hạn đăng nhập, mất mạng) thay vì sập trang
            st.error(f"{type(e).__name__}: {e}")
    if st.button("Phân tích đối thủ (gọi Claude)", icon=":material/swords:"):
        from kaiwos.llm import make_client

        llm = make_client(settings())
        llm.step, llm.project, llm.on_usage = "compete_run", project, db.add_llm_usage
        with st.spinner("Đang phân tích…"):
            warnings, _ = analyse(db, llm, paths, project)
        st.success(f"Đã phân tích. {llm.usage_summary()}")
        for x in warnings:
            st.warning(x)
    rows = analysis.tactics(db, project)
    all_facts = facts.all_facts(db, project)
    if all_facts:
        st.dataframe(pd.DataFrame([{"Mã": f["id"], "Đối thủ": f["competitor"], "Loại": f["kind"], "Sự kiện": f["content"]}
                                   for f in all_facts]), hide_index=True, alt="Sự kiện về đối thủ")
    if not rows:
        st.info("Chưa phân tích đối thủ.", icon=":material/info:")
        return
    st.dataframe(pd.DataFrame([{"Nhóm": r["grp"], "Nội dung": r["title"], "Dùng được": "Có" if r["usable"] else "Không",
                                "Cảnh báo / lý do": r["flag"]} for r in rows]),
                 hide_index=True, alt="Các đòn cạnh tranh")
    if st.button("Lập file Word và Excel", icon=":material/table_view:"):
        for f in cr.write_all(paths.project(project) / "B2_chien_luoc", db, project):
            _download(f)


def _profiles(db, paths) -> None:
    st.markdown("**Hồ sơ đối thủ (dùng chung mọi dự án)**")
    ask = st.checkbox("Nhờ Claude phân tích điểm mạnh, yếu (chỉ đối thủ có tin mới mới tốn token)", key="rival_ask")
    if st.button("Lập Hồ sơ đối thủ", icon=":material/badge:"):
        try:
            if ask:
                from kaiwos.llm import make_client

                llm = make_client(settings())
                llm.step, llm.project, llm.on_usage = "compete_profile", None, db.add_llm_usage
                with st.spinner("Đang phân tích…"):
                    n = tong_hop.analyse_competitors(db, llm)
                st.success(f"Đã phân tích {n} đối thủ. {llm.usage_summary()}" if n else
                           "Không có tin mới: dùng lại kết quả đã lưu, không tốn token.")
            _download(tong_hop.competitor_book(paths.output / "_kho" / "tong_hop", db))
        except Exception as e:  # noqa: BLE001 - hết hạn đăng nhập, mất mạng: hiện lỗi thay vì sập trang
            st.error(f"{type(e).__name__}: {e}")


def _plans(db, paths, project: str) -> None:
    from kaiwos.plans.cli import execute

    boq, cost = project_file(project, "bang_ke.xlsx"), project_file(project, "gia_von.xlsx")
    found = lambda f: "có" if f.is_file() else "chưa có"
    st.caption(f"Lấy từ `{boq.parent}`: bảng kê `bang_ke.xlsx` ({found(boq)}, không bắt buộc), giá vốn `gia_von.xlsx` "
               f"({found(cost)}; dùng được bảng tính lãi có sheet Cal và P&L).")
    use_llm = st.checkbox("Nhờ Claude viết cách viết hồ sơ (10 lượt gọi)", key="plan_llm")
    stuck = db.conn.execute("SELECT created_at FROM plan_runs WHERE project=? AND done=0", (project,)).fetchone()
    fresh = bool(stuck) and st.checkbox(f"Bỏ lượt đang dở ({stuck['created_at'][:16]}), lấy dữ liệu và cấu hình mới",
                                        key="plan_fresh")
    if st.button("Lập và so phương án", icon=":material/account_tree:"):
        llm = None
        if use_llm:
            from kaiwos.llm import make_client

            llm = make_client(settings())
            llm.step, llm.project, llm.on_usage = "plans_run", project, db.add_llm_usage
        with st.spinner("Đang lập phương án…"):
            out = execute(db, llm, paths, project, boq, cost, fresh=fresh)
        if out["pending"]:
            st.warning(out["pending"])
            return
        res = out["result"]
        label = "Baseline tạm" if res["provisional"] else "Phương án nên chọn"
        st.success(f"{out['plans']} phương án. {label}: {res['best'] or 'chưa có'}")
        for w in out["snapshot"]["warnings"]:
            st.warning(w)
        for f in out["files"]:
            _download(f)


def _statement(db, paths, project: str) -> None:
    from kaiwos.statement import build
    from kaiwos.statement.cli import TEMPLATES, project_name

    lacking = build.missing(db, project, TEMPLATES)
    for text in lacking:
        st.info(text)
    last = db.conn.execute("SELECT plans FROM plan_runs WHERE project=? AND done=1 ORDER BY id DESC LIMIT 1",
                           (project,)).fetchone()
    if last:
        names = {p["code"]: p["name"] for p in json.loads(last["plans"])}
        code = st.selectbox("Phương án của lượt mới nhất", list(names), format_func=lambda c: f"{c} – {names[c]}",
                            key="approve_code")
        if st.button("Duyệt phương án này", icon=":material/verified:"):
            st.success(f"Đã duyệt {build.approve(db, project, code)}")
    cot = st.text_input("Xác nhận cột của mẫu (chỉ khi được hỏi)", placeholder="1=stt,2=yeu_cau,3=chao")
    if st.button("Lập Tuyên bố đáp ứng", icon=":material/description:", disabled=bool(lacking)):
        try:
            out = build.make(db, project, TEMPLATES, paths.project(project) / "Tuyen_bo_dap_ung",
                             columns=cot or None, project_name=project_name(project))
        except ValueError as e:
            st.warning(str(e))
            return
        st.success(f"{out['rows']} yêu cầu: {out['failed']} không đáp ứng, {out['pending']} cần bổ sung")
        _download(out["docx"])
        _download(out["xlsx"])


def render(db, paths, project: str) -> None:
    kind = st.segmented_control("Kho", ["Thiết bị", "Tiêu chuẩn", "Đối chiếu", "Đối thủ"], default="Thiết bị", key="kho_kind")
    out = paths.project(project) / "B1_du_lieu"
    if kind == "Đối thủ":
        _compete(db, paths, project)
        _profiles(db, paths)
        return
    if kind == "Đối chiếu":
        _match(db, out, project)
        return
    if kind == "Tiêu chuẩn":
        st.caption("Nạp file ở tab Dữ liệu đầu vào (loại “Tiêu chuẩn”). Phiên bản chỉ được coi là đã xác nhận khi "
                   "người có thẩm quyền xác nhận ở mục bên dưới.")
        if st.button("Đọc file mới vào kho tiêu chuẩn", icon=":material/menu_book:"):
            _ingest(db, paths, "standards")
        if st.button("Tìm tiêu chuẩn công khai rồi đọc vào kho", icon=":material/travel_explore:",
                     help="Chỉ tải từ nơi phát hành (FAA, WMO, cơ quan Việt Nam). ICAO, ISO có bản quyền: bạn tự nạp."):
            _search(db, paths, "standards")
        _confirm_standard(db)
        device = st.text_input("Loại thiết bị", key="std_device", placeholder="ví dụ: cảm biến gió")
        rows = standards.clauses(db, device or None)
        if rows:
            st.dataframe(pd.DataFrame([{"#": r["id"], "Số hiệu": r["number"], "Điều khoản": r["clause"],
                                        "Loại thiết bị": r["device_type"], "Yêu cầu": r["requirement"],
                                        "Giá trị": r["value"], "Đơn vị": r["unit"], "Trang": r["page"]} for r in rows]),
                         hide_index=True, placeholder="—", alt="Điều khoản tiêu chuẩn theo loại thiết bị")
            _source(db, rows, "std_source")
        else:
            st.info("Chưa có điều khoản nào.", icon=":material/info:")
        if st.button("Lập file Kho_tieu_chuan.xlsx", icon=":material/table_view:"):
            _download(report.standard_book(out, db, project))
        return

    st.caption("Nạp datasheet, manual ở tab Dữ liệu đầu vào (loại “Thiết bị”).")
    if st.button("Đọc file mới vào kho thiết bị", icon=":material/memory:"):
        _ingest(db, paths, "equipment")
    with st.expander("Tìm datasheet công khai trên mạng", icon=":material/travel_explore:"):
        device = st.text_input("Loại thiết bị", key="eq_find_device", placeholder="ví dụ: cảm biến tầm nhìn")
        vendor = st.text_input("Hãng (cách nhau bằng dấu ;, để trống thì tìm các hãng quen)", key="eq_find_vendor")
        if st.button("Tìm datasheet trên mạng rồi đọc vào kho", icon=":material/search:"):
            _search(db, paths, "equipment", device=device.strip() or "tất cả loại cảm biến AWOS",
                    vendors=[v.strip() for v in vendor.split(";") if v.strip()] or None)
    c1, c2, c3 = st.columns(3)
    rows = equipment.find(db, c1.text_input("Hãng", key="eq_vendor") or None,
                          c2.text_input("Model", key="eq_model") or None,
                          c3.text_input("Thông số", key="eq_name", placeholder="accuracy") or None)
    if rows:
        st.dataframe(pd.DataFrame([{"#": r["id"], "Trạng thái": STATUS_VI[r["status"]], "Hãng": r["vendor"],
                                    "Model": r["model"], "Phiên bản": r["version"], "Thông số": r["name"],
                                    "Giá trị": r["value"], "Đơn vị": r["unit"], "Điều kiện đo": r["condition"],
                                    "Trang": r["page"]} for r in rows]),
                     hide_index=True, placeholder="—", alt="Thông số thiết bị tìm được")
        _source(db, rows, "eq_source")
    else:
        st.info("Chưa có thông số nào khớp.", icon=":material/info:")
    if st.button("Lập file Kho_thiet_bi.xlsx", icon=":material/table_view:"):
        _download(report.equipment_book(out, db, project))
    if st.button("Lập Danh mục cảm biến (mỗi model một dòng, không tốn token)", icon=":material/list_alt:"):
        _download(tong_hop.sensor_book(paths.output / "_kho" / "tong_hop", db))
