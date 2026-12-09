"""Đề xuất sửa prompt từ feedback – người dùng duyệt rồi mới ghi."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from kaiwos.config import ROOT
from kaiwos.db import Database
from kaiwos.llm import LLMClient

PROMPT_FILES = {"agent1": "agent1_gia_hop_dong", "agent2": "agent2_chien_luoc", "agent3": "agent3_ban_chao"}
_MUST_KEEP = ["KHÔNG bịa", "nguyên văn"]        # quy tắc chống bịa số liệu không được bị lược bỏ
_VER = re.compile(r"(prompt_version:\s*v)(\d+)\.(\d+)")


def agent_of(output_ref: str) -> str | None:
    r = output_ref.lower()
    if r.startswith("prompt:"):
        return r.split(":", 1)[1]
    for a, tag in (("agent1", "a1"), ("agent2", "a2"), ("agent3", "a3")):
        if r.startswith(tag) or a in r:
            return a
    return None


@dataclass
class Proposal:
    agent: str
    old_text: str
    new_text: str
    diff: str
    feedback_ids: list[int]
    old_version: str
    new_version: str

    @property
    def changed(self) -> bool:
        return self.old_text != self.new_text


def bump_version(text: str) -> tuple[str, str, str]:
    m = _VER.search(text)
    if not m:
        return f"<!-- prompt_version: v0.1 -->\n{text}", "v0.0", "v0.1"
    old, new = f"v{m.group(2)}.{m.group(3)}", f"v{m.group(2)}.{int(m.group(3)) + 1}"
    return _VER.sub(lambda x: f"{x.group(1)}{x.group(2)}.{int(x.group(3)) + 1}", text, count=1), old, new


def propose(db: Database, llm: LLMClient, agent: str, prompts_dir: Path | None = None) -> Proposal | None:
    pdir = prompts_dir or ROOT / "prompts"
    path = pdir / f"{PROMPT_FILES[agent]}.md"
    old = path.read_text(encoding="utf-8")
    fb = [f for f in db.feedback(only_unapplied=True)
          if agent_of(f["output_ref"]) == agent and (f["verdict"] != "đúng" or f["prompt_suggestion"])]
    if not fb:
        return None
    items = "\n".join(f"- [{f['verdict']}] {f['output_ref']}: {f['comment']} | đề xuất: {f['prompt_suggestion']}" for f in fb)
    prompt = (f"Dưới đây là PROMPT HIỆN TẠI của {agent} và các phản hồi rà soát. Hãy sửa prompt tối thiểu để khắc phục "
              "các lỗi được nêu, GIỮ NGUYÊN mọi quy tắc chống bịa số liệu/yêu cầu bằng chứng nguyên văn/không trộn dự án. "
              "Trả về TOÀN BỘ prompt mới (chỉ nội dung prompt, không giải thích, không bọc ```).\n\n"
              f"=== PROMPT HIỆN TẠI ===\n{old}\n\n=== PHẢN HỒI ===\n{items}")
    new = llm.complete(prompt, max_tokens=6000).strip()
    new = re.sub(r"^```\w*\n|\n```$", "", new)
    for must in _MUST_KEEP:
        if must in old and must not in new:
            raise ValueError(f"Prompt đề xuất bỏ mất quy tắc bắt buộc ('{must}') – từ chối")
    if not _VER.search(new):               # model bỏ dòng version -> lấy dòng version của bản cũ
        first = old.split("\n", 1)[0]
        new = (first + "\n" if _VER.search(first) else "") + new
    new_v, ov, nv = bump_version(new)
    diff = "\n".join(difflib.unified_diff(old.splitlines(), new_v.splitlines(), "hiện tại", "đề xuất", lineterm=""))
    return Proposal(agent, old, new_v, diff, [f["id"] for f in fb], ov, nv)


def apply(db: Database, p: Proposal, approver: str = "", prompts_dir: Path | None = None) -> Path:
    pdir = prompts_dir or ROOT / "prompts"
    path = pdir / f"{PROMPT_FILES[p.agent]}.md"
    path.write_text(p.new_text, encoding="utf-8")
    log = pdir / "CHANGELOG.md"
    entry = (f"- {p.new_version} – {date.today():%d/%m/%Y} – {p.agent}: sửa theo {len(p.feedback_ids)} phản hồi rà soát"
             f" (feedback #{', #'.join(map(str, p.feedback_ids))})" + (f"; duyệt: {approver}" if approver else "") + "\n")
    log.write_text((log.read_text(encoding="utf-8") if log.exists() else "# Lịch sử chỉnh prompt\n") + entry, encoding="utf-8")
    db.mark_feedback_applied(p.feedback_ids)
    return path


def revert(p: Proposal, prompts_dir: Path | None = None) -> None:
    pdir = prompts_dir or ROOT / "prompts"
    (pdir / f"{PROMPT_FILES[p.agent]}.md").write_text(p.old_text, encoding="utf-8")
