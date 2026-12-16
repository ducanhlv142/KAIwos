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


def test_usage_recorded_to_db_and_summarised(tmp_path, monkeypatch):
    import json
    import subprocess

    from kaiwos.db import Database
    from kaiwos.llm import ClaudeCLIClient

    reply = {"result": "ok", "total_cost_usd": 0.01,
             "usage": {"input_tokens": 1200, "output_tokens": 30, "cache_read_input_tokens": 5}}
    replies = [json.dumps(reply), json.dumps({"result": "ok"})]
    monkeypatch.setattr(subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, replies.pop(0), ""))
    llm = ClaudeCLIClient("m", exe="claude")
    with Database(tmp_path / "k.db") as db:
        llm.on_usage, llm.step = db.add_llm_usage, "agent2"
        llm.complete("a")
        llm.complete("b")
        rows = db.conn.execute("SELECT step, input_tokens, output_tokens FROM llm_usage ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [("agent2", 1200, 30), ("agent2", None, None)]
    s = llm.usage_summary()
    assert "2 lần gọi" in s and "1.200" in s and "1 lần không rõ" in s
