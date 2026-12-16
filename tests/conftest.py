import pytest


@pytest.fixture(autouse=True)
def _output_rieng(tmp_path_factory, monkeypatch):
    """Test không bao giờ đọc/ghi/chuyển dữ liệu thật trong output/ hay data/."""
    monkeypatch.setenv("KAIWOS_OUTPUT_DIR", str(tmp_path_factory.mktemp("output")))
