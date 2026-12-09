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
