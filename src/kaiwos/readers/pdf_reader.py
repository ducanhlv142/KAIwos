from __future__ import annotations

import re
from pathlib import Path

from .document import Document, Page, Table

MIN_TEXT_CHARS = 25   # trang có ít hơn ngưỡng này coi như không có text -> OCR


def _configure_tesseract() -> None:
    """Tìm tesseract.exe (Windows không tự thêm vào PATH) và tessdata cục bộ của dự án."""
    import os
    import shutil

    import pytesseract

    if not shutil.which("tesseract"):
        for c in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                  r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
            if os.path.exists(c):
                pytesseract.pytesseract.tesseract_cmd = c
                break
    local = Path(__file__).resolve().parents[3] / "data" / "tessdata"
    if (local / "vie.traineddata").exists():
        os.environ.setdefault("TESSDATA_PREFIX", str(local))


def _ocr_available() -> bool:
    try:
        import pytesseract
        _configure_tesseract()
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


LOW_CONF = 75       # dưới ngưỡng này thử phát hiện trang bị xoay
MIN_OSD_CONF = 2.0  # độ tin cậy tối thiểu của Tesseract khi phát hiện hướng trang


def _ocr_image(img, lang: str) -> tuple[str, float | None]:
    import pytesseract

    data = pytesseract.image_to_data(img, lang=lang, output_type=pytesseract.Output.DICT)
    confs = [float(c) for c, w in zip(data["conf"], data["text"]) if w.strip() and float(c) >= 0]
    text = pytesseract.image_to_string(img, lang=lang)
    return text, (sum(confs) / len(confs) if confs else None)


def _detect_rotation(img) -> int:
    """Góc (theo chiều kim đồng hồ) cần xoay để trang đứng thẳng; 0 nếu không xác định được."""
    import pytesseract

    try:
        osd = pytesseract.image_to_osd(img, output_type=pytesseract.Output.DICT)
    except Exception:  # noqa: BLE001 - thiếu osd.traineddata hoặc trang quá ít chữ
        return 0
    return int(osd["rotate"]) % 360 if float(osd["orientation_conf"]) >= MIN_OSD_CONF else 0


MONEY = re.compile(r"\d{1,3}(?:[.,]\d{3}){2,}")   # số từ hàng triệu trở lên
LINE_PX = 200       # đoạn tối liên tục dài hơn mức này (ở 300 dpi) coi là đường kẻ bảng
TABLE_MARK = "[OCR lượt 2 – đã xoá đường kẻ bảng, bổ sung chữ/số bị sót ở lượt 1]"


def _long_runs(dark, width: int):
    """Mặt nạ các pixel nằm trong đoạn ngang tối liên tục dài >= width."""
    import numpy as np

    h, w = dark.shape
    if w < width:
        return np.zeros_like(dark)
    c = np.zeros((h, w + 1), np.int32)
    c[:, 1:] = dark.cumsum(1)
    start = (c[:, width:] - c[:, :-width]) == width          # vị trí bắt đầu một đoạn đủ dài
    n = start.shape[1]
    e = np.zeros((h, n + 1), np.int32)
    e[:, 1:] = start.cumsum(1)
    j = np.arange(w)
    return (e[:, np.minimum(j + 1, n)] - e[:, np.clip(j - width + 1, 0, n)]) > 0


def _without_table_lines(img):
    """Trả ảnh đã xoá đường kẻ nếu trang có bảng (>= 3 đường ngang và >= 3 đường dọc), ngược lại None."""
    import numpy as np
    from PIL import Image

    a = np.array(img.convert("L"))
    dark = a < 170
    hor, ver = _long_runs(dark, LINE_PX), _long_runs(dark.T, LINE_PX).T

    def count(flags) -> int:                                    # gộp các pixel liền nhau thành một đường
        return int((flags[1:] & ~flags[:-1]).sum() + flags[0])

    if count(hor.any(axis=1)) < 3 or count(ver.any(axis=0)) < 3:
        return None
    a[hor | ver] = 255
    return Image.fromarray(a)


def _ocr_page(page, lang: str) -> tuple[str, float | None]:
    """OCR bằng PyMuPDF (render) + Tesseract; không cần poppler. Tự xoay trang bảng nằm ngang."""
    import io

    from PIL import Image

    pix = page.get_pixmap(dpi=300)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    text, conf = _ocr_image(img, lang)
    rotated = False
    if conf is None or conf < LOW_CONF:
        angle = _detect_rotation(img)
        if angle:
            turned = img.rotate(-angle, expand=True)                # PIL xoay ngược chiều kim đồng hồ
            t2, c2 = _ocr_image(turned, lang)
            if c2 is not None and (conf is None or c2 > conf):
                text, conf, img, rotated = t2, c2, turned, True
    # lượt 2 chỉ cho trang bảng đáng ngờ: bảng nằm ngang hoặc có số tiền
    cleaned = _without_table_lines(img) if rotated or MONEY.search(text) else None
    if cleaned is not None:
        extra, _ = _ocr_image(cleaned, lang)
        if extra.strip():
            text = f"{text.strip()}\n\n{TABLE_MARK}\n{extra.strip()}"
    return text, conf


def read_pdf(path: Path, ocr_lang: str = "vie+eng", extract_tables: bool = True) -> Document:
    import pymupdf as fitz

    doc = Document(path=path, kind="pdf")
    src = fitz.open(str(path))
    doc.metadata.update({k: v for k, v in (src.metadata or {}).items() if v})
    can_ocr = None
    for i, pg in enumerate(src, 1):
        text = pg.get_text().strip()
        if len(text) >= MIN_TEXT_CHARS:
            doc.pages.append(Page(i, text))
            continue
        if can_ocr is None:
            can_ocr = _ocr_available()
            if not can_ocr:
                doc.warnings.append("Có trang không có text nhưng chưa cài Tesseract nên chưa OCR được")
        if can_ocr:
            try:
                t, conf = _ocr_page(pg, ocr_lang)
                doc.pages.append(Page(i, t.strip(), ocr=True, ocr_confidence=conf))
                if conf is not None and conf < 70:
                    doc.warnings.append(f"Trang {i}: độ tin cậy OCR thấp ({conf:.0f}%)")
                continue
            except Exception as e:  # noqa: BLE001
                doc.warnings.append(f"Trang {i}: OCR lỗi ({e})")
        doc.pages.append(Page(i, text))
    doc.metadata["ocr_pages"] = [p.number for p in doc.pages if p.ocr]
    doc.metadata["empty_pages"] = [p.number for p in doc.pages if not p.text]

    if extract_tables:
        try:
            import pdfplumber

            with pdfplumber.open(str(path)) as pl:
                for i, pp in enumerate(pl.pages, 1):
                    for t in pp.extract_tables():
                        rows = [[(c or "").strip() for c in r] for r in t]
                        if rows:
                            doc.tables.append(Table(rows=rows, page=i))
        except Exception as e:  # noqa: BLE001
            doc.warnings.append(f"Không trích được bảng PDF: {e}")
    return doc
