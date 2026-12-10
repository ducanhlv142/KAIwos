"""LLMClient trừu tượng: đổi backend chỉ bằng cấu hình (llm.backend)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from abc import ABC, abstractmethod


class LLMError(RuntimeError):
    pass


class LLMClient(ABC):
    @abstractmethod
    def complete(self, prompt: str, system: str = "", max_tokens: int = 4096) -> str: ...

    def research(self, prompt: str, system: str = "") -> str:
        """Gọi model kèm công cụ tìm/đọc web (chỉ đọc). Backend không hỗ trợ thì báo lỗi rõ."""
        raise LLMError("Backend LLM này chưa hỗ trợ tự tìm web; đặt llm.backend = claude_cli")

    def complete_json(self, prompt: str, system: str = "", max_tokens: int = 4096):
        """Gọi model và parse JSON trong câu trả lời (chấp nhận bọc ```json)."""
        text = self.complete(prompt + "\n\nChỉ trả về JSON hợp lệ, không giải thích.", system, max_tokens)
        return extract_json(text)


def extract_json(text: str):
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    cand = m.group(1) if m else text
    # thử kiểu JSON bắt đầu SỚM NHẤT trước (object bọc mảng không bị trả nhầm mảng bên trong)
    cands = sorted(((cand.find(o), o, c) for o, c in (("[", "]"), ("{", "}")) if cand.find(o) != -1))
    for i, _, closer in cands:
        j = cand.rfind(closer)
        if j > i:
            try:
                return json.loads(cand[i:j + 1])
            except json.JSONDecodeError:
                continue
    raise LLMError(f"Không parse được JSON từ câu trả lời: {text[:200]!r}")


class ClaudeCLIClient(LLMClient):
    """Dùng Claude Code đã đăng nhập của người chạy (không cần API key).
    Chạy ở thư mục tạm trống + tắt plugin/MCP/CLAUDE.md để giảm ~50 lần token nạp thừa."""

    def __init__(self, model: str | None = None, timeout: int = 300, exe: str | None = None):
        self.model, self.timeout = model, timeout
        self.exe = exe or shutil.which("claude")
        if not self.exe:
            raise LLMError("Không tìm thấy lệnh 'claude'. Cài Claude Code hoặc đổi llm.backend sang anthropic_api.")

    def complete(self, prompt: str, system: str = "", max_tokens: int = 4096) -> str:
        return self._run(prompt, system, ["--tools", ""], self.timeout)

    def research(self, prompt: str, system: str = "") -> str:
        # Chỉ cấp hai công cụ đọc web: nội dung trang lạ không thể làm model đọc/ghi file hay chạy lệnh trên máy.
        web = "WebSearch,WebFetch"
        return self._run(prompt, system, ["--tools", web, "--allowedTools", web], max(self.timeout, 1200))

    def _run(self, prompt: str, system: str, tool_args: list[str], timeout: int) -> str:
        cmd = [self.exe, "-p", "--output-format", "json", *tool_args, "--no-session-persistence",
               "--strict-mcp-config", "--disable-slash-commands", "--setting-sources", ""]
        if self.model:
            cmd += ["--model", self.model]
        if system:
            cmd += ["--system-prompt", system]
        with tempfile.TemporaryDirectory(prefix="kaiwos_llm_") as cwd:
            try:
                r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                   timeout=timeout, cwd=cwd)
            except subprocess.TimeoutExpired as e:
                raise LLMError(f"claude CLI quá {timeout}s chưa trả lời") from e
        if r.returncode != 0:
            raise LLMError(f"claude CLI lỗi ({r.returncode}): {(r.stderr or r.stdout)[:300]}")
        try:
            data = json.loads(r.stdout)
        except json.JSONDecodeError as e:
            raise LLMError(f"Đầu ra claude CLI không phải JSON: {r.stdout[:200]!r}") from e
        if data.get("is_error"):
            raise LLMError(f"claude CLI báo lỗi: {data.get('result')}")
        return data.get("result", "")


class AnthropicAPIClient(LLMClient):
    def __init__(self, model: str, api_key: str | None = None):
        import anthropic
        key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise LLMError("Thiếu ANTHROPIC_API_KEY trong .env")
        self.client, self.model = anthropic.Anthropic(api_key=key), model

    def complete(self, prompt: str, system: str = "", max_tokens: int = 4096) -> str:
        msg = self.client.messages.create(model=self.model, max_tokens=max_tokens, system=system or "",
                                          messages=[{"role": "user", "content": prompt}])
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


class FakeClient(LLMClient):
    """Dùng cho test: trả lần lượt các câu trả lời đã định sẵn."""

    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def complete(self, prompt: str, system: str = "", max_tokens: int = 4096) -> str:
        self.calls.append(prompt)
        return self.replies.pop(0)


def make_client(settings: dict) -> LLMClient:
    cfg = settings.get("llm", {})
    backend, model = cfg.get("backend", "claude_cli"), cfg.get("model")
    if backend == "claude_cli":
        return ClaudeCLIClient(model)
    if backend == "anthropic_api":
        from dotenv import load_dotenv
        load_dotenv()
        return AnthropicAPIClient(model)
    raise LLMError(f"llm.backend không hợp lệ: {backend}")
