from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Optional

import typer

app = typer.Typer(help="KAIwos – AI Agent hỗ trợ đấu thầu AWOS (VTD)")
run_app = typer.Typer(help="Chạy agent")
app.add_typer(run_app, name="run")


_clients: list = []          # để in tổng token khi lệnh kết thúc (kể cả khi lỗi)


def project_folder(project: str) -> Path:
    from kaiwos import config
    return config.project_folder(project)


def _paths():
    from kaiwos.config import get_paths
    return get_paths()


def _database():
    from kaiwos.storage import open_database
    db = open_database(_paths())
    for note in db.notes:
        typer.echo(note)
    return db


def _orchestrator(llm: bool = True):
    from kaiwos.agents.orchestrator import Orchestrator
    from kaiwos.config import settings
    from kaiwos.legal import LegalStore
    from kaiwos.llm import make_client

    cfg = settings()
    db = _database()          # trước LegalStore: lần đầu còn phải chuyển dữ liệu cũ
    store = LegalStore(_paths().vectorstore) if llm else None
    client = make_client(cfg) if llm else None
    if client is not None:
        _clients.append(client)
    return Orchestrator(db, client, cfg, store), db


def _print_usage() -> None:
    while _clients:
        typer.echo(_clients.pop().usage_summary())


def _report(res) -> None:
    typer.echo(res.summary)
    for w in res.warnings:
        typer.echo(f"CẢNH BÁO: {w}")
    for f in res.files:
        typer.echo(f"-> {f}")


@app.callback()
def main(ctx: typer.Context) -> None:
    """KAIwos CLI."""
    ctx.call_on_close(_print_usage)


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
    search: bool = typer.Option(False, help="Tự tìm nguồn giá AWOS trên web bằng Claude (mất vài phút)"),
) -> None:
    """Agent 1 – giá hợp đồng AWOS: tự tìm web (--search), nạp file, dựng Bảng A/B/C, xuất A1."""
    if no_llm and (search or url):
        typer.echo("--search/--url cần LLM, không dùng cùng --no-llm")
        raise typer.Exit(1)
    orch, _ = _orchestrator(llm=not no_llm)
    res = orch.run_agent1(project, boq_path=boq, manual_dir=manual, output_root=_paths().project(project),
                          as_of=date.today(), ingest=not no_llm, search=search, urls=url, raw_dir=_paths().raw)
    _report(res)


@run_app.command("agent2")
def run_agent2(
    project: str = typer.Option("AWOS-04", help="Tên dự án đang phân tích"),
    project_dir: Optional[Path] = typer.Option(None, help="Thư mục tài liệu dự án (mặc định theo tên dự án)"),
    company_dir: Path = typer.Option(Path("input/company"), help="Thư mục hồ sơ năng lực công ty"),
    boq: Optional[Path] = typer.Option(None, help="Bảng kê khối lượng .xlsx (để báo bất thường)"),
) -> None:
    """Agent 2 – đánh giá gói thầu và đề xuất chiến lược (chỉ đánh giá, không viết hồ sơ dự thầu)."""
    orch, _ = _orchestrator()
    try:
        res = orch.run_agent2(project, project_dir=project_dir or project_folder(project), company_dir=company_dir, boq_path=boq,
                              output_root=_paths().project(project))
    except FileNotFoundError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
    _report(res)


@run_app.command("agent3")
def run_agent3(
    project: str = typer.Option("AWOS-04", help="Tên dự án đang phân tích"),
    boq: Path = typer.Option(..., help="Bảng kê khối lượng .xlsx"),
    budget: Optional[float] = typer.Option(None, help="Giá gói thầu (VNĐ) nếu đã có; không có thì cột chênh lệch để trống"),
) -> None:
    """Agent 3 – bản chào đa phương án (tiết kiệm / cân bằng / kỹ thuật cao) từ dữ liệu Agent 1 trong DB."""
    orch, _ = _orchestrator()
    try:
        res = orch.run_agent3(project, boq_path=boq, budget=budget, output_root=_paths().project(project))
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
    _report(res)


@run_app.command("all")
def run_all(
    project: str = typer.Option("AWOS-04", help="Tên dự án đang phân tích"),
    project_dir: Optional[Path] = typer.Option(None, help="Thư mục tài liệu dự án (mặc định theo tên dự án)"),
    company_dir: Path = typer.Option(Path("input/company")),
    manual: Path = typer.Option(Path("input/manual")),
    boq: Optional[Path] = typer.Option(None, help="Bảng kê khối lượng .xlsx (cần để chạy Agent 3)"),
    budget: Optional[float] = typer.Option(None, help="Giá gói thầu (VNĐ) nếu đã có"),
    search: bool = typer.Option(False, help="Agent 1 tự tìm nguồn giá trên web"),
) -> None:
    """Chạy lần lượt Agent 1, Agent 2, Agent 3 (Agent 3 cần --boq)."""
    orch, _ = _orchestrator()
    results, errors = orch.run_all(project, project_dir=project_dir or project_folder(project), company_dir=company_dir, boq_path=boq,
                                   manual_dir=manual, budget=budget, output_root=_paths().project(project),
                                   search=search)
    for r in results:
        typer.echo(f"== {r.agent}")
        _report(r)
    for e in errors:
        typer.echo(f"LỖI {e}")
    if errors:
        raise typer.Exit(1)


@app.command()
def review(date_: str = typer.Option(None, "--date", help="YYYY-MM-DD (mặc định hôm nay)"),
           project: Optional[str] = typer.Option(None, help="Lọc theo dự án")) -> None:
    """Sinh file Ra_soat_cuoi_ngay_YYYY-MM-DD.xlsx để người rà soát điền."""
    from kaiwos.agents.base import load_prompt
    from kaiwos.review import build_review

    day = date.fromisoformat(date_) if date_ else date.today()
    _, db = _orchestrator(llm=False)
    versions = {a: load_prompt(f)[1] for a, f in (("agent1", "agent1_gia_hop_dong"), ("agent2", "agent2_chien_luoc"))}
    paths = _paths()
    out_dir = paths.project(project) / f"{day.isoformat()}_review" if project else None
    out = build_review(db, day, project, paths.output, out_dir=out_dir, prompt_versions=versions)
    typer.echo(f"-> {out}")


feedback_app = typer.Typer(help="Phản hồi rà soát")
app.add_typer(feedback_app, name="feedback")


@feedback_app.command("import")
def feedback_import(file: Path = typer.Argument(..., help="File Ra_soat_cuoi_ngay_*.xlsx đã điền")) -> None:
    """Nạp nhận xét từ file rà soát vào bảng feedback."""
    from kaiwos.review import import_feedback

    _, db = _orchestrator(llm=False)
    r = import_feedback(db, file)
    typer.echo(f"Đã nạp {r['feedback']} nhận xét, {r['prompt_edits']} đề xuất sửa prompt đã duyệt")
    for x in r["skipped"]:
        typer.echo(f"! {x}")


prompt_app = typer.Typer(help="Cải tiến prompt")
app.add_typer(prompt_app, name="prompt")


@prompt_app.command("update")
def prompt_update(agent: str = typer.Argument(..., help="agent1 | agent2 | agent3"),
                  approver: str = typer.Option("", help="Tên người duyệt (ghi vào CHANGELOG)")) -> None:
    """Đề xuất diff cho prompt dựa trên feedback; chỉ ghi sau khi người dùng xác nhận."""
    from kaiwos.review import apply, propose, revert
    from kaiwos.review.golden import load_cases, run_golden

    orch, db = _orchestrator()
    p = propose(db, orch.llm, agent)
    if p is None:
        typer.echo("Không có phản hồi chưa áp dụng cho agent này.")
        return
    orch.llm.step = "prompt_update"
    typer.echo(p.diff or "(không có thay đổi)")
    typer.echo(f"Phiên bản: {p.old_version} -> {p.new_version}")
    if not p.changed or not typer.confirm("Duyệt và ghi prompt mới?"):
        typer.echo("Không ghi gì.")
        return
    apply(db, p, approver)
    cases = load_cases(_paths().golden)
    if cases:
        from kaiwos.agents.base import load_prompt
        name = {"agent1": "agent1_gia_hop_dong", "agent2": "agent2_chien_luoc"}.get(agent)
        res = run_golden(orch.llm, cases, load_prompt(name)[0]) if name else []
        bad = [r for r in res if not r.passed]
        if bad:
            for r in bad:
                typer.echo(f"HỎNG ca '{r.name}': {'; '.join(r.problems)}")
            if typer.confirm("Regression test hỏng. Hoàn tác prompt về bản cũ?", default=True):
                revert(p)
                typer.echo("Đã hoàn tác prompt (changelog và trạng thái feedback vẫn ghi nhận lần thử này).")
                return
    typer.echo("Đã ghi prompt mới và CHANGELOG.")


price_app = typer.Typer(help="Dữ liệu giá: bóc lại, tìm bổ sung, tỷ giá, xuất chi tiết")
app.add_typer(price_app, name="price")
rate_app = typer.Typer(help="Tỷ giá (mặc định lấy giá bán ra Vietcombank lúc chạy; sửa tay thì giữ bản sửa)")
price_app.add_typer(rate_app, name="rate")


def _price_report(db, project: str) -> None:
    from kaiwos.agents.agent1 import build_tables, export_b1
    from kaiwos.agents.base import load_prompt
    from kaiwos.config import settings
    from kaiwos.pricing import fx

    used = {p["currency"] for p in db.unit_prices(project)}
    for w in fx.refresh(db, used):
        typer.echo(f"CẢNH BÁO: {w}")
    years = settings().get("search", {}).get("lookback_years", 3)
    tables = build_tables(db, project, None, years, date.today())
    out = export_b1(_paths().project(project) / "B1_du_lieu", tables, db, project,
                    load_prompt("agent1_gia_hop_dong")[1], date.today())
    typer.echo(f"-> {out}")


@price_app.command("report")
def price_report(project: str = typer.Option("AWOS-04")) -> None:
    """Xuất B1_du_lieu/Chi_tiet_gia.xlsx từ dữ liệu đang có (không gọi Claude)."""
    _price_report(_database(), project)


@price_app.command("reextract")
def price_reextract(project: str = typer.Option("AWOS-04")) -> None:
    """Bóc lại đơn giá cũ từ bản gốc đã lưu (gọi Claude; tự sao lưu CSDL trước)."""
    from kaiwos.agents.base import load_prompt
    from kaiwos.db import migrate
    from kaiwos.pricing.reextract import reextract

    orch, db = _orchestrator()
    saved = migrate.backup(db.conn, _paths().backup / f"kaiwos_truoc_boc_lai_{datetime.now():%Y%m%d_%H%M%S}.db")
    typer.echo(f"Đã sao lưu: {saved}")
    orch.llm.step, orch.llm.project = "price_reextract", project
    rep = reextract(db, orch.llm, project, load_prompt("agent1_gia_hop_dong")[0])
    typer.echo(f"Bóc lại {rep.done} nguồn, {rep.prices} đơn giá")
    for x in rep.lost + rep.errors:
        typer.echo(f"! {x}")
    _price_report(db, project)


@price_app.command("research")
def price_research(project: str = typer.Option("AWOS-04"),
                   rounds: int = typer.Option(3, help="Số vòng tìm tối đa cho mỗi nguồn")) -> None:
    """Tìm thêm trên web cho đơn giá còn thiếu thông tin (chỉ nguồn công khai; không gửi giá, tên dự án)."""
    from kaiwos.agents.base import load_prompt
    from kaiwos.pricing.reextract import research

    orch, db = _orchestrator()
    orch.llm.step, orch.llm.project = "price_research", project
    rep = research(db, orch.llm, project, _paths().raw, rounds, load_prompt("agent1_gia_hop_dong")[0])
    typer.echo(f"Đã tìm cho {rep.done} nguồn công khai, bổ sung {rep.filled} trường")
    for x in rep.errors:
        typer.echo(f"! {x}")
    _price_report(db, project)


@rate_app.command("set")
def rate_set(currency: str, rate: float, note: str = typer.Option("người dùng nhập", help="Căn cứ của tỷ giá")) -> None:
    """Sửa tay tỷ giá, ví dụ: kaiwos price rate set USD 26000 --note "theo HSMT"."""
    from kaiwos.pricing import fx

    try:
        fx.set_rate(_database(), currency, rate, note)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
    typer.echo(f"Đã ghi {currency.upper()} = {rate:,.2f} VNĐ")


@rate_app.command("auto")
def rate_auto(currency: str) -> None:
    """Bỏ tỷ giá sửa tay, quay về lấy của Vietcombank."""
    from kaiwos.pricing import fx

    db = _database()
    fx.clear_manual(db, currency)
    for w in fx.refresh(db, {fx.currency_code(currency)}):
        typer.echo(f"CẢNH BÁO: {w}")
    rate_show()


@rate_app.command("show")
def rate_show() -> None:
    """Xem tỷ giá đang dùng."""
    from kaiwos.pricing import fx

    rows = fx.rates(_database())
    if not rows:
        typer.echo("Chưa có tỷ giá nào (sẽ lấy từ Vietcombank khi có giá ngoại tệ).")
    for r in rows.values():
        typer.echo(f"{r['currency']}: {r['rate']:,.2f} VNĐ, ngày {r['rate_date']}, {r['source']}"
                   + (" (sửa tay)" if r["manual"] else ""))


golden_app = typer.Typer(help="Regression test (đáp án chuẩn đã duyệt)")
app.add_typer(golden_app, name="golden")


@golden_app.command("add")
def golden_add(name: str, input_file: Path = typer.Option(..., "--input"), expected: Path = typer.Option(..., help="JSON {'tenders': [...]}")) -> None:
    """Lưu một ca chuẩn đã được người rà soát duyệt đúng."""
    import json

    from kaiwos.readers import read_any
    from kaiwos.review import save_case

    _database().close()
    text = read_any(input_file).text
    p = save_case(_paths().golden, name, "agent1", text, json.loads(expected.read_text(encoding="utf-8")))
    typer.echo(f"-> {p}")


@golden_app.command("run")
def golden_run() -> None:
    """Chạy lại các ca chuẩn với prompt Agent 1 hiện tại."""
    from kaiwos.agents.base import load_prompt
    from kaiwos.review import load_cases, run_golden

    orch, _ = _orchestrator()
    orch.llm.step = "golden"
    cases = load_cases(_paths().golden)
    if not cases:
        typer.echo("Chưa có ca chuẩn nào (kaiwos golden add).")
        return
    res = run_golden(orch.llm, cases, load_prompt("agent1_gia_hop_dong")[0])
    for r in res:
        typer.echo(f"{'ĐẠT ' if r.passed else 'HỎNG'} {r.name} {'; '.join(r.problems)}")
    if any(not r.passed for r in res):
        raise typer.Exit(1)


from kaiwos.kho.cli import equipment_app, standards_app  # noqa: E402

app.add_typer(equipment_app, name="equipment")
app.add_typer(standards_app, name="standards")

from kaiwos.match.cli import match_app  # noqa: E402

app.add_typer(match_app, name="match")

from kaiwos.compete.cli import compete_app  # noqa: E402

app.add_typer(compete_app, name="compete")

from kaiwos.plans.cli import plans_app  # noqa: E402

app.add_typer(plans_app, name="plans")

from kaiwos.statement.cli import statement_app  # noqa: E402

app.add_typer(statement_app, name="statement")

legal_app = typer.Typer(help="Kho văn bản pháp luật")
app.add_typer(legal_app, name="legal")


@legal_app.command("ingest")
def legal_ingest(folder: Path = typer.Option(Path("input/legal"), help="Thư mục văn bản pháp luật")) -> None:
    """Nạp văn bản trong input/legal vào kho (tách theo Điều/Khoản, embedding đa ngôn ngữ)."""
    from kaiwos.legal import LegalStore, Registry, ingest_legal

    _database().close()
    rep = ingest_legal(LegalStore(_paths().vectorstore), Registry(), folder)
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
