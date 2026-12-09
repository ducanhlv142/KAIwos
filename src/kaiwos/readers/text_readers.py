from __future__ import annotations

from pathlib import Path

from .document import Document, Page


def read_text_file(path: Path) -> Document:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1258", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeError:
            continue
    doc = Document(path=path, kind=path.suffix.lstrip(".").lower() or "txt",
                   pages=[Page(1, text)], metadata={"encoding": enc})
    if enc != "utf-8-sig":
        doc.warnings.append(f"Không phải UTF-8, đã giải mã bằng {enc}")
    return doc


def read_html(path: Path) -> Document:
    from bs4 import BeautifulSoup

    doc = read_text_file(path)
    soup = BeautifulSoup(doc.pages[0].text, "lxml")
    for t in soup(["script", "style"]):
        t.decompose()
    from .document import Table
    for tbl in soup.find_all("table"):
        rows = [[c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
                for tr in tbl.find_all("tr")]
        if rows:
            doc.tables.append(Table(rows=rows))
    doc.kind = "html"
    doc.metadata["title"] = soup.title.get_text(strip=True) if soup.title else ""
    doc.pages = [Page(1, soup.get_text("\n", strip=True))]
    return doc
