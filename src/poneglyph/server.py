"""Poneglyph: an MCP server that parses documents with SoMark OXR and lets an agent read them block by block."""

import dataclasses
import hashlib
import logging
import os
import time
from collections import OrderedDict
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

import httpx2 as httpx
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import hosted
from .backends import SOMARK, SOMARK_API
from .blocks import BLOCK_TYPES, iter_blocks, page_markdown, summarize, table_captions, table_rows
from .client import OXRClient, OXRError, ParseOptions, SlotBusy
from .config import Settings
from .pages import count_pages
from .store import DocumentStore, document_id

SUPPORTED = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
MAX_BYTES = 200 * 1024 * 1024  # hard cap before any service limit

INSTRUCTIONS = f"""\
Parse PDFs and page images with OXR, then read them block by block.
parse_document uploads the file to a parsing service, by default SoMark's free OXR
API, which may keep documents it selects for training. Before parsing anything that
looks confidential, tell the user where it will go and let them decide.
Call parse_document first; it returns a doc_id and an outline. Results are cached,
so parsing the same file again is free. Then use get_blocks to pull only the parts
you need (block types: {", ".join(BLOCK_TYPES)}), get_tables for tables as rows,
and get_markdown for running text. Pages are numbered from 1.
"""

HOSTED_INSTRUCTIONS = f"""\
Parse PDFs and page images with OXR, then read them block by block.
This is the hosted Poneglyph server: parse_document takes only public http(s) URLs,
not files on the user's computer. For local files, the user can install the local
Poneglyph plugin (github.com/Yaswanth-Boggarapu/oxr-mcp). The server fetches the URL
and sends the file to SoMark's free OXR API, or to SoMark's paid API when the user
set their own SoMark key. SoMark's free API may keep documents it selects for
training, and this server keeps results for a limited time before deleting them.
Before parsing anything that looks confidential, tell the user and let them decide.
Call parse_document first; it returns a doc_id and an outline. Then use get_blocks to
pull only the parts you need (block types: {", ".join(BLOCK_TYPES)}), get_tables for
tables as rows, and get_markdown for running text. Pages are numbered from 1.
"""

# stdout carries the MCP protocol; keep per-request HTTP logs off stderr too
logging.getLogger("httpx2").setLevel(logging.WARNING)

settings = Settings.from_env()
store = DocumentStore(settings.cache_dir)
oxr = OXRClient(settings)
hosted_config = hosted.HostedConfig.from_env()
HOSTED = hosted_config.enabled
mcp = MCPServer("poneglyph", instructions=HOSTED_INSTRUCTIONS if HOSTED else INSTRUCTIONS)

# Every query tool only reads the local cache. parse_document is the one tool that
# reaches outside: it sends the file to the OXR API (and downloads it first when
# given a URL), then writes the result to the cache. Run locally, nothing is ever
# deleted; a hosted server deletes results after hosted_config.retention_hours.
READ_CACHE = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


def _load(doc_id: str) -> dict:
    record = store.get(doc_id.strip().lower())
    if record is None:
        raise ToolError(f"No parsed document with id {doc_id!r}. Call parse_document first.")
    return record


async def _read_source(source: str, route: "Route | None" = None) -> tuple[bytes, str]:
    if HOSTED:
        backend = (route.settings if route else settings).backend
        try:
            data, final_url, content_type = await hosted.safe_download(
                source, backend.max_bytes, hosted_config.allow_private_urls
            )
        except hosted.HostedError as error:
            raise ToolError(str(error)) from None
        except httpx.HTTPError as error:
            raise ToolError(f"Could not download {source}: {error}") from None
        name = Path(urlparse(final_url).path).name or "document.pdf"
        if Path(name).suffix.lower() not in SUPPORTED and "pdf" in content_type:
            name += ".pdf"
        if Path(name).suffix.lower() not in SUPPORTED:
            raise ToolError(f"Unsupported file type for {name}. Supported: {', '.join(sorted(SUPPORTED))}")
        return data, name
    if _is_url(source):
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


SWITCH_HINT = (
    "Split the document, set a SoMark API key (up to 200 MB and 300 pages), "
    "or point Poneglyph at your own OXR server."
)


def _check_limits(data: bytes, name: str, backend=None) -> None:
    """Fail fast, with a way forward, instead of letting the service reject the file."""
    backend = backend or settings.backend
    if len(data) > backend.max_bytes:
        raise ToolError(
            f"{name} is {len(data) / 2**20:.1f} MB; {backend.label} accepts at most "
            f"{backend.max_bytes // 2**20} MB per document. "
            + (SWITCH_HINT if backend.kind == "oxr-free" else "Split it before parsing.")
        )
    if backend.max_pages is not None:
        pages = count_pages(data, name)
        if pages is not None and pages > backend.max_pages:
            raise ToolError(
                f"{name} has {pages} pages; {backend.label} accepts at most "
                f"{backend.max_pages} pages per document. "
                + (SWITCH_HINT if backend.kind == "oxr-free" else "Split it before parsing.")
            )


@dataclasses.dataclass(frozen=True)
class Route:
    """Where one call's document goes: the settings and client to use."""

    settings: Settings
    client: OXRClient


LOCAL_ROUTE = Route(settings, oxr)
_key_clients: OrderedDict[str, Route] = OrderedDict()  # per SoMark key, most recently used last
_key_last_used: dict[str, float] = {}
KEY_IDLE_SECONDS = 24 * 3600  # a user's key is forgotten after a day without use
_limits = hosted.RateLimiter()
_sessions = hosted.SessionDocs()
_active = {"parses": 0}
_last_prune = {"at": 0.0}


def _headers(ctx: Context | None):
    try:
        return ctx.headers if ctx else None
    except (AttributeError, ValueError, LookupError):
        return None  # called outside a request, e.g. by the ask CLI


def _route(ctx: Context | None) -> Route:
    """Local mode always uses the configured service. On a hosted server, a user's
    own SoMark key (X-SoMark-Key header) sends their documents to SoMark's paid
    API under their account; without one, the server's default service is used."""
    if not HOSTED:
        return LOCAL_ROUTE
    key = hosted.header(_headers(ctx), "x-somark-key")
    if not key:
        if not hosted_config.allow_free_api:
            raise ToolError(
                "This Poneglyph server needs your own SoMark API key. Get one starting with sk- at "
                "somark.ai and set it as the plugin's SoMark API key, or install the local plugin."
            )
        return LOCAL_ROUTE
    fingerprint = hashlib.sha256(key.encode()).hexdigest()
    route = _key_clients.pop(fingerprint, None)
    if route is None:
        explicit_poll = bool(os.environ.get("OXR_POLL_INTERVAL", "").strip())
        keyed = dataclasses.replace(
            settings,
            backend=SOMARK,
            base_url=(os.environ.get("SOMARK_BASE_URL", "").strip() or SOMARK_API).rstrip("/"),
            api_key=key,
            poll_interval=settings.poll_interval if explicit_poll
            else max(settings.poll_interval, SOMARK.min_poll_interval),
        )
        route = Route(keyed, OXRClient(keyed))
    _key_clients[fingerprint] = route
    _key_last_used[fingerprint] = time.time()
    while len(_key_clients) > 200:
        old, _ = _key_clients.popitem(last=False)
        _key_last_used.pop(old, None)
    return route


def _forget_idle_keys(now: float | None = None) -> None:
    """Drop users' SoMark keys (held only in memory) once unused for a day."""
    now = time.time() if now is None else now
    for fingerprint, used in list(_key_last_used.items()):
        if now - used > KEY_IDLE_SECONDS:
            _key_clients.pop(fingerprint, None)
            _key_last_used.pop(fingerprint, None)


def _session_id(ctx: Context | None) -> str | None:
    return hosted.header(_headers(ctx), "mcp-session-id")


def _limit_key(route: Route, ctx: Context | None) -> tuple[str, bool]:
    """The rate-limit key for this caller, and whether the upload uses the server's
    own shared service (SoMark's free API) rather than the caller's SoMark key."""
    shared = route is LOCAL_ROUTE
    ip = hosted.client_ip(_headers(ctx))
    return f"ip:{ip}:{'shared' if shared else 'key'}", shared


def _before_upload(route: Route, ctx: Context | None) -> None:
    """On a hosted server, refuse an upload that would go over a limit. Only real
    uploads count: cache hits and resumed tasks are free."""
    if not HOSTED:
        return
    key, shared = _limit_key(route, ctx)
    per_hour = hosted_config.uploads_per_hour if shared else hosted_config.key_uploads_per_hour
    wait = _limits.check(key, per_hour, 3600)
    if wait is not None:
        raise ToolError(
            f"This server allows {per_hour} new documents per hour from one address, and that limit "
            f"is used up. Try again in about {max(1, round(wait / 60))} minutes. Documents parsed "
            "before are still available and don't count against it."
        )
    if shared:
        wait = _limits.check("shared:day", hosted_config.free_uploads_per_day, 86400)
        if wait is not None:
            raise ToolError(
                f"This server has sent its daily share of documents to {route.settings.backend.label}. Try again "
                f"in about {max(1, round(wait / 3600))} hours, set your own SoMark API key, or install "
                "the local plugin."
            )


def _count_upload(route: Route, ctx: Context | None) -> None:
    if not HOSTED:
        return
    key, shared = _limit_key(route, ctx)
    _limits.add(key)
    if shared:
        _limits.add("shared:day")


def _maybe_prune() -> None:
    """Every 10 minutes on a hosted server: delete expired results and forget
    client addresses whose hourly window has passed."""
    if HOSTED and time.time() - _last_prune["at"] > 600:
        _last_prune["at"] = time.time()
        hosted.prune(settings.cache_dir, hosted_config.retention_hours)
        _limits.sweep()
        _forget_idle_keys()


def _reply(record: dict, cached: bool, ctx: Context | None) -> dict:
    reply = {**summarize(record), "status": "done", "cached": cached}
    if HOSTED:
        _sessions.add(_session_id(ctx), record["doc_id"])
        reply["server_notice"] = (
            f"The hosted Poneglyph server keeps this result for {hosted_config.retention_hours:g} "
            "hours so you can query it, then deletes it."
        )
    return reply


SOURCE_HELP = (
    "Public http(s) URL of a PDF or page image (this hosted server cannot read local files)"
    if HOSTED else "Local file path or http(s) URL of a PDF or page image"
)


@mcp.tool(
    title="Parse document",
    annotations=ToolAnnotations(
        title="Parse document",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=True,
    ),
)
async def parse_document(
    source: Annotated[str, Field(description=SOURCE_HELP)],
    keep_header_footer: Annotated[bool, Field(description="Keep page headers and footers")] = False,
    table_format: Annotated[Literal["html", "markdown"], Field(description="How OXR writes tables")] = "html",
    refresh: Annotated[bool, Field(description="Parse again even if a cached result exists; for a URL, download it again")] = False,
    ctx: Context | None = None,
) -> dict:
    """Parse a PDF or page image and cache the result. Returns status "done" with a doc_id, page count, block counts by type, an outline of titles, and parsed_by and data_notice saying which service received the file. If the service is still working after about a minute, returns status "pending" instead: call parse_document again with the same source to keep waiting, without uploading again.

    This uploads the file to the parsing service the user configured. By default that is SoMark's free OXR API: up to 10 MB and 20 pages per document, and SoMark deletes documents within 30 days except ones it selects to train OXR, which it may keep longer. Before parsing a document that looks confidential, tell the user and suggest self-hosting OXR or a SoMark API key instead. Already-parsed files, and URLs parsed before, are served from the local cache without downloading or uploading again; pass refresh=true if a URL's content may have changed.
    """
    options = ParseOptions(keep_header_footer=keep_header_footer, table_format=table_format)
    route = _route(ctx)
    backend = route.settings.backend.kind
    is_url = _is_url(source)
    if HOSTED and not is_url:
        raise ToolError(
            "The hosted Poneglyph server can only parse public http(s) URLs, not files on your "
            "computer. Upload the file somewhere public first, or install the local Poneglyph "
            "plugin from github.com/Yaswanth-Boggarapu/oxr-mcp to parse local files."
        )
    _maybe_prune()

    # A URL parsed before is answered without downloading it again, whether its
    # result is cached or its task is still pending. refresh=True re-downloads.
    known = store.url_entry(source, options, backend) if is_url and not refresh else None
    if known:
        doc_id, name = known["doc_id"], known["file_name"]
        record = store.get(doc_id)
        if record is not None:
            return _reply(record, True, ctx)
        if route.settings.mode == "sync" or store.get_pending(doc_id) is None:
            known = None  # nothing to resume: fall through and download

    if HOSTED and _active["parses"] >= hosted_config.max_active_parses:
        raise ToolError("The hosted Poneglyph server is busy with other documents. Try again in a minute or two.")
    _active["parses"] += 1
    try:
        return await _parse(source, options, route, known, refresh, is_url, ctx)
    finally:
        _active["parses"] -= 1


async def _parse(source, options, route: Route, known, refresh, is_url, ctx) -> dict:
    backend = route.settings.backend.kind
    if known:
        # resuming a pending task: the file is already uploaded
        doc_id, name, data = known["doc_id"], known["file_name"], None
    else:
        data, name = await _read_source(source, route)
        doc_id = document_id(data, options, backend)
        if is_url:
            store.remember_url(source, options, backend, doc_id, name)
        if refresh:
            store.drop_pending(doc_id)
        else:
            record = store.get(doc_id)
            if record is not None:
                return _reply(record, True, ctx)

    try:
        if route.settings.mode == "sync":
            _check_limits(data, name, route.settings.backend)
            _before_upload(route, ctx)
            _count_upload(route, ctx)
            parsed = await route.client.parse(data, name, options)
        else:
            parsed = await _submit_or_resume(doc_id, data, name, options, route, ctx)
            if parsed is None:
                return _pending_reply(doc_id, name, route)
    except SlotBusy as error:
        raise ToolError(str(error)) from None  # nothing was uploaded; no pending task to clear
    except OXRError as error:
        store.drop_pending(doc_id)
        raise ToolError(str(error)) from None

    store.drop_pending(doc_id)
    record = store.put(doc_id, source, options, parsed, route.settings.backend)
    return _reply(record, False, ctx)


def _is_url(source: str) -> bool:
    return urlparse(source).scheme in {"http", "https"}


async def _submit_or_resume(doc_id: str, data: bytes | None, name: str, options: ParseOptions,
                            route: Route = LOCAL_ROUTE, ctx: Context | None = None) -> dict | None:
    """Wait up to settings.wait on this file's task, submitting it only if it isn't
    already running. Returns the result, or None while the service is still busy.
    data may be None only when a pending task exists to resume."""
    settings = route.settings
    pending = store.get_pending(doc_id)
    if pending and time.time() - pending["submitted_at"] > settings.timeout:
        store.drop_pending(doc_id)
        raise OXRError(
            f"{settings.backend.label} did not finish {name} within {settings.timeout / 60:.0f} minutes, "
            "so Poneglyph gave up on that task. Try again later, or use a SoMark API key or your own OXR server."
        )
    if pending is None:
        if data is None:
            raise OXRError(f"Lost track of the task for {name}. Call parse_document again with refresh set to true.")
        _check_limits(data, name, settings.backend)
        _before_upload(route, ctx)
        task_id = await route.client.submit(data, name, options, slot_wait=settings.wait)
        _count_upload(route, ctx)
        pending = store.put_pending(doc_id, task_id, settings.backend.kind)
    return await route.client.wait(pending["task_id"], settings.wait)


def _pending_reply(doc_id: str, name: str, route: Route = LOCAL_ROUTE) -> dict:
    settings = route.settings
    pending = store.get_pending(doc_id) or {}
    waited = time.time() - pending.get("submitted_at", time.time())
    return {
        "status": "pending",
        "doc_id": doc_id,
        "file_name": name,
        "parsed_by": settings.backend.label,
        "waiting_seconds": round(waited),
        "message": (
            f"{name} is uploaded and still in {settings.backend.label}'s queue after {waited:.0f}s. "
            "Tell the user it is queued, then call parse_document again with the same source to keep "
            "waiting. It will not be uploaded again."
        ),
    }


@mcp.tool(title="List parsed documents", annotations=READ_CACHE.model_copy(update={"title": "List parsed documents"}))
def list_documents(ctx: Context | None = None) -> dict:
    """List documents already parsed and cached, newest first. On the hosted server,
    only documents parsed in this session are listed."""
    records = store.all()
    if HOSTED:
        mine = set(_sessions.get(_session_id(ctx)))
        records = [r for r in records if r["doc_id"] in mine]
    docs = [
        {
            "doc_id": r["doc_id"],
            "file_name": r["file_name"],
            "pages": len(r["pages"]),
            "parsed_at": r["parsed_at"],
        }
        for r in records
    ]
    return {"count": len(docs), "documents": docs}


@mcp.tool(title="Get blocks", annotations=READ_CACHE.model_copy(update={"title": "Get blocks"}))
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


@mcp.tool(title="Get tables", annotations=READ_CACHE.model_copy(update={"title": "Get tables"}))
def get_tables(
    doc_id: str,
    pages: Annotated[list[int] | None, Field(description="1-based page numbers. Omit for all pages")] = None,
    as_rows: Annotated[bool, Field(description="Also return each table as a list of rows of cell text")] = True,
) -> dict:
    """Return every table with its page, its caption and, optionally, its cells as rows."""
    record = _load(doc_id)
    # Captions are matched over the whole document, so a page filter can't
    # change which caption a table gets.
    captions = table_captions(list(iter_blocks(record)))
    tables = []
    for block in iter_blocks(record, types=["Table"], pages=pages):
        caption = captions.get((block["page"], block["order"]))
        entry = {
            "page": block["page"],
            "order": block["order"],
            "caption": caption["content"] if caption else None,
            "bbox": block["bbox"],
            "content": block["content"],
        }
        if as_rows:
            entry["rows"] = table_rows(block["content"])
        tables.append(entry)
    return {"count": len(tables), "tables": tables}


@mcp.tool(title="Get markdown", annotations=READ_CACHE.model_copy(update={"title": "Get markdown"}))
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


@mcp.custom_route("/health", methods=["GET"])
async def health(request):
    from starlette.responses import JSONResponse

    from . import __version__

    return JSONResponse({"status": "ok", "name": "poneglyph", "version": __version__, "hosted": HOSTED})


def main() -> None:
    mcp.run()


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Run as a hosted server over Streamable HTTP at /mcp. Meant to sit behind a
    reverse proxy (Caddy) that terminates HTTPS and sets X-Forwarded-For."""
    from mcp.server.transport_security import TransportSecuritySettings

    if not HOSTED:
        raise RuntimeError("serve() needs PONEGLYPH_HOSTED=1, set before the server module is imported")
    hosted.prune(settings.cache_dir, hosted_config.retention_hours)
    _last_prune["at"] = time.time()
    mcp.run(
        "streamable-http",
        host=host,
        port=port,
        max_request_body_size=1024 * 1024,  # tool calls are small JSON; files come by URL
        session_idle_timeout=3600,
        max_sessions=1000,
        # DNS rebinding protection guards servers on localhost against web pages; this
        # one is public behind Caddy, which only forwards requests for its own name.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )


if __name__ == "__main__":
    main()
