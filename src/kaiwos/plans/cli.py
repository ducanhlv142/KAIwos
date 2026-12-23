"""Lệnh `kaiwos plans run`."""
from __future__ import annotations

from pathlib import Path

import typer

from kaiwos.config import project_file, settings
from kaiwos.kho.cli import _open
from kaiwos.plans import data, run

plans_app = typer.Typer(help="B3: phương án hồ sơ thầu và giá")


def execute(db, llm, paths, project: str, boq: Path, cost: Path, fresh: bool = False) -> dict:
    cfg = settings()
    n = int((cfg.get("plans") or {}).get("count", 10))
    snap = data.snapshot(db, project, boq, cost, cfg)
    return run.run(db, llm, project, snap, paths.project(project), n=n, fresh=fresh)


@plans_app.command("run")
def plans_run(project: str = typer.Option("AWOS-04"),
              boq: Path = typer.Option(None, help="Bảng kê khối lượng (mặc định bang_ke.xlsx của dự án; không bắt buộc)"),
              cost: Path = typer.Option(None, help="File giá vốn (mặc định gia_von.xlsx của dự án, nếu có)"),
              no_llm: bool = typer.Option(False, help="Không nhờ Claude viết cách viết hồ sơ"),
              fresh: bool = typer.Option(False, help="Bỏ lượt đang dở, lấy lại dữ liệu mới")) -> None:
    """Lập và so các phương án, xuất Phuong_an_ho_so/ và B3_gia/."""
    boq, cost = boq or project_file(project, "bang_ke.xlsx"), cost or project_file(project, "gia_von.xlsx")
    if not boq.is_file():
        typer.echo(f"Không thấy bảng kê ({boq.name}): chạy tiếp, mỗi loại thiết bị tính 1 bộ")
    db, llm, paths = _open(not no_llm, "plans_run", project)
    out = execute(db, llm, paths, project, boq, cost, fresh)
    if out["pending"]:
        typer.echo(f"! {out['pending']}")
        raise typer.Exit(1)
    res = out["result"]
    typer.echo(f"{out['plans']} phương án; {'baseline tạm' if res['provisional'] else 'nên chọn'}: {res['best'] or 'chưa có'}")
    for w in out["snapshot"]["warnings"]:
        typer.echo(f"! {w}")
    for f in out["files"]:
        typer.echo(f"-> {f}")


@plans_app.command("approve")
def plans_approve(code: str = typer.Argument(..., help="Mã phương án, ví dụ PA02"),
                  project: str = typer.Option("AWOS-04")) -> None:
    """Duyệt một phương án của lượt mới nhất để lập Tuyên bố đáp ứng."""
    from kaiwos.statement import build

    db, _, _ = _open(False, "plans_approve", project)
    try:
        typer.echo(f"Đã duyệt {build.approve(db, project, code)}")
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
