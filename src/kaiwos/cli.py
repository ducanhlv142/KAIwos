from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Optional

import typer

app = typer.Typer(help="KAIwos – AI Agent hỗ trợ đấu thầu AWOS (VTD)")
run_app = typer.Typer(help="Chạy agent")
app.add_typer(run_app, name="run")


def _root() -> Path:
    from kaiwos.config import ROOT
    return ROOT


def _orchestrator(llm: bool = True):
    from kaiwos.agents.orchestrator import Orchestrator
    from kaiwos.config import settings
    from kaiwos.db import Database
    from kaiwos.legal import LegalStore
    from kaiwos.llm import make_client

    cfg = settings()
    db = Database(_root() / cfg.get("paths", {}).get("db", "data/kaiwos.db"))
    store = LegalStore(_root() / "data" / "vectorstore") if llm else None
    return Orchestrator(db, make_client(cfg) if llm else None, cfg, store), db


def _report(res) -> None:
    typer.echo(res.summary)
    for w in res.warnings:
        typer.echo(f"CẢNH BÁO: {w}")
    for f in res.files:
        typer.echo(f"-> {f}")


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
    orch, _ = _orchestrator()
    try:
        res = orch.run_agent2(project, project_dir=project_dir, company_dir=company_dir, boq_path=boq,
                              output_root=_root() / "output")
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
        res = orch.run_agent3(project, boq_path=boq, budget=budget, output_root=_root() / "output")
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)
    _report(res)


@run_app.command("all")
def run_all(
    project: str = typer.Option("AWOS-04", help="Tên dự án đang phân tích"),
    project_dir: Path = typer.Option(Path("input/project")),
    company_dir: Path = typer.Option(Path("input/company")),
    manual: Path = typer.Option(Path("input/manual")),
    boq: Optional[Path] = typer.Option(None, help="Bảng kê khối lượng .xlsx (cần để chạy Agent 3)"),
    budget: Optional[float] = typer.Option(None, help="Giá gói thầu (VNĐ) nếu đã có"),
) -> None:
    """Chạy lần lượt Agent 1, Agent 2, Agent 3 (Agent 3 cần --boq)."""
    orch, _ = _orchestrator()
    results, errors = orch.run_all(project, project_dir=project_dir, company_dir=company_dir, boq_path=boq,
                                   manual_dir=manual, budget=budget, output_root=_root() / "output")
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
    out = build_review(db, day, project, _root() / "output", prompt_versions=versions)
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
    typer.echo(p.diff or "(không có thay đổi)")
    typer.echo(f"Phiên bản: {p.old_version} -> {p.new_version}")
    if not p.changed or not typer.confirm("Duyệt và ghi prompt mới?"):
        typer.echo("Không ghi gì.")
        return
    apply(db, p, approver)
    cases = load_cases(_root() / "data" / "golden")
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


golden_app = typer.Typer(help="Regression test (đáp án chuẩn đã duyệt)")
app.add_typer(golden_app, name="golden")


@golden_app.command("add")
def golden_add(name: str, input_file: Path = typer.Option(..., "--input"), expected: Path = typer.Option(..., help="JSON {'tenders': [...]}")) -> None:
    """Lưu một ca chuẩn đã được người rà soát duyệt đúng."""
    import json

    from kaiwos.readers import read_any
    from kaiwos.review import save_case

    text = read_any(input_file).text
    p = save_case(_root() / "data" / "golden", name, "agent1", text, json.loads(expected.read_text(encoding="utf-8")))
    typer.echo(f"-> {p}")


@golden_app.command("run")
def golden_run() -> None:
    """Chạy lại các ca chuẩn với prompt Agent 1 hiện tại."""
    from kaiwos.agents.base import load_prompt
    from kaiwos.review import load_cases, run_golden

    orch, _ = _orchestrator()
    cases = load_cases(_root() / "data" / "golden")
    if not cases:
        typer.echo("Chưa có ca chuẩn nào (kaiwos golden add).")
        return
    res = run_golden(orch.llm, cases, load_prompt("agent1_gia_hop_dong")[0])
    for r in res:
        typer.echo(f"{'ĐẠT ' if r.passed else 'HỎNG'} {r.name} {'; '.join(r.problems)}")
    if any(not r.passed for r in res):
        raise typer.Exit(1)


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
