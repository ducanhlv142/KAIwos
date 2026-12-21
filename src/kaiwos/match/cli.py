"""Lệnh `kaiwos match ...`."""
from __future__ import annotations

from pathlib import Path

import typer

from kaiwos.kho.cli import _open
from kaiwos.match import report
from kaiwos.match import requirements as rq

match_app = typer.Typer(help="Đối chiếu yêu cầu kỹ thuật (BCNCKT/HSMT) với kho thiết bị")
_PROJECT = typer.Option("AWOS-04", help="Tên dự án")


def _write(db, paths, project: str) -> None:
    try:
        files = report.write_all(paths.project(project) / "B1_du_lieu", db, project)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
    for f in files:
        typer.echo(f"-> {f}")


@match_app.command("read")
def match_read(file: Path = typer.Argument(..., exists=True, dir_okay=False),
               hsmt: bool = typer.Option(False, help="File này là HSMT (vẫn phải 'match confirm' mới được dùng)"),
               max_chunks: int = typer.Option(40, help="Số đoạn tối đa trong lượt này (mỗi đoạn ~15.000 ký tự)"),
               again: bool = typer.Option(False, help="Bỏ kết quả cũ của file này và đọc lại từ đầu"),
               project: str = _PROJECT) -> None:
    """Trích yêu cầu kỹ thuật từ BCNCKT/HSMT (gọi Claude), rồi lập ma trận đáp ứng."""
    db, llm, paths = _open(True, "match_read", project)
    rep = rq.read(db, llm, project, file, role="HSMT" if hsmt else "BCNCKT", max_chunks=max_chunks,
                  again=again)
    typer.echo(f"Thêm {rep.added} yêu cầu")
    for x in [rep.pending, *rep.errors]:
        if x:
            typer.echo(f"! {x}")
    _write(db, paths, project)


@match_app.command("confirm")
def match_confirm(title: str = typer.Argument(..., help="Tên file HSMT đã đọc"), project: str = _PROJECT) -> None:
    """Xác nhận file này là HSMT CHÍNH THỨC: chuyển sang chế độ HSMT và lập bảng khác biệt."""
    db, _, paths = _open(False, "")
    try:
        rq.confirm(db, project, title)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
    _write(db, paths, project)


@match_app.command("remove")
def match_remove(title: str = typer.Argument(..., help="Tên file đã đọc nhầm"), project: str = _PROJECT) -> None:
    """Gỡ một file BCNCKT/HSMT đọc nhầm khỏi dự án (không xoá file trong input/)."""
    db, _, _ = _open(False, "")
    try:
        rq.remove(db, project, title)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
    typer.echo(f"Đã gỡ '{title}' khỏi dự án {project}")


@match_app.command("report")
def match_report(project: str = _PROJECT) -> None:
    """Lập lại ma trận từ dữ liệu đang có (không gọi Claude)."""
    db, _, paths = _open(False, "")
    _write(db, paths, project)
