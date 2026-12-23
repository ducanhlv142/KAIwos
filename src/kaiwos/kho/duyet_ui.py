"""Hai biểu mẫu cho người: duyệt dòng đối chiếu còn "Chưa rõ", và nhập phần giá còn thiếu."""
from __future__ import annotations

import streamlit as st

from kaiwos.match import reviews
from kaiwos.plans.engine import EQUIPMENT
from kaiwos.pricing import manual, records


def _label(row: dict) -> str:
    return f"{row['code']} · {row['model'] if row['model_id'] else 'cam kết chung'} · {row['requirement'][:90]}"


def review_form(db, project: str, rows: list[dict], reqs: list[dict]) -> None:
    """rows: các dòng của ma trận."""
    todo = [r for r in rows if not r["reviewer"] and r["result"] in reviews.OPEN
            and (r["model_id"] or r["device_type"] not in EQUIPMENT)]
    done = [r for r in rows if r["reviewer"]]
    lost = reviews.orphans(db, project, reqs)
    if lost:
        with st.expander(f"{len(lost)} kết quả duyệt cũ không còn khớp yêu cầu nào, cần duyệt lại", icon=":material/warning:"):
            st.caption("Tài liệu được đọc lại hoặc đã đổi nội dung. Hệ thống không tự áp kết quả cũ vì có thể đã là yêu cầu khác.")
            st.table([{"Yêu cầu lúc duyệt": o["requirement"] or "", "Model": o["model"] or "cam kết chung",
                       "Kết luận": "Đạt" if o["result"] == "DAT" else "Không đạt", "Căn cứ": o["basis"],
                       "Người duyệt": o["reviewer"]} for o in lost])
    with st.expander(f"Duyệt dòng chương trình không tự kết luận được ({len(todo)} dòng, đã duyệt {len(done)})",
                     icon=":material/fact_check:"):
        st.caption("Dòng “Không đạt” theo datasheet không duyệt tay được. HSMT đổi câu chữ hoặc ngưỡng thì phải duyệt lại.")
        by = {_label(r) + f" · #{i}": r for i, r in enumerate(todo)}
        with st.form("review", border=False):
            pick = st.multiselect("Các dòng cùng một kết luận", list(by), key="rv_rows", placeholder="chọn một hoặc nhiều dòng")
            result = st.radio("Kết luận", ["Đạt", "Không đạt"], horizontal=True, key="rv_result")
            basis = st.text_input("Căn cứ (chỉ lưu nội bộ)", key="rv_basis", placeholder="ví dụ: thư hãng ngày 20/12, trang 3")
            who = st.text_input("Người duyệt", key="rv_who")
            offer = st.text_input("Nội dung chào ghi vào Tuyên bố đáp ứng (để trống nếu chưa có)", key="rv_offer")
            proof = st.text_input("Tài liệu chứng minh ghi vào Tuyên bố đáp ứng (để trống nếu chưa có)", key="rv_proof")
            go = st.form_submit_button("Ghi kết quả duyệt", icon=":material/verified:")
        if go:
            try:
                if not pick:
                    raise ValueError("Chưa chọn dòng nào")
                for x in pick:
                    reviews.save(db, project, by[x]["req"], by[x]["model_id"], "DAT" if result == "Đạt" else "KHONG_DAT",
                                 basis=basis, reviewer=who, offer=offer, proof=proof, current=by[x]["result"])
            except ValueError as e:
                st.error(str(e))
            else:
                st.rerun()
        if done:
            back = st.selectbox("Bỏ duyệt", done, index=None, format_func=_label, key="rv_undo", placeholder="chọn một dòng")
            if st.button("Bỏ kết quả duyệt này", icon=":material/undo:", disabled=back is None):
                reviews.remove(db, project, back["req"], back["model_id"])
                st.rerun()


def _choice(label: str, options: dict, key: str):
    return st.selectbox(label, list(options), index=None, format_func=options.get, key=key, placeholder="chưa rõ")


def price_form(db, prices: list[dict]) -> None:
    """prices: kết quả records.evaluate; chỉ hiện ô còn trống của mức giá được chọn."""
    weak = [p for p in prices if p["status"] == "THAM_KHAO"]
    if not weak:
        return
    with st.expander(f"Bổ sung thông tin còn thiếu ({len(weak)} mức giá)", icon=":material/edit_note:"):
        st.caption("Chỉ điền điều có căn cứ. Không sửa được con số giá; ô đã có dữ liệu không bị ghi đè.")
        p = st.selectbox("Mức giá", weak, index=None, key="pf_pick", placeholder="chọn một mức giá", format_func=lambda x: (
            f"#{x['id']} · {x['item_name'][:60]} · {x['price_orig']:,.0f} {x['currency'] or '?'}"))
        if p is None:
            return
        st.markdown(f"**Trích nguồn:** {p['evidence']}")
        n, inc, values, yn = p["id"], records.includes_of(p), {}, {True: "Có", False: "Không"}
        with st.form(f"price_{n}", border=False):
            left, right = st.columns(2)
            with left:
                for k in ("vendor", "model", "currency", "unit"):
                    if p[k] in (None, ""):
                        values[k] = st.text_input(manual.LABELS[k].capitalize(), key=f"pf_{k}_{n}")
                if not (p["price_date"] or p["year"]):
                    day = st.date_input("Thời điểm của giá", value=None, key=f"pf_day_{n}", format="DD/MM/YYYY")
                    values["price_date"] = day.isoformat() if day else None
            with right:
                if not p["scope_level"]:
                    values["scope_level"] = _choice("Giá là của", records.SCOPE_LEVELS, f"pf_scope_{n}")
                if p["vat_included"] is None:
                    values["vat_included"] = _choice("Đã gồm VAT", yn, f"pf_vat_{n}")
                for k in ("phu_kien", "lap_dat"):
                    if inc[k] is None:
                        values[k] = _choice(f"Gồm {records.INCLUDE_KEYS[k]}", yn, f"pf_{k}_{n}")
            checked = p["confidence"] == "Thấp" and st.checkbox(
                "Tôi đã đối chiếu con số này với bản gốc", key=f"pf_ok_{n}",
                help="Trích dẫn chưa khớp nguyên văn (thường do OCR bảng scan) nên giá chưa được dùng để tính.")
            who = st.text_input("Người nhập", key="pf_who")
            basis = st.text_input("Căn cứ", key="pf_basis", placeholder="ví dụ: phụ lục 2 hợp đồng, trang 4")
            go = st.form_submit_button("Lưu phần bổ sung", icon=":material/save:")
        if go:
            try:
                if not manual.fill(db, n, values, who=who, basis=basis, verified=checked):
                    raise ValueError("Chưa điền ô nào")
            except ValueError as e:
                st.error(str(e))
            else:
                st.rerun()
