"""Command line entry point.

``poneglyph`` with no arguments runs the MCP server over stdio, as before.
``poneglyph ask "..."`` routes a plain-English request locally (optional
Needle model, rule fallback) and runs it against the parsed-document cache,
for use without an LLM. Routing lives here, not in an MCP tool, because an
MCP client is already a large model whose job is choosing tools.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any, Optional, Sequence

from .router import ToolCall, make_router

NEEDS_DOC = {"get_blocks", "get_tables", "get_markdown"}


def _resolve_doc_id(call: ToolCall, doc_id: Optional[str]) -> Optional[str]:
    """Fill in doc_id for cache queries: explicit flag, routed argument, or
    the only cached document. Returns an error message, or None on success."""
    if call.name not in NEEDS_DOC:
        return None
    chosen = doc_id or call.arguments.get("doc_id")
    if chosen:
        call.arguments["doc_id"] = chosen
        return None
    from . import server

    docs = server.store.all()
    if len(docs) == 1:
        call.arguments["doc_id"] = docs[0]["doc_id"]
        return None
    if not docs:
        return "No parsed documents in the cache yet. Parse one first, e.g. poneglyph ask \"parse ~/paper.pdf\""
    listing = ", ".join(f"{d['doc_id']} ({d.get('file_name', '?')})" for d in docs)
    return f"Several documents are cached; pass --doc-id. Cached: {listing}"


def _execute(call: ToolCall) -> Any:
    from . import server

    if call.name == "parse_document":
        return asyncio.run(server.parse_document(**call.arguments))
    func = {
        "list_documents": server.list_documents,
        "get_blocks": server.get_blocks,
        "get_tables": server.get_tables,
        "get_markdown": server.get_markdown,
    }[call.name]
    return func(**call.arguments)


def ask(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="poneglyph ask",
        description="Route a plain-English document request locally and run it. "
        "Routing uses deterministic rules by default; --router needle or "
        "--router hybrid uses the optional on-device Needle model instead, "
        "whose first run downloads the engine and weights.",
    )
    parser.add_argument("query", nargs="+", help='e.g. "tables on page 4"')
    parser.add_argument("--doc-id", help="Parsed document id (default: the only cached document)")
    parser.add_argument(
        "--router",
        choices=["rules", "needle", "hybrid"],
        default="rules",
        help="rules: deterministic routing (default, fastest and most accurate "
        "in benchmarks); hybrid: Needle when installed and confident, rules "
        "otherwise; needle: raw Needle, no fallback",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print the routed call without running it")
    args = parser.parse_args(list(argv))

    query = " ".join(args.query)
    try:
        call = make_router(args.router).route(query, doc_id=args.doc_id)
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 1
    if call is None:
        print(
            f"Could not route {query!r} to a document operation. "
            'Try e.g. "tables on page 4", "formulas on pages 3 to 5", or "parse ~/paper.pdf".',
            file=sys.stderr,
        )
        return 2

    error = _resolve_doc_id(call, args.doc_id)
    if error and not args.dry_run:
        print(error, file=sys.stderr)
        return 1

    if args.dry_run:
        print(json.dumps({"routed": True, "tool": call.name, "arguments": call.arguments,
                          "confidence": call.confidence, "needle_confidence": call.needle_confidence,
                          "source": call.source}, indent=2))
        return 0

    try:
        result = _execute(call)
    except Exception as error:  # ToolError and friends: readable, no traceback
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


USAGE = (
    "Usage:\n  poneglyph                  run the MCP server over stdio\n"
    '  poneglyph ask "tables on page 4"   route and run a request locally (poneglyph ask --help)\n'
    "  poneglyph serve [--host H] [--port P]   run the hosted server over HTTP at /mcp"
)


def serve(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="poneglyph serve",
        description="Run Poneglyph as a hosted MCP server over Streamable HTTP at /mcp. "
        "It parses public URLs only and should sit behind an HTTPS reverse proxy.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="port to listen on (default 8000)")
    args = parser.parse_args(list(argv))
    import os

    os.environ["PONEGLYPH_HOSTED"] = "1"  # read when the server module is imported
    from . import server

    server.serve(host=args.host, port=args.port)
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "ask":
        return ask(argv[1:])
    if argv and argv[0] == "serve":
        return serve(argv[1:])
    if argv and argv[0] in {"-h", "--help"}:
        print(USAGE)
        return 0
    if argv:
        # A typo like "poneglyph aks" or an unsupported flag like --version
        # must not silently start the MCP server.
        print(f"Unknown argument: {argv[0]!r}\n{USAGE}", file=sys.stderr)
        return 2
    from .server import main as run_stdio

    run_stdio()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
