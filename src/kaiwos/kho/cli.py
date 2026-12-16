"""Lệnh `kaiwos equipment ...` và `kaiwos standards ...`."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Optional

import typer

from kaiwos.config import ROOT, settings

equipment_app = typer.Typer(help="Kho thiết bị: nạp datasheet/manual, tra thông số")
standards_app = typer.Typer(help="Kho tiêu chuẩn: nạp văn bản, tra điều khoản, xác nhận phiên bản")

_BUDGET = typer.Option(20, help="Số đoạn tối đa đọc bằng Claude trong lượt này (mỗi đoạn khoảng 20.000 ký tự)")
_PROJECT = typer.Option("AWOS-04", help="Dự án nhận file Excel")


def _open(llm: bool, step: str, project: str | None = None):
    from kaiwos.cli import _clients, _database, _paths

    db, client = _database(), None
    if llm:
        from kaiwos.llm import make_client

        client = make_client(settings())
        client.step, client.project = step, project
        client.on_usage = db.add_llm_usage
        _clients.append(client)
    return db, client, _paths()


def _echo(rep) -> None:
    typer.echo(f"Đọc xong {rep.documents} tài liệu, {rep.params + rep.clauses} dòng mới, "
               f"bỏ qua {len(rep.skipped)} tài liệu đã nạp")
    for x in rep.warnings + rep.pending + rep.errors:
        typer.echo(f"! {x}")


def _book(kind: str, db, paths, project: str) -> None:
    from kaiwos.kho import report

    write = report.equipment_book if kind == "thiet_bi" else report.standard_book
    typer.echo(f"-> {write(paths.project(project) / 'B1_du_lieu', db, project)}")


def _ingest_equipment(db, llm, paths, folder: Path, max_chunks: int, urls=None) -> None:
    from kaiwos.kho import equipment

    _echo(equipment.ingest(db, llm, [folder, paths.kho_thiet_bi], paths.kho_thiet_bi, max_chunks=max_chunks, urls=urls))


def _ingest_standards(db, llm, paths, folder: Path, max_chunks: int, urls=None) -> None:
    from kaiwos.kho import standards
    from kaiwos.legal import LegalStore

    store = LegalStore(paths.vectorstore, collection="standards")
    _echo(standards.ingest(db, llm, [folder, paths.kho_tieu_chuan], paths.kho_tieu_chuan, store=store,
                           max_chunks=max_chunks, urls=urls))


@equipment_app.command("ingest")
def equipment_ingest(folder: Path = typer.Option(ROOT / "input" / "equipment"), max_chunks: int = _BUDGET,
                     project: str = _PROJECT) -> None:
    """Đọc datasheet/manual trong input/equipment vào kho (gọi Claude)."""
    db, llm, paths = _open(True, "equipment_ingest")
    _ingest_equipment(db, llm, paths, folder, max_chunks)
    _book("thiet_bi", db, paths, project)


@equipment_app.command("search")
def equipment_search(device: str = typer.Option("tất cả loại cảm biến AWOS", help="Loại thiết bị cần tìm"),
                     vendor: Optional[list[str]] = typer.Option(None, help="Hãng (lặp lại được)"),
                     limit: int = typer.Option(8), max_chunks: int = _BUDGET, project: str = _PROJECT) -> None:
    """Tìm và tải datasheet công khai, rồi đọc vào kho."""
    from kaiwos.kho import search

    db, llm, paths = _open(True, "equipment_search")
    got, blocked, urls = search.equipment(db, llm, paths.kho_thiet_bi, device=device, vendors=vendor or None,
                                          limit=limit)
    typer.echo(f"Tải được {len(got)} tài liệu")
    for x in blocked:
        typer.echo(f"! {x}")
    _ingest_equipment(db, llm, paths, ROOT / "input" / "equipment", max_chunks, urls)
    _book("thiet_bi", db, paths, project)


@equipment_app.command("find")
def equipment_find(vendor: Optional[str] = typer.Option(None), model: Optional[str] = typer.Option(None),
                   name: Optional[str] = typer.Option(None, help="Tên thông số, VD accuracy"),
                   device: Optional[str] = typer.Option(None)) -> None:
    """Tra thông số theo hãng, model, thông số, loại thiết bị."""
    from kaiwos.kho import equipment
    from kaiwos.pricing.records import STATUS_VI

    db, _, _ = _open(False, "")
    rows = equipment.find(db, vendor, model, name, device)
    for r in rows[:100]:
        typer.echo(f"[{STATUS_VI[r['status']]}] {r['vendor'] or '?'} {r['model'] or '?'} {r['version'] or ''} | "
                   f"{r['name']} = {r['value']} {r['unit'] or ''} {'(' + r['condition'] + ')' if r['condition'] else ''}")
        typer.echo(f"    {r['file_path']}, trang {r['page'] or '?'}")
    typer.echo(f"{len(rows)} dòng" + (" (chỉ hiện 100 dòng đầu)" if len(rows) > 100 else ""))


@equipment_app.command("report")
def equipment_report(project: str = _PROJECT) -> None:
    """Xuất Kho_thiet_bi.xlsx (không gọi Claude)."""
    db, _, paths = _open(False, "")
    _book("thiet_bi", db, paths, project)


@standards_app.command("ingest")
def standards_ingest(folder: Path = typer.Option(ROOT / "input" / "standards"), max_chunks: int = _BUDGET,
                     project: str = _PROJECT) -> None:
    """Đọc văn bản tiêu chuẩn trong input/standards vào kho (gọi Claude)."""
    db, llm, paths = _open(True, "standards_ingest")
    _ingest_standards(db, llm, paths, folder, max_chunks)
    _book("tieu_chuan", db, paths, project)


@standards_app.command("search")
def standards_search(limit: int = typer.Option(6), max_chunks: int = _BUDGET, project: str = _PROJECT) -> None:
    """Tìm và tải bản công khai từ nơi phát hành (FAA, WMO, cơ quan Việt Nam), rồi đọc vào kho."""
    from kaiwos.kho import search

    db, llm, paths = _open(True, "standards_search")
    got, blocked, urls = search.standards(db, llm, paths.kho_tieu_chuan, limit=limit)
    typer.echo(f"Tải được {len(got)} văn bản")
    for x in blocked:
        typer.echo(f"! {x}")
    _ingest_standards(db, llm, paths, ROOT / "input" / "standards", max_chunks, urls)
    _book("tieu_chuan", db, paths, project)


@standards_app.command("find")
def standards_find(device: Optional[str] = typer.Option(None, help="Loại thiết bị, VD 'cảm biến gió'"),
                   query: Optional[str] = typer.Option(None, help="Tìm theo nội dung")) -> None:
    """Tra điều khoản theo loại thiết bị, hoặc tìm theo nội dung."""
    from kaiwos.kho import standards

    db, _, paths = _open(False, "")
    if query:
        from kaiwos.legal import LegalStore

        for h in LegalStore(paths.vectorstore, collection="standards").search(query):
            typer.echo(f"{h.doc_title} ({h.doc_no}), trang {h.page}: {h.text[:200]}")
        return
    rows = standards.clauses(db, device)
    for r in rows[:100]:
        typer.echo(f"{r['number']} {r['clause'] or ''} | {r['device_type'] or '?'} | {r['requirement']} "
                   f"{r['value'] or ''} {r['unit'] or ''}\n    {r['file_path']}, trang {r['page'] or '?'}")
    typer.echo(f"{len(rows)} điều khoản")


@standards_app.command("confirm")
def standards_confirm(number: str,
                      status: str = typer.Option("con_hieu_luc", help="con_hieu_luc | da_sua_doi | bi_thay_the | het_hieu_luc"),
                      source: Optional[str] = typer.Option(None, help="Đường dẫn đã dùng để kiểm tra")) -> None:
    """Ghi nhận NGƯỜI có thẩm quyền đã kiểm tra phiên bản và hiệu lực (ngày hôm nay)."""
    from kaiwos.kho import standards
    from kaiwos.legal import Registry

    reg = Registry(standards.REGISTRY_PATH)
    entry = standards.registry_entry(reg, number)
    if not entry:
        typer.echo(f"Không có '{number}' trong {standards.REGISTRY_PATH.name}; thêm vào file đó trước.")
        raise typer.Exit(1)
    try:
        reg.mark_verified(entry["doc_no"], status, date.today(), source)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
    typer.echo(f"{entry['doc_no']}: {reg.check(entry['doc_no']).message}")


@standards_app.command("report")
def standards_report(project: str = _PROJECT) -> None:
    """Xuất Kho_tieu_chuan.xlsx (không gọi Claude)."""
    db, _, paths = _open(False, "")
    _book("tieu_chuan", db, paths, project)
