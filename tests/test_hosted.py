"""Hosted mode: the server run with ``poneglyph serve``, driven over HTTP."""

import json
import os
import socket
import subprocess
import sys
import time

import anyio
import httpx2 as httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from poneglyph import hosted

from mock_oxr import CALLS

# ---------------------------------------------------------------- unit tests


def test_rate_limiter_window():
    limits = hosted.RateLimiter()
    for t in (0, 10):
        assert limits.check("a", 2, 60, now=t) is None
        limits.add("a", now=t)
    assert limits.check("a", 2, 60, now=20) == pytest.approx(40)
    assert limits.check("b", 2, 60, now=20) is None  # other keys are separate
    assert limits.check("a", 2, 60, now=61) is None  # the first event left the window
    limits.sweep(now=69)
    assert len(limits) == 1  # "b" had no events; "a" still has the one from t=10
    limits.sweep(now=71)
    assert len(limits) == 0  # nothing is kept once its window has passed


def test_session_docs_are_separate_and_bounded():
    docs = hosted.SessionDocs(max_sessions=2)
    docs.add("s1", "aaaaaaaaaaaa")
    docs.add("s1", "aaaaaaaaaaaa")
    docs.add("s2", "bbbbbbbbbbbb")
    assert docs.get("s1") == ["aaaaaaaaaaaa"] and docs.get("s2") == ["bbbbbbbbbbbb"]
    docs.add(None, "cccccccccccc")  # no session id: nothing recorded
    docs.add("s3", "dddddddddddd")
    assert docs.get("s1") == [] and docs.get(None) == []


def test_header_ignores_blank_and_placeholders():
    assert hosted.header({"x-somark-key": "  sk-abc "}, "x-somark-key") == "sk-abc"
    assert hosted.header({"x-somark-key": ""}, "x-somark-key") is None
    assert hosted.header({"x-somark-key": "${user_config.somark_api_key}"}, "x-somark-key") is None
    assert hosted.header(None, "x-somark-key") is None


def test_client_ip_uses_the_last_forwarded_entry():
    assert hosted.client_ip({"x-forwarded-for": "6.6.6.6, 1.2.3.4"}) == "1.2.3.4"
    assert hosted.client_ip({}) == "unknown"


def test_prune_removes_only_old_files(tmp_path):
    (tmp_path / "pending").mkdir()
    old = [tmp_path / "aaaaaaaaaaaa.json", tmp_path / "pending" / "aaaaaaaaaaaa.json"]
    new = tmp_path / "bbbbbbbbbbbb.json"
    for path in (*old, new):
        path.write_text("{}")
    past = time.time() - 25 * 3600
    for path in old:
        os.utime(path, (past, past))
    assert hosted.prune(tmp_path, 24) == 2
    assert new.exists() and not any(p.exists() for p in old)


@pytest.mark.parametrize("url, words", [
    ("http://127.0.0.1/x.pdf", "private or internal"),
    ("http://169.254.169.254/opc/v2/instance/", "private or internal"),
    ("http://[::1]/x.pdf", "private or internal"),
    ("https://example.com:8443/x.pdf", "standard web ports"),
    ("ftp://example.com/x.pdf", "http(s)"),
])
def test_safe_download_refuses_internal_targets(url, words):
    async def run():
        with pytest.raises(hosted.HostedError, match=words.replace("(", r"\(").replace(")", r"\)")):
            await hosted.safe_download(url, 1024)
    anyio.run(run)


# ---------------------------------------------------------------- over HTTP


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def start_server(tmp_path, oxr_url):
    procs = []

    def start(**extra):
        port = _free_port()
        env = {
            **os.environ,
            "OXR_BASE_URL": oxr_url, "SOMARK_BASE_URL": oxr_url,
            "OXR_CACHE_DIR": str(tmp_path / f"cache-{port}"), "OXR_POLL_INTERVAL": "0.05",
            "PONEGLYPH_ALLOW_PRIVATE_URLS": "1", "PONEGLYPH_UPLOADS_PER_HOUR": "2",
            **extra,
        }
        proc = subprocess.Popen([sys.executable, "-m", "poneglyph", "serve", "--port", str(port)],
                                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        procs.append(proc)
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                if httpx.get(f"{base}/health").status_code == 200:
                    return base
            except httpx.HTTPError:
                time.sleep(0.1)
        proc.kill()
        raise RuntimeError(proc.stderr.read().decode())

    yield start
    for proc in procs:
        proc.terminate()
        proc.wait(timeout=10)


async def _session(base, body, **headers):
    async with httpx.AsyncClient(headers=headers, timeout=60) as client:
        async with streamable_http_client(f"{base}/mcp", http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await body(session)


def _data(result):
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)


def _error(result) -> str:
    assert result.is_error
    return result.content[0].text


def test_hosted_server_end_to_end(start_server, oxr_url, tmp_path):
    base = start_server()
    files = oxr_url.removesuffix("/api/v1") + "/files"
    health = httpx.get(f"{base}/health").json()
    assert health["hosted"] is True and health["version"] == "0.4.1"

    async def first(session):
        tools = {t.name for t in (await session.list_tools()).tools}
        assert tools == {"parse_document", "list_documents", "get_blocks", "get_tables", "get_markdown"}

        local = tmp_path / "secret.pdf"
        local.write_bytes(b"%PDF-1.7 local")
        assert "only parse public http(s) URLs" in _error(
            await session.call_tool("parse_document", {"source": str(local)}))

        done = _data(await session.call_tool("parse_document", {"source": f"{files}/hosted-a.pdf"}))
        assert done["status"] == "done" and done["cached"] is False
        assert done["parsed_by"] == "your OXR server" and "24 hours" in done["server_notice"]
        listed = _data(await session.call_tool("list_documents", {}))
        assert [d["doc_id"] for d in listed["documents"]] == [done["doc_id"]]

        _data(await session.call_tool("parse_document", {"source": f"{files}/hosted-b.pdf"}))
        assert "per hour" in _error(
            await session.call_tool("parse_document", {"source": f"{files}/hosted-c.pdf"}))
        before = CALLS["parse"]
        again = _data(await session.call_tool("parse_document", {"source": f"{files}/hosted-a.pdf"}))
        assert again["cached"] is True and CALLS["parse"] == before  # cache hits are not limited
        return done["doc_id"]

    doc_id = anyio.run(lambda: _session(base, first, **{"X-Forwarded-For": "1.2.3.4"}))

    async def other_person(session):
        # A different session sees none of the first person's documents in the list,
        # but a doc_id it already knows still works.
        assert _data(await session.call_tool("list_documents", {}))["count"] == 0
        blocks = _data(await session.call_tool("get_blocks", {"doc_id": doc_id, "types": ["Table"]}))
        assert blocks["total_matches"] == 1
        # Their own address has its own hourly allowance.
        done = _data(await session.call_tool("parse_document", {"source": f"{files}/hosted-c.pdf"}))
        assert done["cached"] is False

    anyio.run(lambda: _session(base, other_person, **{"X-Forwarded-For": "5.6.7.8"}))

    async def with_key(session):
        done = _data(await session.call_tool("parse_document", {"source": f"{files}/hosted-d.pdf"}))
        assert done["parsed_by"] == "SoMark's parsing service"
        assert "never uses customer documents for training" in done["data_notice"]

    anyio.run(lambda: _session(base, with_key, **{"X-Forwarded-For": "1.2.3.4", "X-SoMark-Key": "sk-test"}))

    async def unfilled_placeholder(session):
        done = _data(await session.call_tool("parse_document", {"source": f"{files}/hosted-a.pdf"}))
        assert done["parsed_by"] == "your OXR server"  # the server's own service, not the paid API

    anyio.run(lambda: _session(base, unfilled_placeholder,
                               **{"X-SoMark-Key": "${user_config.somark_api_key}"}))


def test_hosted_server_can_require_a_key(start_server, oxr_url):
    base = start_server(PONEGLYPH_ALLOW_FREE_API="0")
    files = oxr_url.removesuffix("/api/v1") + "/files"

    async def body(session):
        assert "needs your own SoMark API key" in _error(
            await session.call_tool("parse_document", {"source": f"{files}/keyonly.pdf"}))

    anyio.run(lambda: _session(base, body))
