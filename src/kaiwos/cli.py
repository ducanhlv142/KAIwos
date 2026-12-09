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


if __name__ == "__main__":
    app()
