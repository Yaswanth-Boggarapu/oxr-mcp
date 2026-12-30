"""Drive the real server over stdio with an MCP client, against the mock OXR API."""

import json
import os
import sys

import anyio

from poneglyph import server
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mock_oxr import CALLS


def _data(result):
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)


async def _session_run(env, body):
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "poneglyph"], env={**os.environ, **env}
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await body(session)


@pytest.fixture
def make_env(tmp_path, oxr_url):
    def make(mode="async"):
        return {
            "OXR_BASE_URL": oxr_url, "OXR_CACHE_DIR": str(tmp_path / "cache"),
            "OXR_MODE": mode, "OXR_POLL_INTERVAL": "0.05",
        }
    return make


@pytest.fixture
def pdf(tmp_path):
    path = tmp_path / "paper.pdf"
    path.write_bytes(b"%PDF-1.7 fake bytes for the mock")
    return path


def test_full_agent_workflow(make_env, pdf):
    async def body(session):
        tools = {t.name for t in (await session.list_tools()).tools}
        assert tools == {"parse_document", "list_documents", "get_blocks", "get_tables", "get_markdown"}

        before = CALLS["parse"]
        summary = _data(await session.call_tool("parse_document", {"source": str(pdf)}))
        assert summary["pages"] == 2 and summary["cached"] is False
        assert summary["outline"][0] == {"page": 1, "title": "# Layout-Aware Retrieval"}
        doc = summary["doc_id"]

        again = _data(await session.call_tool("parse_document", {"source": str(pdf)}))
        assert again["cached"] is True and again["doc_id"] == doc
        assert CALLS["parse"] == before + 1  # second call never reached OXR

        formulas = _data(await session.call_tool("get_blocks", {"doc_id": doc, "types": ["equation"]}))
        assert formulas["total_matches"] == 1 and formulas["blocks"][0]["content"].startswith("E = mc^2")

        page = _data(await session.call_tool("get_blocks", {"doc_id": doc, "pages": [1], "limit": 2}))
        assert page["total_matches"] == 5 and page["returned"] == 2 and page["next_offset"] == 2

        tables = _data(await session.call_tool("get_tables", {"doc_id": doc}))
        assert tables["count"] == 1
        assert tables["tables"][0]["caption"] == "Table 1: Parsing accuracy."
        assert tables["tables"][0]["rows"][2] == ["OXR", "91.2", "88.4"]

        md = _data(await session.call_tool("get_markdown", {"doc_id": doc}))
        assert md["markdown"].startswith("# Layout-Aware") and md["next_offset"] is None
        tail = _data(await session.call_tool("get_markdown", {"doc_id": doc, "offset": md["total_chars"] - 20}))
        assert tail["markdown"] == md["markdown"][-20:]
        page2 = _data(await session.call_tool("get_markdown", {"doc_id": doc, "pages": [2]}))
        assert page2["markdown"].startswith("<!-- page 2 -->") and "Layout-Aware" not in page2["markdown"]

        listed = _data(await session.call_tool("list_documents", {}))
        assert listed["count"] == 1 and listed["documents"][0]["doc_id"] == doc

    anyio.run(_session_run, make_env(), body)


def test_sync_mode(make_env, pdf):
    async def body(session):
        summary = _data(await session.call_tool("parse_document", {"source": str(pdf), "table_format": "markdown"}))
        assert summary["block_counts"]["Code Block"] == 1

    anyio.run(_session_run, make_env("sync"), body)


def test_errors_reach_the_agent_as_readable_messages(make_env, tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not really a pdf")
    notes = tmp_path / "notes.docx"
    notes.write_bytes(b"x")

    async def body(session):
        cases = [
            ("parse_document", {"source": str(broken)}, "Unable to decode"),
            ("parse_document", {"source": str(tmp_path / "missing.pdf")}, "File not found"),
            ("parse_document", {"source": str(notes)}, "Unsupported file type"),
            ("get_blocks", {"doc_id": "../../etc/passwd"}, "No parsed document"),
        ]
        for tool, args, expected in cases:
            result = await session.call_tool(tool, args)
            assert result.is_error and expected in result.content[0].text, (tool, result.content[0].text)

        # a bad type name is reported with the valid choices
        ok = _data(await session.call_tool("list_documents", {}))
        assert ok["count"] == 0

    anyio.run(_session_run, make_env(), body)


def test_unknown_block_type_lists_valid_types(make_env, pdf):
    async def body(session):
        doc = _data(await session.call_tool("parse_document", {"source": str(pdf)}))["doc_id"]
        result = await session.call_tool("get_blocks", {"doc_id": doc, "types": ["sidebar"]})
        assert result.is_error and "Code Block" in result.content[0].text

    anyio.run(_session_run, make_env(), body)


def test_url_source(make_env, oxr_url):
    url = oxr_url.replace("/api/v1", "/files/report")  # no extension; content-type says PDF

    async def body(session):
        summary = _data(await session.call_tool("parse_document", {"source": url}))
        assert summary["pages"] == 2 and summary["file_name"] == "report.pdf"

    anyio.run(_session_run, make_env(), body)


def test_every_tool_declares_title_and_annotations(make_env):
    """The plugin directory rejects tools without a title and a read-only or destructive hint."""
    async def body(session):
        tools = {t.name: t for t in (await session.list_tools()).tools}
        for name, tool in tools.items():
            assert tool.title, name
            ann = tool.annotations
            assert ann is not None and ann.title, name
            assert ann.read_only_hint is not None or ann.destructive_hint is not None, name
            assert ann.destructive_hint is False, name  # nothing deletes data
        read_only = {n for n, t in tools.items() if t.annotations.read_only_hint}
        assert read_only == {"list_documents", "get_blocks", "get_tables", "get_markdown"}
        assert tools["parse_document"].annotations.open_world_hint is True

    anyio.run(_session_run, make_env(), body)


def test_somark_backend_and_service_errors(make_env, tmp_path):
    def env():
        e = make_env()
        e["SOMARK_API_KEY"] = "sk-test"
        e["SOMARK_BASE_URL"] = e.pop("OXR_BASE_URL")
        return e

    busy = tmp_path / "busy429.pdf"
    quota = tmp_path / "quota.pdf"
    for f in (busy, quota):
        f.write_bytes(b"%PDF-1.7 mock " + f.name.encode())  # different bytes, different cache entries

    async def body(session):
        before = CALLS["busy"]
        summary = _data(await session.call_tool("parse_document", {"source": str(busy)}))
        assert summary["parsed_by"] == "SoMark's parsing service"
        assert "never uses customer documents for training" in summary["data_notice"]
        assert CALLS["busy"] == before + 1  # it was told to wait once, then succeeded

        result = await session.call_tool("parse_document", {"source": str(quota)})
        assert result.is_error and "no pages left" in result.content[0].text

    anyio.run(_session_run, env(), body)


def test_tool_descriptions_state_data_terms_without_instructing_the_model(make_env):
    # The parse tool says where files go and what SoMark keeps, but no tool
    # description tells the model what to do (Anthropic's MCP directory guidelines).
    async def body(session):
        tools = {t.name: t for t in (await session.list_tools()).tools}
        parse = tools["parse_document"].description
        assert "30 days" in parse and "train OXR" in parse
        texts = [(name, tool.description) for name, tool in tools.items()]
        texts.append(("instructions", server.INSTRUCTIONS))
        texts.append(("hosted instructions", server.HOSTED_INSTRUCTIONS))
        for name, description in texts:
            text = description.lower()
            for phrase in ("tell the user", "you should", "you must", "call parse_document",
                           "use get_", "suggest", "ask the user", "before parsing"):
                assert phrase not in text, (name, phrase)

    anyio.run(_session_run, make_env(), body)


def test_slow_parse_returns_pending_then_resumes_without_reuploading(make_env, tmp_path):
    slow = tmp_path / "slow.pdf"
    slow.write_bytes(b"%PDF-1.7 a slow document")
    env = {**make_env(), "OXR_WAIT": "0.1", "OXR_POLL_INTERVAL": "0.05"}

    async def body(session):
        before = CALLS["parse"]
        first = _data(await session.call_tool("parse_document", {"source": str(slow)}))
        assert first["status"] == "pending" and "call parse_document again" in first["message"]

        for _ in range(20):  # the mock finishes after 8 status checks
            reply = _data(await session.call_tool("parse_document", {"source": str(slow)}))
            if reply["status"] == "done":
                break
        assert reply["status"] == "done" and reply["pages"] == 2 and reply["cached"] is False
        assert CALLS["parse"] == before + 1  # uploaded once, however many times we asked

        again = _data(await session.call_tool("parse_document", {"source": str(slow)}))
        assert again["status"] == "done" and again["cached"] is True

    anyio.run(_session_run, env, body)


def test_repeat_url_parse_skips_the_download(make_env, oxr_url):
    url = oxr_url.replace("/api/v1", "/files/paper-for-cache")

    async def body(session):
        downloads = CALLS["download"]
        first = _data(await session.call_tool("parse_document", {"source": url}))
        assert first["status"] == "done" and first["cached"] is False
        assert CALLS["download"] == downloads + 1

        again = _data(await session.call_tool("parse_document", {"source": url}))
        assert again["cached"] is True and again["doc_id"] == first["doc_id"]
        assert CALLS["download"] == downloads + 1  # answered without fetching the URL

        fresh = _data(await session.call_tool("parse_document", {"source": url, "refresh": True}))
        assert fresh["cached"] is False and CALLS["download"] == downloads + 2  # refresh re-downloads

    anyio.run(_session_run, make_env(), body)


def test_pending_url_parse_resumes_without_downloading_again(make_env, oxr_url):
    url = oxr_url.replace("/api/v1", "/files/slow-paper")  # "slow" makes the mock take 8 checks
    env = {**make_env(), "OXR_WAIT": "0.1", "OXR_POLL_INTERVAL": "0.05"}

    async def body(session):
        downloads, uploads = CALLS["download"], CALLS["parse"]
        first = _data(await session.call_tool("parse_document", {"source": url}))
        assert first["status"] == "pending"
        for _ in range(20):
            reply = _data(await session.call_tool("parse_document", {"source": url}))
            if reply["status"] == "done":
                break
        assert reply["status"] == "done"
        assert CALLS["download"] == downloads + 1 and CALLS["parse"] == uploads + 1

    anyio.run(_session_run, env, body)
