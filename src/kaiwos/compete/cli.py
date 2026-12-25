"""Lệnh `kaiwos compete ...`."""
from __future__ import annotations

from pathlib import Path

import typer

from kaiwos.compete import analysis, facts, hang, report
from kaiwos.config import ROOT
from kaiwos.kho import vendors
from kaiwos.kho.cli import _open

compete_app = typer.Typer(help="B2: so với hãng đối thủ, giá nhà thầu, cách cạnh tranh")
_PROJECT = typer.Option("AWOS-04", help="Tên dự án")


def kho_dir(paths, project: str) -> Path:
    return paths.output / "_kho" / "doi_thu" / paths.project(project).name


def company_text() -> str:
    from kaiwos.agents.agent2 import load_text
    from kaiwos.ui_helpers import list_inputs

    files = list_inputs(ROOT, "company")
    return load_text(files) if files else ""


def analyse(db, llm, paths, project: str) -> tuple[list[str], list[Path]]:
    """Đọc file nhà thầu mới (giá), phân tích cách cạnh tranh với hãng đối thủ, xuất file."""
    from kaiwos.agents.base import load_prompt

    if not hang.mine_of(db, project):                 # dừng trước khi tốn token
        raise ValueError(hang.NOT_CHOSEN)
    rep = facts.ingest(db, llm, project, [ROOT / "input" / "competitors"], kho_dir(paths, project), max_chunks=20)
    warnings = rep.pending + rep.errors
    warnings += analysis.run(db, llm, project, company=company_text(), system=load_prompt("b2_canh_tranh")[0])
    return warnings, report.write_all(paths.project(project) / "B2_chien_luoc", db, project)


def find_datasheets(db, llm, paths, names: list[str], device: str, limit: int = 6, **kw) -> tuple[list[str], int]:
    """Tìm datasheet công khai của các hãng rồi đọc vào kho MỘT lần. Trả (ghi chú, số thông số mới)."""
    from kaiwos.kho import equipment, search

    folder = paths.kho_thiet_bi / "hang_doi_thu"             # để riêng: lượt này chỉ đọc tài liệu vừa tìm
    got, blocked, urls = search.equipment(db, llm, folder, device=device, vendors=names, limit=limit, only=True, **kw)
    rep = equipment.ingest(db, llm, [folder], folder, urls=urls, max_chunks=20)
    return [f"Tải được {len(got)} tài liệu mới", *blocked, *rep.pending, *rep.errors], rep.params


def find_prices(db, llm, paths, project: str, items: list[str], limit: int = 6, **kw) -> tuple[list[str], int]:
    """Tìm giá công khai của các model rồi lưu vào dự án. Trả (ghi chú, số mức giá mới); không có thì để trống."""
    from kaiwos.collectors.web import collect_urls
    from kaiwos.kho import search
    from kaiwos.pricing import fx

    urls = search.price_pages(llm, items, limit)
    if not urls:
        return ["Không thấy trang nào công bố giá: để trống"], 0
    rep = collect_urls(db, llm, project, urls, raw_dir=paths.raw, **kw)
    lacking = {p["currency"] for p in db.unit_prices(project)} - {None, "VND"} - set(fx.rates(db))
    return [*rep.blocked, *rep.errors, *(fx.refresh(db, lacking) if lacking else [])], rep.unit_prices


def search_bidders(db, llm, paths, project: str, names: list[str]) -> list[str]:
    """Tìm giá trúng thầu công khai của các nhà thầu rồi đọc vào."""
    folder = kho_dir(paths, project)
    got, blocked, urls = facts.search(db, llm, project, folder, names=names)
    rep = facts.ingest(db, llm, project, [folder], folder, urls=urls, max_chunks=20)
    found = " ".join(f["competitor"].lower() for f in facts.all_facts(db, project))
    lost = [f"Chưa tìm được giá công khai của '{n.strip()}'" for n in names if n.strip() and n.strip().lower() not in found]
    return [f"Tải được {len(got)} trang công khai", *blocked, *rep.pending, *rep.errors, *lost]


@compete_app.command("compare")
def compete_compare(project: str = _PROJECT, hang_minh: str = typer.Option("", "--hang", help="Hãng mình chào, VD AWI")) -> None:
    """So kỹ thuật hãng mình với các hãng đối thủ trong kho (không gọi Claude)."""
    db, _, paths = _open(False, "")
    if hang_minh:
        hang.save_mine(db, project, vendors.name(hang_minh))
    try:
        typer.echo(f"-> {report.write_compare(paths.project(project) / 'B2_chien_luoc', db, project)}")
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)


@compete_app.command("datasheets")
def compete_datasheets(hang_doi_thu: list[str] = typer.Option(["Vaisala"], "--hang", help="Hãng đối thủ (lặp lại được)"),
                       device: str = typer.Option("tất cả loại cảm biến AWOS"), limit: int = typer.Option(6)) -> None:
    """Tìm và đọc datasheet công khai của hãng đối thủ (gọi Claude)."""
    db, llm, paths = _open(True, "rival_datasheets")
    notes, n = find_datasheets(db, llm, paths, hang_doi_thu, device, limit)
    for x in notes:
        typer.echo(x)
    typer.echo(f"{n} thông số mới")


@compete_app.command("run")
def compete_run(project: str = _PROJECT) -> None:
    """Phân tích cách cạnh tranh với hãng đối thủ, xuất file (gọi Claude)."""
    db, llm, paths = _open(True, "compete_run", project)
    try:
        warnings, files = analyse(db, llm, paths, project)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
    for x in warnings:
        typer.echo(f"! {x}")
    for f in files:
        typer.echo(f"-> {f}")


@compete_app.command("search")
def compete_search(project: str = _PROJECT,
                   ten: str = typer.Option("", help="Tên nhà thầu, cách nhau bằng dấu ;")) -> None:
    """Tìm giá trúng thầu công khai của các nhà thầu (gọi Claude)."""
    db, llm, paths = _open(True, "compete_search", project)
    try:
        for x in search_bidders(db, llm, paths, project, ten.split(";")):
            typer.echo(x)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)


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
