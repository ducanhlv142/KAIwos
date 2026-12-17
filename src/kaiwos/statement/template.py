"""Thao tác trên file mẫu: nhận cột, thay dòng bảng, xoá dấu vết dự án cũ. Giữ nguyên định dạng của mẫu."""
from __future__ import annotations

import re
from copy import deepcopy

from docx.enum.text import WD_COLOR_INDEX
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

FIELDS = ("stt", "yeu_cau", "chao", "model", "tai_lieu", "ket_qua")
_HEADERS = (("ket_qua", r"mức độ|đánh giá|kết luận|tuân thủ|^đáp ứng( / không đáp ứng)?$"),
            ("tai_lieu", r"tài liệu|chứng minh|dẫn chiếu"), ("model", r"model|mã hiệu|hãng"),
            ("chao", r"chào|thông số.*(đề xuất|nhà thầu)|đáp ứng của"), ("yeu_cau", r"yêu cầu|hsmt|mời thầu"),
            ("stt", r"^(stt|tt|số tt|số thứ tự|số hiệu|mục)\b"))
_NUMBER = re.compile(r"^(\d+(\.\d+)*|[IVXL]+|[A-Z])[.)]?$")
CONTRACT = re.compile(r"\b\d+[\w\-]*/(?:\d{4}/)?(?:HĐ|HD|QĐ)[\wĐ\-/]*")
_LABEL = re.compile(r"(?:^|\n)\s*(?:Dự án|Gói thầu|Tên gói thầu|Tên dự án)\s*:?\s+([^\n–]{4,})")
MARK = "CẦN BỔ SUNG"


def rows_of(table: Table) -> list:
    return list(table.rows)


def header_size(table: Table) -> int:
    """Số dòng tiêu đề: tới trước dòng đầu tiên mở đầu bằng số thứ tự, hoặc dòng nhóm gộp cả hàng."""
    rows = rows_of(table)
    for i, row in enumerate(rows[1:], 1):
        cells = row.cells
        if _NUMBER.match(cells[0].text.strip()) or len({c._tc for c in cells}) == 1:
            return i
    return 1


def headers(table: Table) -> list[str]:
    n = header_size(table)
    cols = len(table.rows[0].cells)
    out = []
    for c in range(cols):
        parts = dict.fromkeys(" ".join(table.rows[r].cells[c].text.split()) for r in range(n))
        out.append(" / ".join(p for p in parts if p))
    return out


def guess(labels: list[str]) -> tuple[dict[int, str], list[str]]:
    """(cột -> trường, lý do chưa chắc). Nhận theo tiêu đề thật; tiêu đề con được xét trước tiêu đề gộp."""
    found: dict[int, str] = {}
    for i, label in enumerate(labels):
        for part in reversed(label.lower().split(" / ")):
            field = next((f for f, p in _HEADERS if re.search(p, part)), None)
            if field:
                found[i] = field
                break
    doubts = [f"cột {i + 1} '{t}' không rõ là gì" for i, t in enumerate(labels) if t and i not in found]
    for field in FIELDS:
        if list(found.values()).count(field) > 1:
            doubts.append(f"có hai cột cùng giống '{field}'")
    doubts += [f"không thấy cột '{f}'" for f in ("yeu_cau", "chao") if f not in found.values()]
    return found, doubts


def parse_columns(text: str, width: int) -> dict[int, str]:
    out = {}
    for bit in text.split(","):
        number, _, field = bit.partition("=")
        if not number.strip().isdigit() or not 1 <= int(number) <= width or field.strip() not in FIELDS:
            raise ValueError(f"--cot sai ở '{bit}': dạng <số cột>=<{'|'.join(FIELDS)}>")
        out[int(number) - 1] = field.strip()
    return out


def paragraphs(root) -> list[Paragraph]:
    return [Paragraph(p, None) for p in root.iter(qn("w:p"))]


def _set_runs(paragraph: Paragraph, text: str, highlight: bool) -> None:
    """Ghi vào run đầu (giữ font, cỡ chữ), bỏ các run và liên kết còn lại."""
    element = paragraph._p
    runs = [r for r in element.iter(qn("w:r"))]
    keep = deepcopy(runs[0].find(qn("w:rPr"))) if runs and runs[0].find(qn("w:rPr")) is not None else None
    for child in list(element):
        if child.tag != qn("w:pPr"):
            element.remove(child)
    run = paragraph.add_run(text)
    if keep is not None:
        run._r.insert(0, keep)
    if highlight:
        run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    elif run._r.rPr is not None:
        run.font.highlight_color = None


def set_cell(tc, text: str) -> None:
    ps = tc.findall(qn("w:p"))
    for extra in ps[1:]:
        tc.remove(extra)
    for nested in tc.findall(qn("w:tbl")):
        tc.remove(nested)
    _set_runs(Paragraph(ps[0], None), text, MARK in text)


def _clean_row(tr) -> None:
    for tag in ("w:vMerge", "w:tblHeader"):
        for el in list(tr.iter(qn(tag))):
            el.getparent().remove(el)


def replace_rows(table: Table, columns: dict[int, str], rows: list[dict]) -> None:
    """Bỏ toàn bộ dòng dữ liệu cũ, nhân bản dòng mẫu cho từng yêu cầu; dòng nhóm theo loại thiết bị nếu mẫu có."""
    n = header_size(table)
    body = rows_of(table)[n:]
    width = len(table.rows[0].cells)
    full = [r for r in body if len(r._tr.findall(qn("w:tc"))) == width]
    group = next((r for r in body if len(r._tr.findall(qn("w:tc"))) == 1), None)
    sample = deepcopy((full[0] if full else table.rows[n - 1])._tr)
    heading = deepcopy(group._tr) if group is not None else None
    for row in body:
        table._tbl.remove(row._tr)
    last = None
    for data in rows:
        if heading is not None and data["group"] != last:
            tr = deepcopy(heading)
            _clean_row(tr)
            set_cell(tr.findall(qn("w:tc"))[0], data["group"])
            table._tbl.append(tr)
            last = data["group"]
        tr = deepcopy(sample)
        _clean_row(tr)
        for i, tc in enumerate(tr.findall(qn("w:tc"))):
            set_cell(tc, data.get(columns.get(i, ""), ""))
        table._tbl.append(tr)


def _xml_parts(document):
    """Mọi phần XML có chữ: thân, đầu/chân trang, chú thích, ghi chú."""
    for part in document.part.package.iter_parts():
        element = getattr(part, "_element", None)
        if element is not None and "/word/" in str(part.partname):
            yield part, element


def package_text(document) -> str:
    out = []
    for _, root in _xml_parts(document):
        for p in root.iter(qn("w:p")):
            out.append("".join(t.text or "" for t in p.iter(qn("w:t"), qn("w:delText"), qn("w:instrText"))))
    props = document.core_properties
    out += [props.author or "", props.title or "", props.subject or "", props.last_modified_by or "",
            props.keywords or "", props.comments or ""]
    return "\n".join(x for x in out if x)


def strip_traces(document) -> int:
    """Xoá chữ đã xoá còn lưu (track changes), chú thích, thuộc tính file, ảnh trong thân (chữ ký, con dấu)."""
    body = document.element.body
    for tag in ("w:del", "w:moveFrom", "w:commentRangeStart", "w:commentRangeEnd", "w:commentReference"):
        for el in list(body.iter(qn(tag))):
            el.getparent().remove(el)
    for part, root in _xml_parts(document):
        if str(part.partname).endswith("comments.xml"):
            for child in list(root):
                root.remove(child)
    images = 0
    for tag in ("w:drawing", "w:pict", "w:object"):
        for el in list(body.iter(qn(tag))):
            el.getparent().remove(el)
            images += 1
    props = document.core_properties
    for name in ("author", "title", "subject", "last_modified_by", "keywords", "comments", "category"):
        setattr(props, name, "")
    return images


def old_strings(document, table: Table, columns: dict[int, str], extra: list[str]) -> list[str]:
    """Chuỗi của dự án cũ: tên dự án/gói thầu có nhãn, số hợp đồng, model trong bảng mẫu, danh sách người dùng khai."""
    text = package_text(document)
    found = list(extra) + CONTRACT.findall(text) + [m.strip(" .;") for m in _LABEL.findall(text)]
    for row in rows_of(table)[header_size(table):]:
        cells = row.cells
        for i, field in columns.items():
            value = " ".join(cells[i].text.split())
            if field == "model" and re.search(r"\d", value) and len(value) >= 4:
                found.append(value)
    return sorted({f for f in found if len(f) >= 4}, key=len, reverse=True)


def replace_text(document, mapping: dict[str, str]) -> None:
    """Thay ngay trong các run chứa chuỗi cũ, kể cả khi chuỗi bị cắt qua nhiều run."""
    for _, root in _xml_parts(document):
        for p in root.iter(qn("w:p")):
            for old, new in mapping.items():
                start = 0
                while True:
                    texts = list(p.iter(qn("w:t")))
                    whole = "".join(t.text or "" for t in texts)
                    at = whole.find(old, start)
                    if at < 0:
                        break
                    pos, placed = 0, False
                    for t in texts:
                        value = t.text or ""
                        lo, hi = max(at - pos, 0), min(at + len(old) - pos, len(value))
                        pos += len(value)
                        if lo >= hi:
                            continue
                        t.text = value[:lo] + ("" if placed else new) + value[hi:]
                        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                        if not placed and MARK in new and t.getparent().tag == qn("w:r"):
                            from docx.text.run import Run

                            Run(t.getparent(), None).font.highlight_color = WD_COLOR_INDEX.YELLOW
                        placed = True
                    start = at + len(new)
