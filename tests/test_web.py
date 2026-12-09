import json

import httpx

from kaiwos.collectors.web import classify_block, collect_urls
from kaiwos.db import Database
from kaiwos.llm import FakeClient

PAGE = "<html><body>" + "<p>Kết quả LCNT gói AWOS giả lập, nhà thầu ABC trúng 900.000.000 đồng.</p>" * 10 + "</body></html>"
REPLY = json.dumps({"tenders": [{"package_name": "Gói AWOS giả lập", "award_price": 9e8, "winner": "ABC",
                                 "evidence": "nhà thầu ABC trúng 900.000.000 đồng", "confidence": "Trung bình"}],
                    "unit_prices": []})


def test_classify_block():
    assert "captcha" in classify_block(200, "<div class='g-recaptcha'></div>", "x" * 500).lower()
    assert "403" in classify_block(403, "", "")
    assert "JavaScript" in classify_block(200, "<script>app()</script>", "ít")
    assert classify_block(200, PAGE, "x" * 500) == ""


def test_collect_logs_blocked_and_ingests_ok(tmp_path):
    def handler(req: httpx.Request):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if "captcha" in req.url.path:
            return httpx.Response(200, text="<html><script src=recaptcha></script>captcha</html>")
        if "blocked" in req.url.path:
            return httpx.Response(403, text="no")
        return httpx.Response(200, text=PAGE)

    db = Database(":memory:")
    c = httpx.Client(transport=httpx.MockTransport(handler))
    rep = collect_urls(db, FakeClient([REPLY]), "TEST",
                       ["https://x.test/captcha", "https://x.test/blocked", "https://x.test/ok"],
                       raw_dir=tmp_path, delay=0, client=c)
    assert rep.fetched == 1 and rep.tenders == 1 and len(rep.blocked) == 2
    assert len(db.list_inaccessible("TEST")) == 2
    t = db.tenders("TEST")[0]
    assert t["confidence"] == "Trung bình" and (tmp_path / next(iter(p.name for p in tmp_path.iterdir()))).exists()
