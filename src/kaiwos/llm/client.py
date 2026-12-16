"""LLMClient trừu tượng: đổi backend chỉ bằng cấu hình (llm.backend)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import warnings
from abc import ABC, abstractmethod
from pathlib import Path


class LLMError(RuntimeError):
    pass


class LLMClient(ABC):
    @abstractmethod
    def complete(self, prompt: str, system: str = "", max_tokens: int = 4096) -> str: ...

    step: str | None = None          # agent/lệnh đang chạy, để biết bước nào tốn token
    project: str | None = None
    on_usage = None                  # hàm nhận một bản ghi usage (VD ghi vào CSDL)

    def _record(self, tokens: dict | None, *, backend: str, model: str | None, cost: float | None = None) -> None:
        """tokens theo tên trường của Anthropic; None = backend không trả về."""
        t = tokens or {}
        u = {"step": self.step, "project": self.project, "backend": backend, "model": model, "cost_usd": cost,
             "input_tokens": t.get("input_tokens"), "output_tokens": t.get("output_tokens"),
             "cache_read_tokens": t.get("cache_read_input_tokens"),
             "cache_write_tokens": t.get("cache_creation_input_tokens")}
        self.__dict__.setdefault("usage", []).append(u)
        if self.on_usage:
            try:
                self.on_usage(u)
            except Exception as e:  # noqa: BLE001 - không ghi được số đo thì vẫn giữ câu trả lời đã tốn tiền
                warnings.warn(f"Không ghi được số token: {e}")

    def usage_summary(self) -> str:
        calls = self.__dict__.get("usage", [])
        if not calls:
            return "LLM: không gọi lần nào."
        known = [c for c in calls if c["input_tokens"] is not None and c["output_tokens"] is not None]
        n = lambda k: f"{sum(c[k] or 0 for c in known):,}".replace(",", ".")
        text = f"LLM: {len(calls)} lần gọi"
        if known:
            text += (f"; token vào {n('input_tokens')}, đọc cache {n('cache_read_tokens')}, "
                     f"ghi cache {n('cache_write_tokens')}, ra {n('output_tokens')}")
        if len(known) < len(calls):
            text += f"; {len(calls) - len(known)} lần không rõ số token"
        return text

    def research(self, prompt: str, system: str = "") -> str:
        """Gọi model kèm công cụ tìm/đọc web (chỉ đọc). Backend không hỗ trợ thì báo lỗi rõ."""
        raise LLMError("Backend LLM này chưa hỗ trợ tự tìm web; đặt llm.backend = claude_cli")

    def complete_json_research(self, prompt: str, system: str = ""):
        """Như research() nhưng câu trả lời là JSON."""
        return extract_json(self.research(prompt + "\n\nChỉ trả về JSON hợp lệ, không giải thích.", system))

    def complete_json(self, prompt: str, system: str = "", max_tokens: int = 4096):
        """Gọi model và parse JSON trong câu trả lời (chấp nhận bọc ```json). JSON hỏng thì gọi lại một lần."""
        ask = prompt + "\n\nChỉ trả về JSON hợp lệ, không giải thích."
        try:
            return extract_json(self.complete(ask, system, max_tokens))
        except LLMError as e:
            if "parse được JSON" not in str(e):
                raise
        return extract_json(self.complete(
            ask + "\nLần trước JSON không hợp lệ: nhớ viết \\\" cho mọi dấu ngoặc kép nằm trong chuỗi, "
                  "không để câu trả lời dang dở, viết ghi chú ngắn.", system, max_tokens))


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
        with tempfile.TemporaryDirectory(prefix="kaiwos_llm_") as cwd:
            if system:
                # KHÔNG truyền prompt nhiều dòng làm tham số: trên Windows 'claude' là file .CMD,
                # cmd.exe cắt tham số tại dòng đầu tiên. Ghi ra file rồi đưa đường dẫn.
                path = Path(cwd) / "system.md"
                path.write_text(system, encoding="utf-8")
                cmd += ["--system-prompt-file", str(path)]
            try:
                r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                   timeout=timeout, cwd=cwd)
            except subprocess.TimeoutExpired as e:
                self._record(None, backend="claude_cli", model=self.model)
                raise LLMError(f"claude CLI quá {timeout}s chưa trả lời") from e
        try:
            data = json.loads(r.stdout)
        except json.JSONDecodeError:
            data = None
        self._record((data or {}).get("usage"), backend="claude_cli", model=self.model,
                     cost=(data or {}).get("total_cost_usd"))          # lượt lỗi cũng có thể đã tốn token
        if r.returncode != 0 or (data or {}).get("is_error"):
            raise LLMError(_cli_error(r.returncode, data, r.stderr or r.stdout))
        if data is None:
            raise LLMError(f"Đầu ra claude CLI không phải JSON: {r.stdout[:200]!r}")
        return data.get("result", "")


def _cli_error(code: int, data: dict | None, raw: str) -> str:
    """Lấy đúng câu báo lỗi (trường 'result') thay vì in khối JSON thống kê bị cắt cụt."""
    if not data:
        return f"claude CLI lỗi ({code}): {raw.strip()[:500]}"
    reason = data.get("result") or "; ".join(map(str, data.get("errors") or [])) or data.get("subtype") or "không rõ"
    status = f", HTTP {data['api_error_status']}" if data.get("api_error_status") else ""
    return f"claude CLI báo lỗi ({code}{status}): {str(reason)[:500]}"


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
        u = getattr(msg, "usage", None)
        self._record(u.model_dump() if hasattr(u, "model_dump") else None, backend="anthropic_api", model=self.model)
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


class FakeClient(LLMClient):
    """Dùng cho test: trả lần lượt các câu trả lời đã định sẵn."""

    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def complete(self, prompt: str, system: str = "", max_tokens: int = 4096) -> str:
        self.calls.append(prompt)
        self._record(None, backend="fake", model=None)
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
