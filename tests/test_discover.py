import json
from datetime import date

import httpx
import pytest

from kaiwos.agents.agent1 import Agent1
from kaiwos.collectors.discover import build_prompt, discover, public_url
from kaiwos.collectors.web import collect_urls, is_official
from kaiwos.db import Database
from kaiwos.llm import FakeClient, LLMError


class WebFake(FakeClient):
    def __init__(self, found, replies=()):
        super().__init__(replies)
        self.found = found

    def research(self, prompt, system=""):
        return json.dumps({"candidates": self.found})


@pytest.mark.parametrize("url, ok", [
    ("https://vatm.vn/a", True), ("http://localhost/x", False), ("http://127.0.0.1/x", False),
    ("http://192.168.1.5/", False), ("http://169.254.169.254/latest", False), ("http://2130706433/", False),
    ("file:///c:/x", False), ("https://user:pw@vatm.vn/", False), ("http://nas.local/", False)])
def test_public_url(url, ok):
    assert public_url(url) is ok


def test_discover_filters_and_dedupes():
    llm = WebFake([{"url": "https://vatm.vn/a"}, {"url": "https://vatm.vn/a"}, {"url": "http://127.0.0.1/"},
                   {"url": "https://old.vn/b"}, "rác"])
    assert [c["url"] for c in discover(llm, skip={"https://old.vn/b"})] == ["https://vatm.vn/a"]


def test_prompt_is_generic():
    p = build_prompt(3, date(2026, 12, 10), None, None, 10)
    assert "2023-12-10" in p and "AWOS-04" not in p and "VTD" not in p


def test_backend_without_web_search_says_so():
    with pytest.raises(LLMError):
        discover(FakeClient([]))


PAGE = "<html><body><p>" + "Gói thầu AWOS sân bay Giả Lập, giá trúng thầu 900.000.000 đồng. " * 8 + "</p></body></html>"
REPLY = json.dumps({"tenders": [{"package_name": "AWOS Giả Lập", "award_price": 900000000, "confidence": "Cao",
                                 "evidence": "giá trúng thầu 900.000.000 đồng"}], "unit_prices": []})


def _client():
    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(403) if "chan" in req.url.path else httpx.Response(200, text=PAGE)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_collect_caps_confidence_skips_known_and_logs_blocked(tmp_path):
    db = Database(":memory:")
    urls = ["https://bao.example.com/tin", "https://x.example.com/chan"]
    rep = collect_urls(db, FakeClient([REPLY]), "T", urls, tmp_path, delay=0, client=_client())
    assert rep.fetched == 1 and rep.tenders == 1 and len(rep.blocked) == 1
    assert db.tenders("T")[0]["confidence"] == "Trung bình"
    again = collect_urls(db, FakeClient([]), "T", urls[:1], tmp_path, delay=0, client=_client())
    assert again.skipped == urls[:1] and len(db.tenders("T")) == 1
    assert is_official("https://vatm.vn/x") and not is_official("https://vatm.vn.evil.com/")


def test_bad_llm_reply_on_one_page_does_not_abort(tmp_path):
    rep = collect_urls(Database(":memory:"), FakeClient(["không phải json", "vẫn hỏng", REPLY]), "T",
                       ["https://a.example.com/1", "https://a.example.com/2"], tmp_path, delay=0, client=_client())
    assert len(rep.errors) == 1 and rep.tenders == 1


def test_agent1_search_failure_is_a_warning_not_a_crash(tmp_path):
    res = Agent1(Database(":memory:"), FakeClient([]), {}).run("T", manual_dir=tmp_path, output_root=tmp_path / "o",
                                                               search=True)
    assert any("Không tự tìm web được" in w for w in res.warnings) and res.files
