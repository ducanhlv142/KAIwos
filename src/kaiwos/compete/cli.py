"""Lệnh `kaiwos compete ...`."""
from __future__ import annotations

from pathlib import Path

import typer

from kaiwos.compete import analysis, facts, report
from kaiwos.config import ROOT
from kaiwos.kho.cli import _echo, _open

compete_app = typer.Typer(help="B2: đối thủ và phương án cạnh tranh")
_PROJECT = typer.Option("AWOS-04", help="Tên dự án")


def kho_dir(paths, project: str) -> Path:
    return paths.output / "_kho" / "doi_thu" / paths.project(project).name


def company_text() -> str:
    from kaiwos.agents.agent2 import load_text
    from kaiwos.ui_helpers import list_inputs

    files = list_inputs(ROOT, "company")
    return load_text(files) if files else ""


def analyse(db, llm, paths, project: str) -> tuple[list[str], list[Path]]:
    """Đọc file đối thủ mới, phân tích, xuất file."""
    from kaiwos.agents.base import load_prompt

    rep = facts.ingest(db, llm, project, [ROOT / "input" / "competitors"], kho_dir(paths, project), max_chunks=20)
    warnings = rep.pending + rep.errors
    warnings += analysis.run(db, llm, project, company=company_text(), system=load_prompt("b2_canh_tranh")[0])
    return warnings, report.write_all(paths.project(project) / "B2_chien_luoc", db, project)


@compete_app.command("run")
def compete_run(project: str = _PROJECT) -> None:
    """Đọc input/competitors, phân tích đối thủ, xuất file (gọi Claude)."""
    db, llm, paths = _open(True, "compete_run", project)
    warnings, files = analyse(db, llm, paths, project)
    for x in warnings:
        typer.echo(f"! {x}")
    for f in files:
        typer.echo(f"-> {f}")


@compete_app.command("search")
def compete_search(project: str = _PROJECT, limit: int = typer.Option(8)) -> None:
    """Tìm thông tin công khai về các đối thủ đã biết rồi đọc vào (chạy 'compete run' sau đó)."""
    db, llm, paths = _open(True, "compete_search", project)
    try:
        got, blocked, urls = facts.search(db, llm, project, kho_dir(paths, project), limit=limit)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
    typer.echo(f"Tải được {len(got)} trang")
    for x in blocked:
        typer.echo(f"! {x}")
    _echo(facts.ingest(db, llm, project, [kho_dir(paths, project)], kho_dir(paths, project), urls=urls, max_chunks=20))


@compete_app.command("report")
def compete_report(project: str = _PROJECT) -> None:
    """Xuất lại file từ kết quả đã lưu (không gọi Claude)."""
    db, _, paths = _open(False, "")
    try:
        for f in report.write_all(paths.project(project) / "B2_chien_luoc", db, project):
            typer.echo(f"-> {f}")
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
