"""Lệnh `kaiwos statement make`."""
from __future__ import annotations

from pathlib import Path

import typer

from kaiwos.config import ROOT, settings
from kaiwos.kho.cli import _open
from kaiwos.statement import build

statement_app = typer.Typer(help="Tuyên bố đáp ứng")
TEMPLATES = ROOT / "input" / "templates"


def project_name(project: str) -> str:
    cfg = settings().get("project") or {}
    return (cfg.get("names") or {}).get(project) or project


@statement_app.command("make")
def statement_make(project: str = typer.Option("AWOS-04"),
                   mau: Path = typer.Option(None, help="File mẫu .docx (mặc định: file duy nhất trong input/templates)"),
                   cot: str = typer.Option(None, help="Xác nhận cột, ví dụ 1=stt,2=yeu_cau,3=chao")) -> None:
    """Lập Tuyên bố đáp ứng từ HSMT, phương án đã duyệt và file mẫu."""
    db, _, paths = _open(False, "statement", project)
    try:
        out = build.make(db, project, TEMPLATES, paths.project(project) / "Tuyen_bo_dap_ung", template=mau,
                         columns=cot, project_name=project_name(project))
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
    typer.echo(f"{out['rows']} yêu cầu: {out['failed']} không đáp ứng, {out['pending']} cần bổ sung")
    if out["leftover"]:
        typer.echo("! Còn sót dữ liệu dự án cũ: " + "; ".join(out["leftover"]))
    typer.echo(f"-> {out['docx']}")
    typer.echo(f"-> {out['xlsx']}")
