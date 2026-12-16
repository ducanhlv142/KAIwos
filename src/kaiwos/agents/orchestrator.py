"""Orchestrator đơn giản: chạy tuần tự các agent, mỗi agent ghi phiên riêng; lỗi một agent không chặn việc báo cáo."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from kaiwos.agents.agent1 import Agent1, build_tables, read_boq_rows
from kaiwos.agents.agent2 import Agent2
from kaiwos.agents.agent3 import Agent3
from kaiwos.agents.base import AgentResult
from kaiwos.db import Database
from kaiwos.legal import LegalStore, Registry
from kaiwos.llm import LLMClient
from kaiwos.readers import read_any
from kaiwos.readers.project import check_boq, find_project_files

TEXT_EXT = {".md", ".txt", ".pdf", ".docx"}


def pick_project_files(folder: str | Path) -> list[Path]:
    """Tài liệu dự án cho Agent 2: bỏ R1 (mẫu rà soát); nếu có K1 (bản chữ BCNCKT) thì bỏ PDF trùng."""
    files = [f for f in find_project_files(folder) if f.suffix.lower() in TEXT_EXT]
    if any(f.name.lower().startswith("k1_") for f in files):
        files = [f for f in files if f.suffix.lower() != ".pdf"]
    return [f for f in files if not f.name.lower().startswith("r1_")]


class Orchestrator:
    def __init__(self, db: Database, llm: LLMClient | None, settings: dict, store: LegalStore | None = None,
                 registry: Registry | None = None):
        self.db, self.llm, self.settings, self.store, self.registry = db, llm, settings, store, registry or Registry()
        if llm is not None:
            llm.on_usage = db.add_llm_usage

    def _tag(self, step: str, project: str) -> None:
        if self.llm is not None:
            self.llm.step, self.llm.project = step, project

    def run_agent1(self, project: str, **kw) -> AgentResult:
        self._tag("agent1", project)
        return Agent1(self.db, self.llm, self.settings).run(project, **kw)

    def run_agent2(self, project: str, *, project_dir: str | Path, company_dir: str | Path,
                   boq_path: str | Path | None = None, output_root: str | Path = "output") -> AgentResult:
        files = pick_project_files(project_dir)
        if not files:
            raise FileNotFoundError(f"Không có tài liệu dự án trong {project_dir}")
        company = [f for f in sorted(Path(company_dir).glob("*")) if f.suffix.lower() in TEXT_EXT | {".xlsx"}] \
            if Path(company_dir).exists() else []
        self._tag("agent2", project)
        anoms = check_boq(read_any(boq_path)).anomalies if boq_path else []
        return Agent2(self.db, self.llm, self.settings, self.store, self.registry).run(
            project, project_files=files, company_files=company, boq_anomalies=anoms, output_root=output_root)

    def run_agent3(self, project: str, *, boq_path: str | Path | None = None, budget: float | None = None,
                   tables: dict | None = None, a2_data: dict | None = None,
                   output_root: str | Path = "output") -> AgentResult:
        """Agent 3 cần Bảng C: lấy từ Agent 1 vừa chạy (tables) hoặc dựng lại từ DB + bảng kê."""
        if tables is None:
            if not boq_path:
                raise ValueError("Agent 3 cần bảng kê khối lượng (--boq) hoặc kết quả Agent 1")
            years = self.settings.get("search", {}).get("lookback_years", 3)
            tables = build_tables(self.db, project, read_boq_rows(boq_path), years, date.today())
        self._tag("agent3", project)
        return Agent3(self.llm, self.settings).run(project, tables=tables, a2_data=a2_data, budget=budget,
                                                   output_root=output_root)

    def run_all(self, project: str, *, project_dir: str | Path, company_dir: str | Path,
                boq_path: str | Path | None = None, manual_dir: str | Path = "input/manual",
                budget: float | None = None, output_root: str | Path = "output",
                as_of: date | None = None, search: bool = False) -> tuple[list[AgentResult], list[str]]:
        """Agent 1 -> Agent 2 -> Agent 3; Agent 3 dùng Bảng C của Agent 1 và chiến lược của Agent 2. Trả (kết quả, lỗi)."""
        results: list[AgentResult] = []
        errors: list[str] = []
        got: dict[str, AgentResult] = {}

        def step(name, fn):
            try:
                got[name] = fn()
                results.append(got[name])
            except Exception as e:  # noqa: BLE001
                errors.append(f"{name}: {e}")

        step("agent1", lambda: self.run_agent1(project, boq_path=boq_path, manual_dir=manual_dir,
                                               output_root=output_root, as_of=as_of, search=search))
        step("agent2", lambda: self.run_agent2(project, project_dir=project_dir, company_dir=company_dir,
                                               boq_path=boq_path, output_root=output_root))
        if "agent1" in got and boq_path:
            step("agent3", lambda: self.run_agent3(project, tables=got["agent1"].data["tables"], budget=budget,
                                                   a2_data=got["agent2"].data if "agent2" in got else None,
                                                   output_root=output_root))
        return results, errors
