"""Regression test cho prompt: các ca đã được duyệt là 'đáp án chuẩn', chạy lại sau mỗi lần sửa prompt."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from kaiwos.agents.extract import extract_records
from kaiwos.llm import LLMClient

# Chỉ so các trường định danh/số liệu quan trọng
KEYS = ("package_name", "notice_no", "package_price", "award_price", "winner", "approval_date", "equipment_brand")


@dataclass
class CaseResult:
    name: str
    passed: bool
    problems: list[str] = field(default_factory=list)


def save_case(folder: str | Path, name: str, agent: str, input_text: str, expected: dict) -> Path:
    """Lưu ca chuẩn (đã được người rà soát duyệt đúng). expected = {'tenders': [{...}]}."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"{name}.json"
    p.write_text(json.dumps({"name": name, "agent": agent, "input_text": input_text, "expected": expected},
                            ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def load_cases(folder: str | Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(folder).glob("*.json"))] if Path(folder).exists() else []


def _match(exp: dict, got: list[dict]) -> str | None:
    for g in got:
        if all(exp[k] is None or g.get(k) == exp[k] for k in KEYS if k in exp):
            return None
    return f"Không tìm thấy bản ghi khớp {{{', '.join(f'{k}={exp[k]!r}' for k in KEYS if k in exp)}}}"


def run_golden(llm: LLMClient, cases: list[dict], system: str = "") -> list[CaseResult]:
    out = []
    for c in cases:
        if c.get("agent") != "agent1":
            out.append(CaseResult(c["name"], True, ["(bỏ qua: chỉ hỗ trợ ca agent1)"]))
            continue
        tenders, _ = extract_records(llm, c["input_text"], c["name"], system)
        problems = [m for e in c["expected"].get("tenders", []) if (m := _match(e, tenders))]
        extra = len(tenders) - len(c["expected"].get("tenders", []))
        if extra > 0:
            problems.append(f"Thừa {extra} bản ghi so với đáp án chuẩn (nghi bịa)")
        if any(t.get("confidence") == "Thấp" and "không khớp nguyên văn" in (t.get("notes") or "") for t in tenders):
            problems.append("Có bản ghi bằng chứng không khớp nguyên văn")
        out.append(CaseResult(c["name"], not problems, problems))
    return out
