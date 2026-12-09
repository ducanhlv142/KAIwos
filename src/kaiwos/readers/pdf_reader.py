from __future__ import annotations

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


def _ocr_page(page, lang: str) -> tuple[str, float | None]:
    """OCR bằng PyMuPDF (render) + Tesseract; không cần poppler."""
    import io

    import pytesseract
    from PIL import Image

    pix = page.get_pixmap(dpi=300)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    data = pytesseract.image_to_data(img, lang=lang, output_type=pytesseract.Output.DICT)
    words = [w for w in data["text"] if w.strip()]
    confs = [float(c) for c, w in zip(data["conf"], data["text"]) if w.strip() and float(c) >= 0]
    text = pytesseract.image_to_string(img, lang=lang)
    return text, (sum(confs) / len(confs) if confs and words else None)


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
