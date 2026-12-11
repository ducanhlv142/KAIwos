import pytest

from kaiwos.llm import FakeClient, LLMError, extract_json, make_client


def test_extract_json_variants():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Kết quả: [{"x": 2}] hết') == [{"x": 2}]
    with pytest.raises(LLMError):
        extract_json("không có json")


def test_complete_json_with_fake():
    c = FakeClient(['{"ok": true}'])
    assert c.complete_json("hỏi") == {"ok": True} and "JSON" in c.calls[0]


def test_make_client_invalid():
    with pytest.raises(LLMError):
        make_client({"llm": {"backend": "khong_co"}})


def test_extract_json_object_wrapping_list():
    assert extract_json('{"requirements": [{"a": 1}]}') == {"requirements": [{"a": 1}]}
    assert extract_json('Kết quả {"t": [1], "u": [2]} xong') == {"t": [1], "u": [2]}


def test_cli_passes_multiline_system_prompt_by_file_and_reports_reason(monkeypatch):
    import json
    import subprocess
    from pathlib import Path

    import pytest

    from kaiwos.llm import LLMError
    from kaiwos.llm.client import ClaudeCLIClient

    seen = {}

    def fake_run(cmd, **kw):
        assert not any("\n" in str(a) for a in cmd)          # cmd.exe sẽ cắt tham số nhiều dòng
        seen["system"] = Path(cmd[cmd.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
        body = {"is_error": seen.get("fail", False), "result": "Đã hết hạn mức" if seen.get("fail") else "ok"}
        return subprocess.CompletedProcess(cmd, 1 if seen.get("fail") else 0, json.dumps(body), "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    client = ClaudeCLIClient(exe="claude")
    assert client.complete("x", system="Dòng một\nDòng hai") == "ok" and seen["system"] == "Dòng một\nDòng hai"
    seen["fail"] = True
    with pytest.raises(LLMError, match="Đã hết hạn mức"):
        client.complete("x", system="a")
