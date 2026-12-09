"""Kho văn bản pháp luật: embedding đa ngôn ngữ (fastembed) + ChromaDB cục bộ."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from kaiwos.config import ROOT
from kaiwos.readers.document import Document

from .splitter import split_legal

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
Embedder = Callable[[list[str]], list[list[float]]]


def fastembed_embedder(model: str = MODEL, cache_dir: str | Path | None = None) -> Embedder:
    from fastembed import TextEmbedding

    m = TextEmbedding(model, cache_dir=str(cache_dir or ROOT / "data" / "models"))
    return lambda texts: [v.tolist() for v in m.embed(texts)]


def _tokens(s: str) -> set[str]:
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").replace("đ", "d")
    return {t for t in re.findall(r"[a-z0-9]+", s) if len(t) > 2}


@dataclass
class Hit:
    score: float
    text: str
    doc_no: str
    doc_title: str
    article: str
    clause: str
    page: int
    source_file: str

    def citation(self) -> str:
        loc = ", ".join(x for x in (f"Điều {self.article}" if self.article else "",
                                    f"khoản {self.clause}" if self.clause else "") if x)
        return f"{self.doc_title} ({self.doc_no})" + (f", {loc}" if loc else "") + f", trang {self.page}"


class LegalStore:
    def __init__(self, path: str | Path = "data/vectorstore", embedder: Embedder | None = None,
                 collection: str = "legal"):
        import chromadb

        self.client = chromadb.PersistentClient(path=str(path))
        self.col = self.client.get_or_create_collection(collection, metadata={"hnsw:space": "cosine"},
                                                        embedding_function=None)
        self._embedder, self._lazy = embedder, embedder is None

    @property
    def embed(self) -> Embedder:
        if self._embedder is None:
            self._embedder = fastembed_embedder()
        return self._embedder

    def add_document(self, doc: Document, *, doc_no: str, doc_title: str) -> int:
        """Nạp văn bản (thay thế bản cũ cùng số hiệu). Trả số chunk."""
        self.remove(doc_no)
        chunks = split_legal(doc)
        if not chunks:
            return 0
        texts = [f"{doc_title} – {c.label()}: {c.text}" for c in chunks]
        ids = [f"{doc_no}|{i}" for i in range(len(chunks))]
        metas = [{"doc_no": doc_no, "doc_title": doc_title, "article": c.article or "", "clause": c.clause or "",
                  "page": c.page, "source_file": doc.path.name, "raw": c.text} for c in chunks]
        self.col.add(ids=ids, embeddings=self.embed(texts), documents=texts, metadatas=metas)
        return len(chunks)

    def remove(self, doc_no: str) -> None:
        self.col.delete(where={"doc_no": doc_no})

    def doc_nos(self) -> list[str]:
        got = self.col.get(include=["metadatas"])
        return sorted({m["doc_no"] for m in got["metadatas"]})

    def count(self) -> int:
        return self.col.count()

    def search(self, query: str, k: int = 5, doc_no: str | None = None) -> list[Hit]:
        """Tìm ngữ nghĩa, rồi xếp lại có cộng điểm khớp từ khoá (bắt các cụm đặc thù như 'bảo đảm dự thầu')."""
        if self.count() == 0:
            return []
        n = min(max(k * 4, 20), self.count())
        res = self.col.query(query_embeddings=self.embed([query]), n_results=n,
                             where={"doc_no": doc_no} if doc_no else None,
                             include=["metadatas", "distances"])
        qt = _tokens(query)
        hits = []
        for meta, dist in zip(res["metadatas"][0], res["distances"][0]):
            overlap = len(qt & _tokens(meta["raw"])) / len(qt) if qt else 0.0
            hits.append(Hit(score=(1 - dist) + 0.3 * overlap, text=meta["raw"], doc_no=meta["doc_no"],
                            doc_title=meta["doc_title"], article=meta["article"], clause=meta["clause"],
                            page=meta["page"], source_file=meta["source_file"]))
        return sorted(hits, key=lambda h: -h.score)[:k]
