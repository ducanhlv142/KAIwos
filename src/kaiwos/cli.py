from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Optional

import typer

app = typer.Typer(help="KAIwos – AI Agent hỗ trợ đấu thầu AWOS (VTD)")
run_app = typer.Typer(help="Chạy agent")
app.add_typer(run_app, name="run")


@app.callback()
def main() -> None:
    """KAIwos CLI."""


@app.command()
def version() -> None:
    """In phiên bản."""
    from kaiwos import __version__
    typer.echo(__version__)


@run_app.command("agent1")
def run_agent1(
    project: str = typer.Option("AWOS-04", help="Tên dự án đang phân tích"),
    boq: Optional[Path] = typer.Option(None, help="Bảng kê khối lượng .xlsx (để dựng Bảng C)"),
    manual: Path = typer.Option(Path("input/manual"), help="Thư mục file tự tải về"),
    url: list[str] = typer.Option([], help="URL công khai cần thu thập (có thể lặp lại)"),
    no_llm: bool = typer.Option(False, help="Không gọi LLM: chỉ dựng bảng từ dữ liệu đã có trong DB"),
) -> None:
    """Agent 1 – giá hợp đồng AWOS: nạp dữ liệu, dựng Bảng A/B/C, xuất A1."""
    from kaiwos.agents.agent1 import Agent1
    from kaiwos.collectors.web import collect_urls
    from kaiwos.config import ROOT, settings
    from kaiwos.db import Database
    from kaiwos.llm import make_client

    cfg = settings()
    db = Database(ROOT / cfg.get("paths", {}).get("db", "data/kaiwos.db"))
    llm = None if no_llm else make_client(cfg)
    agent = Agent1(db, llm, cfg)
    if url and llm:
        sid = db.start_session(project, "agent1-web", agent.prompt_version)
        rep = collect_urls(db, llm, project, url, ROOT / "data/raw",
                           cfg.get("search", {}).get("request_delay_seconds", 3), agent.system_prompt, sid)
        db.end_session(sid, done=f"Web: {rep.fetched} trang, {rep.tenders} gói, {rep.unit_prices} đơn giá",
                       errors="; ".join(rep.errors + rep.blocked))
        typer.echo(f"Web: {rep.fetched} trang đọc được, {len(rep.blocked)} bị chặn/không dùng được")
        for b in rep.blocked:
            typer.echo(f"  ! {b}")
    res = agent.run(project, boq_path=boq, manual_dir=manual, output_root=ROOT / "output", as_of=date.today(),
                    ingest=not no_llm)
    typer.echo(res.summary)
    for w in res.warnings:
        typer.echo(f"CẢNH BÁO: {w}")
    for f in res.files:
        typer.echo(f"-> {f}")


@run_app.command("agent2")
def run_agent2(
    project: str = typer.Option("AWOS-04", help="Tên dự án đang phân tích"),
    project_dir: Path = typer.Option(Path("input/project"), help="Thư mục tài liệu dự án (K0, K1/BCNCKT, HSMT...)"),
    company_dir: Path = typer.Option(Path("input/company"), help="Thư mục hồ sơ năng lực công ty"),
    boq: Optional[Path] = typer.Option(None, help="Bảng kê khối lượng .xlsx (để báo bất thường)"),
) -> None:
    """Agent 2 – đánh giá gói thầu và đề xuất chiến lược (chỉ đánh giá, không viết hồ sơ dự thầu)."""
    from kaiwos.agents.agent2 import Agent2
    from kaiwos.config import ROOT, settings
    from kaiwos.db import Database
    from kaiwos.legal import LegalStore, Registry
    from kaiwos.llm import make_client
    from kaiwos.readers import read_any
    from kaiwos.readers.project import check_boq, find_project_files

    cfg = settings()
    files = [f for f in find_project_files(project_dir) if f.suffix.lower() in {".md", ".txt", ".pdf", ".docx"}]
    if any(f.name.lower().startswith("k1_") for f in files):        # K1 là bản chữ của BCNCKT -> bỏ PDF trùng
        files = [f for f in files if f.suffix.lower() != ".pdf"]
    files = [f for f in files if not f.name.lower().startswith("r1_")]
    if not files:
        typer.echo(f"Không có tài liệu dự án trong {project_dir}.")
        raise typer.Exit(1)
    company = [f for f in sorted(company_dir.glob("*")) if f.suffix.lower() in {".docx", ".pdf", ".md", ".txt", ".xlsx"}]         if company_dir.exists() else []
    anoms = check_boq(read_any(boq)).anomalies if boq else []
    db = Database(ROOT / cfg.get("paths", {}).get("db", "data/kaiwos.db"))
    store = LegalStore(ROOT / "data" / "vectorstore")
    res = Agent2(db, make_client(cfg), cfg, store, Registry()).run(
        project, project_files=files, company_files=company, boq_anomalies=anoms, output_root=ROOT / "output")
    typer.echo(res.summary)
    for w in res.warnings:
        typer.echo(f"CẢNH BÁO: {w}")
    for f in res.files:
        typer.echo(f"-> {f}")


legal_app = typer.Typer(help="Kho văn bản pháp luật")
app.add_typer(legal_app, name="legal")


@legal_app.command("ingest")
def legal_ingest(folder: Path = typer.Option(Path("input/legal"), help="Thư mục văn bản pháp luật")) -> None:
    """Nạp văn bản trong input/legal vào kho (tách theo Điều/Khoản, embedding đa ngôn ngữ)."""
    from kaiwos.config import ROOT
    from kaiwos.legal import LegalStore, Registry, ingest_legal

    rep = ingest_legal(LegalStore(ROOT / "data" / "vectorstore"), Registry(), folder)
    for x in rep.ingested:
        typer.echo(f"Đã nạp {x}")
    for x in rep.unknown_no:
        typer.echo(f"! Không nhận ra số hiệu: {x}")
    for x in rep.not_in_registry:
        typer.echo(f"! Chưa có trong danh mục hiệu lực: {x}")
    for x in rep.errors:
        typer.echo(f"! Lỗi: {x}")


@legal_app.command("check")
def legal_check() -> None:
    """Liệt kê tình trạng hiệu lực các văn bản trong danh mục."""
    from kaiwos.legal import Registry

    r = Registry()
    for d in r.docs.values():
        v = r.check(d["doc_no"])
        typer.echo(f"{'[dùng được]' if v.citable else '[tham khảo]'} {d['doc_no']}: {v.message}")


if __name__ == "__main__":
    app()
