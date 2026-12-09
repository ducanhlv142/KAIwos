"""Orchestrator đơn giản: chạy tuần tự các agent, mỗi agent ghi phiên riêng; lỗi một agent không chặn việc báo cáo."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from kaiwos.agents.agent1 import Agent1
from kaiwos.agents.agent2 import Agent2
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

    def run_agent1(self, project: str, **kw) -> AgentResult:
        return Agent1(self.db, self.llm, self.settings).run(project, **kw)

    def run_agent2(self, project: str, *, project_dir: str | Path, company_dir: str | Path,
                   boq_path: str | Path | None = None, output_root: str | Path = "output") -> AgentResult:
        files = pick_project_files(project_dir)
        if not files:
            raise FileNotFoundError(f"Không có tài liệu dự án trong {project_dir}")
        company = [f for f in sorted(Path(company_dir).glob("*")) if f.suffix.lower() in TEXT_EXT | {".xlsx"}] \
            if Path(company_dir).exists() else []
        anoms = check_boq(read_any(boq_path)).anomalies if boq_path else []
        return Agent2(self.db, self.llm, self.settings, self.store, self.registry).run(
            project, project_files=files, company_files=company, boq_anomalies=anoms, output_root=output_root)

    def run_all(self, project: str, *, project_dir: str | Path, company_dir: str | Path,
                boq_path: str | Path | None = None, manual_dir: str | Path = "input/manual",
                output_root: str | Path = "output", as_of: date | None = None) -> tuple[list[AgentResult], list[str]]:
        """Agent 1 -> Agent 2 (Agent 3 nối ở bước sau). Trả (kết quả, lỗi)."""
        results, errors = [], []
        steps = [("agent1", lambda: self.run_agent1(project, boq_path=boq_path, manual_dir=manual_dir,
                                                    output_root=output_root, as_of=as_of)),
                 ("agent2", lambda: self.run_agent2(project, project_dir=project_dir, company_dir=company_dir,
                                                    boq_path=boq_path, output_root=output_root))]
        for name, fn in steps:
            try:
                results.append(fn())
            except Exception as e:  # noqa: BLE001
                errors.append(f"{name}: {e}")
        return results, errors
