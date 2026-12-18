"""MCP server that lets an agent parse documents with OXR and query the result by block."""

import logging
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

import httpx2 as httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from .blocks import BLOCK_TYPES, iter_blocks, page_markdown, summarize, table_rows
from .client import OXRClient, OXRError, ParseOptions
from .config import Settings
from .router import NeedleRouter
from .store import DocumentStore, document_id

SUPPORTED = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
MAX_BYTES = 100 * 1024 * 1024

INSTRUCTIONS = f"""\
Parse PDFs and page images with OXR, then read them block by block.
Call parse_document first; it returns a doc_id and an outline. Results are cached,
so parsing the same file again is free. Then use get_blocks to pull only the parts
you need (block types: {", ".join(BLOCK_TYPES)}), get_tables for tables as rows,
and get_markdown for running text. Pages are numbered from 1.
route_query maps a plain-English request to one of these tool calls locally.
"""

# stdout carries the MCP protocol; keep per-request HTTP logs off stderr too
logging.getLogger("httpx2").setLevel(logging.WARNING)

settings = Settings.from_env()
store = DocumentStore(settings.cache_dir)
oxr = OXRClient(settings)
mcp = MCPServer("oxr", instructions=INSTRUCTIONS)
_router = NeedleRouter()


def _load(doc_id: str) -> dict:
    record = store.get(doc_id.strip().lower())
    if record is None:
        raise ToolError(f"No parsed document with id {doc_id!r}. Call parse_document first.")
    return record


async def _read_source(source: str) -> tuple[bytes, str]:
    if urlparse(source).scheme in {"http", "https"}:
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=60) as client:
                resp = await client.get(source)
                resp.raise_for_status()
        except httpx.HTTPError as error:
            raise ToolError(f"Could not download {source}: {error}") from None
        name = Path(urlparse(source).path).name or "document.pdf"
        if Path(name).suffix.lower() not in SUPPORTED:
            name += ".pdf" if "pdf" in resp.headers.get("content-type", "") else ""
        data = resp.content
    else:
        path = Path(source).expanduser()
        if not path.is_file():
            raise ToolError(f"File not found: {path}")
        name, data = path.name, path.read_bytes()

    if Path(name).suffix.lower() not in SUPPORTED:
        raise ToolError(f"Unsupported file type for {name}. Supported: {', '.join(sorted(SUPPORTED))}")
    if len(data) > MAX_BYTES:
        raise ToolError(f"{name} is {len(data) // 2**20} MB; the limit is {MAX_BYTES // 2**20} MB")
    return data, name


@mcp.tool()
async def parse_document(
    source: Annotated[str, Field(description="Local file path or http(s) URL of a PDF or page image")],
    keep_header_footer: Annotated[bool, Field(description="Keep page headers and footers")] = False,
    table_format: Annotated[Literal["html", "markdown"], Field(description="How OXR writes tables")] = "html",
    refresh: Annotated[bool, Field(description="Parse again even if a cached result exists")] = False,
) -> dict:
    """Parse a document with OXR. Returns a doc_id, page count, block counts by type and an outline of titles."""
    data, name = await _read_source(source)
    options = ParseOptions(keep_header_footer=keep_header_footer, table_format=table_format)
    doc_id = document_id(data, options)

    record = None if refresh else store.get(doc_id)
    cached = record is not None
    if record is None:
        try:
            parsed = await oxr.parse(data, name, options)
        except OXRError as error:
            raise ToolError(str(error)) from None
        record = store.put(doc_id, source, options, parsed)

    return {**summarize(record), "cached": cached}


@mcp.tool()
def list_documents() -> dict:
    """List documents already parsed and cached, newest first."""
    docs = [
        {
            "doc_id": r["doc_id"],
            "file_name": r["file_name"],
            "pages": len(r["pages"]),
            "parsed_at": r["parsed_at"],
        }
        for r in store.all()
    ]
    return {"count": len(docs), "documents": docs}


@mcp.tool()
def get_blocks(
    doc_id: str,
    types: Annotated[list[str] | None, Field(description="Block types to keep, e.g. ['Table', 'Formula']. Omit for all")] = None,
    pages: Annotated[list[int] | None, Field(description="1-based page numbers. Omit for all pages")] = None,
    contains: Annotated[str | None, Field(description="Keep only blocks whose text contains this (case-insensitive)")] = None,
    limit: Annotated[int, Field(ge=1, le=500)] = 50,
    offset: Annotated[int, Field(ge=0)] = 0,
) -> dict:
    """Return blocks in reading order, filtered by type, page and text. Each block has its type, content and bounding box."""
    record = _load(doc_id)
    try:
        matches = list(iter_blocks(record, types=types, pages=pages, query=contains))
    except ValueError as error:
        raise ToolError(str(error)) from None
    window = matches[offset : offset + limit]
    end = offset + len(window)
    return {
        "total_matches": len(matches),
        "returned": len(window),
        "next_offset": end if end < len(matches) else None,
        "blocks": window,
    }


@mcp.tool()
def get_tables(
    doc_id: str,
    pages: Annotated[list[int] | None, Field(description="1-based page numbers. Omit for all pages")] = None,
    as_rows: Annotated[bool, Field(description="Also return each table as a list of rows of cell text")] = True,
) -> dict:
    """Return every table with its page, nearest caption and, optionally, its cells as rows."""
    record = _load(doc_id)
    tables = []
    for page_no in sorted({b["page"] for b in iter_blocks(record, pages=pages)}):
        page_blocks = list(iter_blocks(record, pages=[page_no]))
        captions = [b for b in page_blocks if b["type"] == "Caption"]
        for block in (b for b in page_blocks if b["type"] == "Table"):
            near = min(captions, key=lambda c: abs(c["order"] - block["order"]), default=None)
            entry = {
                "page": page_no,
                "order": block["order"],
                "caption": near["content"] if near and abs(near["order"] - block["order"]) <= 2 else None,
                "bbox": block["bbox"],
                "content": block["content"],
            }
            if as_rows:
                entry["rows"] = table_rows(block["content"])
            tables.append(entry)
    return {"count": len(tables), "tables": tables}


@mcp.tool()
def get_markdown(
    doc_id: str,
    pages: Annotated[list[int] | None, Field(description="1-based page numbers. Omit for the whole document")] = None,
    max_chars: Annotated[int, Field(ge=500, le=200_000)] = 20_000,
    offset: Annotated[int, Field(ge=0, description="Character offset, for reading long documents in parts")] = 0,
) -> dict:
    """Return the document (or selected pages) as Markdown, in reading order, in parts of max_chars."""
    record = _load(doc_id)
    text = page_markdown(record, pages) if pages else record["markdown"]
    part = text[offset : offset + max_chars]
    end = offset + len(part)
    return {
        "total_chars": len(text),
        "next_offset": end if end < len(text) else None,
        "markdown": part,
    }


@mcp.tool()
def route_query(
    query: Annotated[str, Field(description="Plain-English document request, e.g. 'list every formula on pages 3 to 5'")],
    doc_id: Annotated[str | None, Field(description="Parsed document id, if already known")] = None,
) -> dict:
    """Route a plain-English request to an oxr tool call, locally.

    Uses the on-device Needle model when installed (pip install 'oxr-mcp[needle]'),
    otherwise a deterministic rule router. Returns the chosen tool and arguments
    without executing them; call that tool next. Returns routed=false for
    off-topic requests instead of guessing.
    """
    call = _router.route(query, doc_id=doc_id)
    if call is None:
        return {"routed": False, "tool": None, "arguments": {}}
    return {"routed": True, "tool": call.name, "arguments": call.arguments,
            "confidence": call.confidence, "source": call.source}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
