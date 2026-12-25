"""Tab "Thiết bị & tiêu chuẩn": nạp, tra, mở đúng trang nguồn."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from kaiwos import tong_hop
from kaiwos.config import ROOT, settings
from kaiwos.kho import documents as docs
from kaiwos.compete.hang import VERDICT
from kaiwos.kho import equipment, report, standards, vendors
from kaiwos.match.compare import RESULT_VI
from kaiwos.pricing.records import STATUS_VI


def _ingest(db, paths, kind: str) -> None:
    from kaiwos.llm import make_client

    llm = make_client(settings())
    llm.step, llm.project, llm.on_usage = f"{kind}_ingest", None, db.add_llm_usage
    with st.spinner("Claude đang đọc tài liệu… (mỗi đoạn mất khoảng 1–2 phút)"):
        if kind == "equipment":
            rep = equipment.ingest(db, llm, [ROOT / "input" / "equipment", paths.kho_thiet_bi], paths.kho_thiet_bi,
                                   max_chunks=20)
        else:
            from kaiwos.legal import LegalStore

            rep = standards.ingest(db, llm, [ROOT / "input" / "standards", paths.kho_tieu_chuan],
                                   paths.kho_tieu_chuan, store=LegalStore(paths.vectorstore, collection="standards"),
                                   max_chunks=20)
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
        files = sorted(f for f in (ROOT / "input" / "project").glob("*") if f.suffix.lower() in {".pdf", ".docx", ".txt", ".md"})
        pick = st.selectbox("File trong input/project", files, index=None, format_func=lambda f: f.name, key="req_file")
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
    if st.button("Lập file Ma_tran_dap_ung_ky_thuat.xlsx", icon=":material/table_view:"):
        for f in mr.write_all(out, db, project):
            _download(f)


def _llm(db, step: str, project: str | None):
    from kaiwos.llm import make_client

    llm = make_client(settings())
    llm.step, llm.project, llm.on_usage = step, project, db.add_llm_usage
    return llm


def _run(db, step: str, project: str, text: str, work) -> None:
    """Chạy một việc có gọi Claude; lỗi (hết hạn đăng nhập, mất mạng) hiện ra thay vì sập trang."""
    try:
        llm = _llm(db, step, project)
        with st.spinner(text):
            done, notes = work(llm)
        st.success(f"{done} {llm.usage_summary()}")
        for x in notes:
            st.warning(x)
    except Exception as e:  # noqa: BLE001
        st.error(f"{type(e).__name__}: {e}")


def _money(v) -> str | None:
    return f"{v:,.0f}" if v else None


def _compete(db, paths, project: str) -> None:
    from kaiwos.compete import cli, hang
    from kaiwos.compete import report as cr

    st.caption("Mỗi gói bạn chọn một hãng để chào, các hãng sản xuất còn lại là đối thủ. So bằng số liệu trong datasheet, "
               "mỗi số có trang nguồn. Nhà thầu chỉ so về giá, xem mục Nhà thầu.")
    makers, saved = hang.makers(db), hang.mine_of(db, project)
    kinds = hang.types(db, project)
    if not kinds:
        st.info("Kho chưa có cảm biến nào: đọc datasheet ở mục Thiết bị, hoặc đọc BCNCKT ở mục Đối chiếu.", icon=":material/info:")
        return
    c1, c2, c3 = st.columns(3)
    makers = list(dict.fromkeys([*([saved] if saved else []), *makers]))
    mine = vendors.name(c1.selectbox("Hãng mình chào", makers, index=makers.index(saved) if saved else None, key=f"mine_{project}",
                                     placeholder="Chọn hãng cho gói này", accept_new_options=True,
                                     help="Chọn riêng cho từng dự án, đổi lúc nào cũng được. Đổi hãng thì bảng so tự đảo theo."))
    if mine != saved:
        hang.save_mine(db, project, mine)
        st.rerun()                                   # tab Luồng làm việc vẽ trước nên phải vẽ lại
    if not mine:
        st.info("Chưa chọn hãng mình chào cho gói này. Mục Đối chiếu cho biết thiết bị của từng hãng có đạt yêu cầu dự án không.",
                icon=":material/info:")
        return
    kind = c2.selectbox("Loại thiết bị", kinds, key=f"rival_kind_{project}")
    suggested = vendors.rivals(mine, kind)
    options = [v for v in dict.fromkeys([*suggested, *makers]) if vendors.company(v) != vendors.company(mine)]
    rivals = st.multiselect("Hãng đối thủ", options, default=suggested, key=f"rivals_{project}_{mine}_{kind}",
                            accept_new_options=True, help="Gõ thêm hãng khác nếu cần.")
    res = hang.compare_type(db, project, mine, kind, rivals=[vendors.name(v) for v in rivals])
    if res["models"]:
        pick = c3.selectbox("Model mình chào", res["models"], index=res["models"].index(res["model"]),
                            key=f"model_{project}_{mine}_{kind}")
        if pick != res["model"]:
            hang.save_model(db, project, mine, kind, pick)
            st.rerun()
    else:
        c3.selectbox("Model mình chào", ["Kho chưa có datasheet"], disabled=True, key=f"model_none_{project}_{mine}_{kind}")

    have = [v for v in res["rivals"] if v not in res["no_data"]]
    if res["no_data"]:
        st.caption(f"Chưa có datasheet {kind} của: {', '.join(res['no_data'])}.")
    unread = len(standards.unread(db, kind))
    with st.container(horizontal=True, vertical_alignment="bottom"):
        limit = st.number_input("Số tài liệu tối đa mỗi lần tìm", 1, 20, 6, key="rival_limit", width=220)
        find = st.button("Tìm datasheet hãng đối thủ", icon=":material/travel_explore:", type="primary",
                         disabled=not res["no_data"], help="Gọi Claude tìm trên mạng, tải tài liệu công khai rồi đọc vào kho. "
                         "Hãng đã có datasheet thì không tìm lại.")
        price = st.button("Tìm giá công khai", icon=":material/payments:", disabled=not have,
                          help="Gọi Claude. Không thấy giá công khai thì để trống.")
        limits = st.button(f"Đọc ngưỡng tiêu chuẩn ({unread} điều khoản)", icon=":material/rule:", disabled=not unread,
                           help="Gọi Claude một lần cho loại thiết bị này, các lần so sau dùng lại.")
    if find:
        def work(llm):
            notes, n = cli.find_datasheets(db, llm, paths, res["no_data"], kind, int(limit))
            return f"Thêm {n} thông số.", notes
        _run(db, "rival_datasheets", project, "Đang tìm và đọc datasheet… mỗi tài liệu mất khoảng 1–2 phút", work)
        res = hang.compare_type(db, project, mine, kind, rivals=res["rivals"])
    if price:
        items = [f"{v} {m}" for v in have for m in hang.models(db, v, kind)[:3]]

        def work(llm):
            notes, n = cli.find_prices(db, llm, paths, project, items, int(limit))
            return f"Thêm {n} mức giá.", notes
        _run(db, "rival_prices", project, "Đang tìm giá công khai…", work)
        res = hang.compare_type(db, project, mine, kind, rivals=res["rivals"])
    if limits:
        _run(db, "standard_limits", project, "Đang đọc ngưỡng trong tiêu chuẩn…",
             lambda llm: (f"Đã đọc {standards.read_limits(db, llm, kind)} điều khoản.", []))
        res = hang.compare_type(db, project, mine, kind, rivals=res["rivals"])
    _comparison(res, mine)
    if st.button("Lập file So_sanh_doi_thu.xlsx", icon=":material/table_view:", help="Đủ mọi loại thiết bị, không gọi Claude."):
        try:
            _download(cr.write_compare(paths.project(project) / "B2_chien_luoc", db, project))
        except ValueError as e:
            st.warning(str(e))
    _tactics(db, paths, project)


def _comparison(res: dict, mine: str) -> None:
    """Bảng so kỹ thuật, điểm hơn, điểm kém, giá."""
    have = [v for v in res["rivals"] if v not in res["no_data"]]
    title = f"{mine} {res['model'] or ''}".strip()
    known = [r for r in res["rows"] if r["mine"]["result"] not in (None, "CHUA_RO") or any(x is not None for x in r["verdicts"].values())]
    every = st.toggle(f"Hiện cả {len(res['rows']) - len(known)} dòng chưa so được", key="cmp_every",
                      disabled=len(known) == len(res["rows"])) or not known
    table = []
    for r in res["rows"] if every else known:
        line = {"So theo": r["source"], "Thông số": r["title"], "Cần đạt": r["need"] or None, title: r["mine"]["text"] or None,
                "Mình đạt?": RESULT_VI.get(r["mine"]["result"])}
        for v in have:
            line[v] = " · ".join(x for x in (r["rivals"][v]["model"], r["rivals"][v]["text"]) if x) or None
            line[f"So với {v}"] = VERDICT[r["verdicts"][v]]
        line["Lý do"] = next((x for x in r["reasons"].values() if x), None) or r["mine"]["reason"] or None
        table.append(line)
    if table:
        narrow = {c: st.column_config.TextColumn(width="medium") for c in ("Thông số", "Cần đạt", title, *have, "Lý do")}
        st.dataframe(pd.DataFrame(table), hide_index=True, placeholder="—", key=f"cmp_{res['device_type']}", column_config=narrow,
                     alt=f"So kỹ thuật {res['device_type']} của {title} với hãng đối thủ")
    else:
        st.info("Chưa có số liệu để so loại thiết bị này.", icon=":material/info:")
    left, right = st.columns(2)
    with left:
        st.markdown(f"**Mình hơn ({len(res['strengths'])})**")
        for x in res["strengths"]:
            st.markdown(f"- {_plain(x['text'])}")
            st.caption(_plain(x["basis"]))
        if not res["strengths"]:
            st.caption("Chưa có điểm nào đủ bằng chứng." if have else "Cần datasheet hãng đối thủ.")
    with right:
        st.markdown(f"**Mình kém, cần xử lý ({len(res['weaknesses'])})**")
        for x in res["weaknesses"]:
            st.markdown(f"- {_plain(x['text'])}")
            st.caption(_plain(f"{x['action']}. Nguồn: {x['basis']}"))
        if not res["weaknesses"]:
            st.caption("Chưa thấy từ số liệu đang có.")
    st.markdown("**Giá thiết bị**")
    lines = [{"Hãng": v, "Model": p.get("model"), "Hạng mục": p.get("item"), "Giá gốc": p.get("price"), "Người bán": p.get("seller"),
              "Quy ra VNĐ": _money(p.get("price_vnd")), "Loại giá": p.get("kind"), "Ngày/năm": str(p.get("date") or "") or None,
              "Nguồn": p.get("source")} for v in [mine, *have] for p in res["prices"][v] or [{}]]
    st.dataframe(pd.DataFrame(lines), hide_index=True, placeholder="—", key=f"price_{res['device_type']}",
                 alt="Giá thiết bị của mình và của hãng đối thủ, trống là chưa có giá")


def _plain(text: str) -> str:
    """Chữ từ datasheet không được hiểu thành định dạng (dấu ~, *, $)."""
    for ch in "\\*_~`$[]":
        text = text.replace(ch, "\\" + ch)
    return text


def _tactics(db, paths, project: str) -> None:
    from kaiwos.compete import analysis, cli
    from kaiwos.compete import report as cr

    with st.expander("Cách cạnh tranh", icon=":material/swords:"):
        st.caption("Claude đọc kết quả so ở trên (mọi loại thiết bị), giá nhà thầu và yêu cầu dự án để đề xuất cách viết hồ sơ hợp pháp.")
        if st.button("Phân tích cách cạnh tranh (gọi Claude)", icon=":material/play_arrow:"):
            _run(db, "compete_run", project, "Đang phân tích…",
                 lambda llm: ("Đã phân tích.", cli.analyse(db, llm, paths, project)[0]))
        rows = analysis.tactics(db, project)
        if not rows:
            old = analysis.outdated(db, project)
            st.caption(f"Phân tích đang lưu làm khi chào {old}, không dùng cho hãng đang chọn. Bấm nút trên để phân tích lại."
                       if old else "Chưa phân tích.")
            return
        st.dataframe(pd.DataFrame([{"Nhóm": r["grp"], "Đối thủ": r["competitor"], "Nội dung": r["title"],
                                    "Dùng được": "Có" if r["usable"] else "Không", "Cảnh báo / lý do": r["flag"]} for r in rows]),
                     hide_index=True, placeholder="—", alt="Các cách cạnh tranh")
        if st.button("Lập file Chien_luoc_canh_tranh.docx", icon=":material/description:"):
            for f in cr.write_all(paths.project(project) / "B2_chien_luoc", db, project):
                _download(f)


def _bidders(db, paths, project: str) -> None:
    from kaiwos.compete import cli, nha_thau

    st.caption("Nhà thầu chỉ so về giá, lấy từ các gói đã trúng. Thông tin giá ít khi công khai nên ô trống là chưa tìm được.")
    everyone = st.toggle("Gộp mọi dự án", value=True, key="bidder_all")
    rows = nha_thau.packages(db, None if everyone else project)
    if rows:
        st.dataframe(pd.DataFrame([{"Nhà thầu": r["name"], "Số gói": r["won"], "Giá trúng thấp nhất": _money(r["low"]),
                                    "Giá trúng cao nhất": _money(r["high"]), "Mức giảm (trung vị)":
                                    f"{r['cut']:.1%}" if r["cut"] is not None else None, "Gói gần nhất": r["last"] or None}
                                   for r in nha_thau.summary(rows)]), hide_index=True, placeholder="—", alt="So giá trúng của các nhà thầu")
        with st.expander(f"Các gói đã trúng ({len(rows)})", icon=":material/receipt_long:"):
            st.dataframe(pd.DataFrame([{"Nhà thầu": r["name"], "Gói": r["package"], "Giá gói": _money(r["package_price"]),
                                        "Giá trúng": _money(r["award_price"]), "Ngày": r["date"] or None, "Nguồn": r["source"]}
                                       for r in rows]), hide_index=True, placeholder="—", alt="Các gói thầu đã trúng và giá")
    else:
        st.info("Chưa có gói đã trúng nào: chạy bước B1 ở tab Luồng làm việc.", icon=":material/info:")
    names = st.text_input("Tìm giá của nhà thầu (cách nhau bằng dấu ;)", key="bidder_names")
    if st.button("Tìm giá trúng công khai (gọi Claude)", icon=":material/travel_explore:", disabled=not names.strip()):
        _run(db, "compete_search", project, "Đang tìm… mất vài phút",
             lambda llm: ("Xong.", cli.search_bidders(db, llm, paths, project, names.split(";"))))
    if rows and st.button("Lập file Gia_nha_thau.xlsx", icon=":material/table_view:"):
        _download(nha_thau.book(paths.output / "_kho" / "tong_hop", db))


def _plans(db, paths, project: str) -> None:
    from kaiwos.plans.cli import execute

    folder = ROOT / "input" / "project"
    st.caption("Lấy bảng kê `input/project/bang_ke.xlsx` (không bắt buộc) và giá vốn `input/project/gia_von.xlsx` (nếu có; dùng được bảng tính lãi có sheet Cal và P&L).")
    use_llm = st.checkbox("Nhờ Claude viết cách viết hồ sơ (10 lượt gọi)", key="plan_llm")
    if st.button("Lập và so phương án", icon=":material/account_tree:"):
        llm = None
        if use_llm:
            from kaiwos.llm import make_client

            llm = make_client(settings())
            llm.step, llm.project, llm.on_usage = "plans_run", project, db.add_llm_usage
        with st.spinner("Đang lập phương án…"):
            out = execute(db, llm, paths, project, folder / "bang_ke.xlsx", folder / "gia_von.xlsx")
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
    kind = st.segmented_control("Kho", ["Thiết bị", "Tiêu chuẩn", "Đối chiếu", "Đối thủ", "Nhà thầu"], default="Thiết bị", key="kho_kind")
    out = paths.project(project) / "B1_du_lieu"
    if kind == "Đối thủ":
        _compete(db, paths, project)
        return
    if kind == "Nhà thầu":
        _bidders(db, paths, project)
        return
    if kind == "Đối chiếu":
        _match(db, out, project)
        return
    if kind == "Tiêu chuẩn":
        st.caption("Nạp file ở tab Dữ liệu đầu vào (loại “Tiêu chuẩn”). Phiên bản chỉ được coi là đã xác nhận khi "
                   "người có thẩm quyền chạy `kaiwos standards confirm`.")
        if st.button("Đọc file mới vào kho tiêu chuẩn", icon=":material/menu_book:"):
            _ingest(db, paths, "standards")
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
    c1, c2, c3 = st.columns(3)
    rows = equipment.find(db, c1.text_input("Hãng", key="eq_vendor") or None,
                          c2.text_input("Model", key="eq_model") or None,
                          c3.text_input("Thông số", key="eq_name", placeholder="accuracy") or None)
    if any(r["vendor_by_doc"] for r in rows):
        st.caption("“Theo tài liệu”: dòng đó trong file không ghi hãng, hệ thống lấy hãng của cả tài liệu; chỉ để tham khảo.")
    if rows:
        st.dataframe(pd.DataFrame([{"#": r["id"], "Trạng thái": STATUS_VI[r["status"]], "Hãng": equipment.shown(r)["vendor"],
                                    "Model": equipment.shown(r)["model"],
                                    "Part number": r["part_number"], "Phiên bản": r["version"], "Thông số": r["name"],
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
