import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import json
from datetime import date

import openpyxl
import docx

from kaiwos.agents.agent2 import Agent2
from kaiwos.db import Database
from kaiwos.legal import LegalStore, Registry
from kaiwos.llm import FakeClient
from test_legal import LAW, fake_embedder

PROJECT_TXT = "Yêu cầu: Nhà thầu phải có doanh thu bình quân tối thiểu 100 tỷ đồng. Thiết bị phải đồng bộ một nhà cung cấp."
PROFILE_TXT = "Doanh thu bình quân hằng năm 262.432.020.722 đồng. Hợp đồng tương tự số GL-01."

REQS = json.dumps({"requirements": [
    {"category": "năng lực tài chính", "requirement": "Doanh thu bình quân tối thiểu 100 tỷ đồng",
     "quote": "doanh thu bình quân tối thiểu 100 tỷ đồng", "page": 3},
    {"category": "yêu cầu kỹ thuật", "requirement": "Thiết bị đồng bộ một nhà cung cấp",
     "quote": "đồng bộ một nhà cung cấp", "page": None}]})
ASSESS = json.dumps({"assessments": [
    {"id": 1, "status": "Đạt", "evidence": "Doanh thu bình quân hằng năm 262.432.020.722 đồng", "basis": ["L1", "L99"],
     "legal_note": "phù hợp", "restrictive": False, "note": ""},
    {"id": 2, "status": "Đạt", "evidence": "BỊA: VTD có chứng nhận hãng", "basis": [], "legal_note": "",
     "restrictive": True, "note": "xem xét kiến nghị"}]})
STRAT = json.dumps({"summary": "Gói thầu giả lập.", "risks": [{"risk": "R1", "likelihood": "Cao", "impact": "Cao",
                    "mitigation": "M"}], "competitors": [], "strategies": [{"option": "Độc lập", "conditions": "c",
                    "pros": "p", "cons": "n", "price_approach": "g", "legal_risk": "r"}],
                    "recommendation": "Độc lập", "technical_differentiators": ["d"], "timeline": ["t"],
                    "open_questions": ["q"], "todo": ["làm A"]})


def _run(tmp_path, replies, with_store=True, with_profile=True):
    pf = tmp_path / "bcnckt.txt"; pf.write_text(PROJECT_TXT, encoding="utf-8")
    cf = tmp_path / "ho_so.txt"; cf.write_text(PROFILE_TXT, encoding="utf-8")
    store = None
    if with_store:
        from kaiwos.readers import read_any
        law = tmp_path / "luat.txt"; law.write_text(LAW, encoding="utf-8")
        store = LegalStore(tmp_path / "vs", embedder=fake_embedder, collection="test_a2")
        store.add_document(read_any(law), doc_no="99/2099/QH99", doc_title="Luật Giả Lập")
    llm = FakeClient(replies)
    res = Agent2(Database(":memory:"), llm, {}, store, Registry(tmp_path / "none.yaml")).run(
        "TEST", project_files=[pf], company_files=[cf] if with_profile else [], output_root=tmp_path / "out",
        as_of=date(2026, 12, 9))
    return res, llm


def test_agent2_end_to_end_guards(tmp_path):
    res, llm = _run(tmp_path, [REQS, ASSESS, STRAT])
    wb = openpyxl.load_workbook(next(f for f in res.files if f.suffix == ".xlsx"))
    ws = wb["Checklist"]
    hdr = next(r for r in range(1, 12) if ws.cell(r, 1).value == "#")
    r1 = [ws.cell(hdr + 1, c).value for c in range(1, 11)]
    r2 = [ws.cell(hdr + 2, c).value for c in range(1, 11)]
    assert r1[4] == "Đạt" and "262.432.020.722" in r1[5]
    assert "Luật Giả Lập" in r1[3] and "chưa xác minh hiệu lực" in r1[3]   # luật chưa có trong registry -> tham khảo
    assert "L99" not in r1[3]                                              # mã Ln bịa bị loại
    assert r2[4] == "Cần bổ sung"                                          # bằng chứng bịa -> không được kết luận Đạt
    assert "hạn chế cạnh tranh" in r2[6] and r2[3] == "CẦN KIỂM TRA"
    d = docx.Document(next(f for f in res.files if f.suffix == ".docx"))
    txt = "\n".join(p.text for p in d.paragraphs)
    assert "Nhận định tham khảo, cần bộ phận pháp chế" in txt and "8. Việc cần làm" in txt
    assert any("Chưa có kết quả Agent 1" in w for w in res.warnings)
    assert len(llm.calls) == 3


def test_agent2_no_profile_no_store(tmp_path):
    res, llm = _run(tmp_path, [REQS, STRAT], with_store=False, with_profile=False)
    assert len(llm.calls) == 2                      # không gọi bước đánh giá khi thiếu hồ sơ năng lực
    assert any("hồ sơ năng lực" in w for w in res.warnings) and any("Kho văn bản" in w for w in res.warnings)
    ws = openpyxl.load_workbook(next(f for f in res.files if f.suffix == ".xlsx"))["Checklist"]
    hdr = next(r for r in range(1, 12) if ws.cell(r, 1).value == "#")
    assert ws.cell(hdr + 1, 5).value == "Cần bổ sung" and ws.cell(hdr + 1, 4).value == "CẦN KIỂM TRA"


def test_json_retry_and_batch_split_keep_the_run_alive():
    from kaiwos.agents.agent2 import Requirement, assess_requirements
    from kaiwos.llm import FakeClient

    assert FakeClient(['{"a": "x "y""}', '{"a": 1}']).complete_json("p") == {"a": 1}
    reqs = [Requirement(i, "Năng lực", f"yc {i}", "q", None, "f") for i in (1, 2)]
    ok = '{"assessments": [{"id": 1, "status": "Cần bổ sung", "note": "n1"}]}'
    # lô 2 yêu cầu hỏng cả hai lần -> chia đôi: yc 1 đọc được, yc 2 vẫn hỏng
    assess_requirements(FakeClient(["x", "x", ok, "x", "x"]), reqs, "", {}, {}, "")
    assert reqs[0].note == "n1" and "Chưa đánh giá được" in reqs[1].note and reqs[1].status == "Cần bổ sung"
