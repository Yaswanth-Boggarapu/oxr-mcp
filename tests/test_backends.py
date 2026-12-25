import pytest
from pypdf import PdfWriter

from poneglyph.backends import FREE_API, OXR_FREE, SELF_HOSTED, SOMARK, SOMARK_API, pick
from poneglyph.config import Settings
from poneglyph.pages import count_pages


def _pdf(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    import io
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_backend_choice():
    assert pick(None, None) == (OXR_FREE, FREE_API)
    assert pick("https://free-oxr.somark.cn/api/v1", None)[0] is OXR_FREE
    assert pick("http://localhost:8000/v1", None) == (SELF_HOSTED, "http://localhost:8000/v1")
    # a SoMark key is an explicit choice and wins over the OXR URL
    assert pick("http://localhost:8000/v1", "sk-x") == (SOMARK, SOMARK_API)
    assert pick(None, "sk-x", "https://somark.cn/api/v1") == (SOMARK, "https://somark.cn/api/v1")


def test_somark_key_from_plugin_setting(monkeypatch):
    for var in ("OXR_BASE_URL", "OXR_API_KEY", "OXR_POLL_INTERVAL", "SOMARK_BASE_URL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("SOMARK_API_KEY", "sk-abc")
    s = Settings.from_env()
    assert s.backend is SOMARK and s.base_url == SOMARK_API and s.api_key == "sk-abc"
    assert s.poll_interval == 3  # SoMark asks for 3 to 5 seconds between checks


def test_blank_somark_setting_keeps_free_api(monkeypatch):
    monkeypatch.setenv("SOMARK_API_KEY", "${user_config.somark_api_key}")
    monkeypatch.delenv("OXR_BASE_URL", raising=False)
    assert Settings.from_env().backend is OXR_FREE


def test_count_pages():
    assert count_pages(_pdf(3), "a.pdf") == 3
    assert count_pages(b"\x89PNG...", "scan.png") == 1
    assert count_pages(b"not a pdf", "broken.pdf") is None  # unknown: let the service judge
    assert count_pages(b"II*\x00", "multi.tiff") is None


@pytest.fixture
def server_with(monkeypatch, tmp_path):
    monkeypatch.setenv("OXR_CACHE_DIR", str(tmp_path))
    import poneglyph.server as server

    def use(backend):
        monkeypatch.setattr(server, "settings", Settings(
            backend=backend, base_url="http://x", api_key="k", mode="async",
            timeout=5, poll_interval=0.01, cache_dir=tmp_path))
        return server
    return use


def test_free_api_limits_fail_early_with_a_way_forward(server_with):
    from mcp.server.mcpserver.exceptions import ToolError
    server = server_with(OXR_FREE)
    server._check_limits(_pdf(20), "ok.pdf")  # exactly at the limit is fine
    with pytest.raises(ToolError, match=r"thesis.pdf has 41 pages; SoMark's free OXR API accepts at most 20.*SoMark API key"):
        server._check_limits(_pdf(41), "thesis.pdf")
    with pytest.raises(ToolError, match=r"accepts at most 10 MB.*own OXR server"):
        server._check_limits(b"%PDF" + b"0" * (11 * 2**20), "big.pdf")


def test_somark_and_self_hosted_limits(server_with):
    from mcp.server.mcpserver.exceptions import ToolError
    server_with(SOMARK)._check_limits(_pdf(41), "thesis.pdf")  # 41 pages is fine on SoMark
    with pytest.raises(ToolError, match="at most 300 pages"):
        server_with(SOMARK)._check_limits(_pdf(301), "huge.pdf")
    server_with(SELF_HOSTED)._check_limits(_pdf(301), "huge.pdf")  # your server, your limits
