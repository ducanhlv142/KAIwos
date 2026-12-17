"""Nạp một tài liệu vào kho: đọc theo trang, chia đoạn (không cắt bỏ), nhớ đã đọc tới đâu để chạy tiếp.

Số trang của mỗi trích dẫn do CODE tìm trong tài liệu, không lấy theo lời LLM.
"""
from __future__ import annotations

import json
import re
import shutil
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from kaiwos.db import Database
from kaiwos.db.database import sha256_file
from kaiwos.llm import LLMClient, LLMError
from kaiwos.readers import read_any

SUPPORTED = {".pdf", ".docx", ".txt", ".md", ".html", ".htm"}
CHUNK_CHARS = 20000


@dataclass
class IngestReport:
    documents: int = 0
    params: int = 0
    clauses: int = 0
    skipped: list[str] = field(default_factory=list)      # đã nạp xong từ trước
    pending: list[str] = field(default_factory=list)      # dừng vì giới hạn: đọc tới trang nào
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def squash(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s or "")).strip().lower()


def page_texts(doc) -> list[tuple[int, str]]:
    """[(số trang, chữ kèm các bảng của trang)] – bảng thông số trong datasheet hay nằm ngoài dòng chữ."""
    tables: dict[int, list[str]] = {}
    loose: list[str] = []
    for t in doc.tables:
        text = "\n".join(" | ".join(r) for r in t.rows)
        if t.page:
            tables.setdefault(t.page, []).append(text)
        elif not t.sheet:          # bảng Excel đã nằm sẵn trong chữ của trang
            loose.append(text)
    out = [(p.number, "\n".join([p.text, *tables.get(p.number, [])])) for p in doc.pages]
    if loose and out:
        out[-1] = (out[-1][0], "\n".join([out[-1][1], *loose]))
    return out


def chunks(pages: list[tuple[int, str]], size: int = CHUNK_CHARS) -> list[list[tuple[int, str]]]:
    """Gom trang thành đoạn; trang quá dài (VD file HTML) được cắt nhỏ, mọi phần đều được đọc."""
    out, cur, n = [], [], 0
    for number, text in pages:
        for i in range(0, max(len(text), 1), size):
            part = text[i:i + size]
            if cur and n + len(part) > size:
                out.append(cur)
                cur, n = [], 0
            cur.append((number, part))
            n += len(part)
    if cur:
        out.append(cur)
    return out


def locate(quote: str | None, pages: list[tuple[int, str]]) -> int | None:
    q = squash(quote)
    if len(q) < 4:
        return None
    return next((n for n, text in pages if q in squash(text)), None)


def files_in(folders: list[Path]) -> list[Path]:
    return [f for d in folders if Path(d).is_dir() for f in sorted(Path(d).rglob("*"))
            if f.is_file() and f.suffix.lower() in SUPPORTED]


def ingest(db: Database, llm: LLMClient, kind: str, folders: list[Path], kho_dir: Path, prompt: str, save,
           *, max_chunks: int | None = None, chunk_chars: int = CHUNK_CHARS, urls: dict | None = None,
           on_new=None) -> IngestReport:
    """save(document_id, dữ_liệu_LLM, trang) -> số dòng đã lưu. max_chunks: ngân sách đoạn cho cả lượt."""
    rep, used, urls = IngestReport(), 0, urls or {}
    seen: set[str] = set()
    for f in files_in(folders):
        sha = sha256_file(f)
        if sha in seen:
            continue
        seen.add(sha)
        row = db.conn.execute("SELECT * FROM documents WHERE kind=? AND sha256=?", (kind, sha)).fetchone()
        if row and row["done"]:
            rep.skipped.append(f.name)
            continue
        try:
            if row:
                stored = Path(row["file_path"])
            elif Path(kho_dir).resolve() in f.resolve().parents:
                stored = f
            else:
                stored = Path(kho_dir) / f"{sha[:8]}_{f.name}"      # giữ bản gốc để mở đúng trang sau này
                stored.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, stored)
            doc = read_any(stored)
            pages = page_texts(doc)
            if not any(t.strip() for _, t in pages):
                raise ValueError("không đọc được chữ (file rỗng hoặc scan không OCR được)")
        except Exception as e:  # noqa: BLE001
            rep.errors.append(f"{f.name}: {e}")
            continue
        if row is None:
            url = urls.get(f.resolve())
            src = db.add_source(url=url, file_path=str(f), raw_path=str(stored), kind=kind, sha256=sha)
            with db._tx() as c:       # OR IGNORE: một lượt chạy khác (bấm nút hai lần) có thể vừa ghi cùng tài liệu
                c.execute("INSERT OR IGNORE INTO documents(kind,sha256,source_id,title,file_path,url,pages,warnings,added_at) "
                          "VALUES (?,?,?,?,?,?,?,?,?)",
                          (kind, sha, src, f.name, str(stored), url, len(pages), "; ".join(doc.warnings),
                           datetime.now().isoformat(timespec="seconds")))
            row = db.conn.execute("SELECT * FROM documents WHERE kind=? AND sha256=?", (kind, sha)).fetchone()
            if row["done"]:
                rep.skipped.append(f.name)
                continue
        rep.warnings += [f"{f.name}: {w}" for w in doc.warnings]
        todo = [c for c in chunks(pages, chunk_chars) if c[-1][0] >= row["next_page"]]
        complete = True
        for i, chunk in enumerate(todo):
            if max_chunks is not None and used >= max_chunks:
                complete = False
                break
            body = "\n".join(f"[Trang {n}]\n{t}" for n, t in chunk)
            try:
                data = llm.complete_json(prompt.replace("{source}", f.name).replace("{text}", body), max_tokens=8000)
                if not isinstance(data, dict):
                    raise LLMError("LLM không trả về object JSON")
            except LLMError as e:
                rep.errors.append(f"{f.name} (trang {chunk[0][0]}–{chunk[-1][0]}): {e}")
                complete = False
                break
            used += 1
            n = save(row["id"], data, pages)
            if kind == "thiet_bi":
                rep.params += n
            else:
                rep.clauses += n
            nxt = todo[i + 1][0][0] if i + 1 < len(todo) else chunk[-1][0] + 1
            db.conn.execute("UPDATE documents SET next_page=? WHERE id=?", (nxt, row["id"]))
            db.conn.commit()
        if complete:
            db.conn.execute("UPDATE documents SET done=1 WHERE id=?", (row["id"],))
            db.conn.commit()
            rep.documents += 1
            if on_new:
                on_new(row["id"], doc)
        else:
            nxt = db.conn.execute("SELECT next_page FROM documents WHERE id=?", (row["id"],)).fetchone()[0]
            rep.pending.append(f"{f.name}: mới đọc tới trang {max(nxt - 1, 0)}/{len(pages)}; chạy lại lệnh để đọc tiếp")
    return rep


def set_meta(db: Database, document_id: int, values: dict) -> None:
    """Gộp thông tin cấp tài liệu: giữ giá trị đã có, chỉ bù chỗ trống."""
    old = json.loads(db.conn.execute("SELECT meta FROM documents WHERE id=?", (document_id,)).fetchone()[0] or "{}")
    new = {**{k: v for k, v in values.items() if v}, **{k: v for k, v in old.items() if v}}
    db.conn.execute("UPDATE documents SET meta=? WHERE id=?", (json.dumps(new, ensure_ascii=False), document_id))


def documents(db: Database, kind: str) -> list[dict]:
    out = []
    for r in db.conn.execute("SELECT * FROM documents WHERE kind=? ORDER BY id", (kind,)):
        d = dict(r)
        d["meta"] = json.loads(d["meta"] or "{}")
        out.append(d)
    return out


def page_image(db: Database, document_id: int, page: int) -> bytes | None:
    """Ảnh PNG của đúng trang nguồn (chỉ PDF)."""
    row = db.conn.execute("SELECT file_path FROM documents WHERE id=?", (document_id,)).fetchone()
    path = Path(row["file_path"]) if row else None
    if not path or path.suffix.lower() != ".pdf" or not path.is_file() or not page:
        return None
    import pymupdf

    with pymupdf.open(path) as doc:
        return doc[page - 1].get_pixmap(dpi=110).tobytes("png") if 0 < page <= len(doc) else None
