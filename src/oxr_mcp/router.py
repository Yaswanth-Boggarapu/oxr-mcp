"""Local natural-language router for the five oxr-mcp tools.

Needle (cactus-needle) is optional. When it is installed and confident, it
picks the tool and arguments on-device. Otherwise a deterministic rule router
handles the common phrasings, so routing never depends on a cloud LLM and
never hard-fails because an optional dependency is missing.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional

TOOL_NAMES = ("parse_document", "list_documents", "get_blocks", "get_tables", "get_markdown")

BLOCK_TYPE_ALIASES = {
    "table": "Table", "tables": "Table",
    "formula": "Formula", "formulas": "Formula", "formulae": "Formula", "equation": "Formula", "equations": "Formula",
    "title": "Title", "titles": "Title", "heading": "Title", "headings": "Title", "outline": "Title",
    "caption": "Caption", "captions": "Caption",
    "footnote": "Footnote", "footnotes": "Footnote",
    "picture": "Picture", "pictures": "Picture", "image": "Picture", "images": "Picture", "figure": "Picture", "figures": "Picture",
    "code": "Code Block", "code block": "Code Block", "code blocks": "Code Block",
    "chemical structure": "Chemical Structure", "chemical structures": "Chemical Structure",
    "paragraph": "Text", "paragraphs": "Text", "text block": "Text", "text blocks": "Text",
}


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    confidence: Optional[float] = None
    source: str = "rules"  # "needle" | "rules" | "needle+rules-fallback"
    reasoning: Optional[str] = None
    latency_ms: Optional[float] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _pages(text: str) -> list[int]:
    text = text.lower()
    m = re.search(r"pages?\s+(\d+)\s*(?:to|through|-|–)\s*(\d+)", text)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        if lo <= hi and hi - lo <= 200:
            return list(range(lo, hi + 1))
    m = re.search(r"pages?\s+([\d,\s]+(?:and\s+\d+)?)", text)
    if m:
        nums = [int(n) for n in re.findall(r"\d+", m.group(1))]
        # Guard against grabbing a year or a limit that follows the word page loosely.
        return [n for n in nums if 1 <= n <= 5000][:50]
    return []


def _doc_id(text: str) -> Optional[str]:
    m = re.search(r"doc(?:ument)?[_\s-]?id\s*[:=]?\s*([A-Za-z0-9][A-Za-z0-9_-]{2,})", text, re.I)
    if m:
        return m.group(1)
    m = re.search(r"\bdocument\s+([a-f0-9]{8,})\b", text, re.I)
    return m.group(1) if m else None


def _contains(text: str) -> Optional[str]:
    quoted = re.search(r"['\"“]([^'\"”]{2,80})['\"”]", text)
    if quoted and re.search(r"mention|contain|about|search|find|with the (?:word|phrase|text)", text, re.I):
        return quoted.group(1).strip()
    m = re.search(r"(?:mention(?:s|ing)?|containing|contains)\s+([A-Za-z0-9][\w -]{1,60}?)(?:\s+on pages?|\s+in (?:the|this)|\?|$)", text, re.I)
    if m:
        value = m.group(1).strip(" .")
        # Avoid capturing the block type itself, e.g. "mention tables".
        if value.lower() not in BLOCK_TYPE_ALIASES:
            return value
    return None


def _source(text: str) -> Optional[str]:
    m = re.search(r"https?://\S+", text)
    if m:
        return m.group(0).rstrip(").,")
    m = re.search(r"(~?/[\w./ -]+\.(?:pdf|png|jpe?g|webp|bmp|tiff?))", text, re.I)
    if m:
        return m.group(1).strip()
    m = re.search(r"\b([\w-]+\.(?:pdf|png|jpe?g|webp|bmp|tiff?))\b", text, re.I)
    return m.group(1) if m else None


def _block_types(text: str) -> list[str]:
    low = text.lower()
    hits: list[tuple[int, str]] = []
    for alias, canonical in BLOCK_TYPE_ALIASES.items():
        m = re.search(rf"\b{re.escape(alias)}\b", low)
        if m:
            hits.append((m.start(), canonical))
    found: list[str] = []
    for _, canonical in sorted(hits):
        if canonical not in found:
            found.append(canonical)
    return found


class RuleRouter:
    """Deterministic fallback. Returns None for off-topic requests."""

    def route(self, query: str, doc_id: Optional[str] = None) -> Optional[ToolCall]:
        start = time.perf_counter()
        call = self._route(query, doc_id)
        if call is not None:
            call.latency_ms = (time.perf_counter() - start) * 1000
            call.confidence = call.confidence if call.confidence is not None else 0.8
        return call

    def _route(self, query: str, doc_id: Optional[str]) -> Optional[ToolCall]:
        text = query.strip()
        low = text.lower()
        doc = doc_id or _doc_id(text)
        pages = _pages(text)

        if re.search(r"\b(list|show|what).{0,30}\b(documents?|pdfs?|files?)\b.{0,30}\b(cached|parsed|already|have|loaded)\b", low) or \
           re.search(r"\b(cached|parsed) documents?\b", low):
            return ToolCall("list_documents", {})

        source = _source(text)
        if source and re.search(r"\b(parse|open|load|read|ingest|process|upload)\b", low):
            args: dict[str, Any] = {"source": source}
            if re.search(r"\b(re-?parse|refresh|again|force)\b", low):
                args["refresh"] = True
            if re.search(r"keep.{0,20}(header|footer)", low):
                args["keep_header_footer"] = True
            return ToolCall("parse_document", args)

        if re.search(r"\btables?\b", low) and not re.search(r"\btable of contents\b", low):
            args = {}
            if doc:
                args["doc_id"] = doc
            if pages:
                args["pages"] = pages
            return ToolCall("get_tables", args)

        if re.search(r"\b(markdown|full text|whole document|entire document|as text)\b", low):
            args = {}
            if doc:
                args["doc_id"] = doc
            if pages:
                args["pages"] = pages
            return ToolCall("get_markdown", args)

        types = _block_types(text)
        contains = _contains(text)
        if types or contains or re.search(r"\b(blocks?|sections? mentioning|passages?)\b", low):
            args = {}
            if doc:
                args["doc_id"] = doc
            if types:
                args["types"] = types
            if pages:
                args["pages"] = pages
            if contains:
                args["contains"] = contains
            limit = re.search(r"\b(?:first|top|limit(?:ed)? to)\s+(\d{1,3})\b", low)
            if limit:
                args["limit"] = max(1, min(500, int(limit.group(1))))
            return ToolCall("get_blocks", args)

        if source:  # A bare path/URL is almost certainly a parse request.
            return ToolCall("parse_document", {"source": source}, confidence=0.6)
        return None


# Raw JSON schemas: accepted by needle.Needle / cactus.Cactus and kept simple
# (single page/type slots) because small tool-call models do better with flat
# arguments. Normalisation below expands them to the real oxr-mcp arguments.
NEEDLE_TOOLS: list[dict[str, Any]] = [
    {"name": "parse_document", "description": "Parse a PDF or page image file path or URL into structured blocks. Use when the user gives a file or link to open, load or parse.",
     "parameters": {"type": "object", "properties": {
         "source": {"type": "string", "description": "Local file path or http(s) URL"},
         "refresh": {"type": "boolean", "description": "Parse again even if cached"}},
         "required": ["source"]}},
    {"name": "list_documents", "description": "List documents already parsed and cached.",
     "parameters": {"type": "object", "properties": {}, "required": []}},
    {"name": "get_blocks", "description": "Get specific document blocks by type: formulas, equations, headings, titles, captions, footnotes, figures, pictures, code blocks, paragraphs mentioning text. Not for tables, use get_tables. Not for markdown, use get_markdown.",
     "parameters": {"type": "object", "properties": {
         "doc_id": {"type": "string", "description": "Parsed document id, omit if unknown"},
         "block_type": {"type": "string", "description": "One block type such as Formula or Title"},
         "page": {"type": "integer", "description": "Single 1-based page number"},
         "contains": {"type": "string", "description": "Text the blocks must mention"}},
         "required": []}},
    {"name": "get_tables", "description": "Get tables only: every table in the document, optionally on one page, with captions and rows. Only when the user asks for tables.",
     "parameters": {"type": "object", "properties": {
         "doc_id": {"type": "string", "description": "Parsed document id, omit if unknown"},
         "page": {"type": "integer", "description": "Single 1-based page number"}},
         "required": []}},
    {"name": "get_markdown", "description": "Get the document or selected pages as markdown running text. Only when the user asks for markdown or full text.",
     "parameters": {"type": "object", "properties": {
         "doc_id": {"type": "string", "description": "Parsed document id, omit if unknown"},
         "page": {"type": "integer", "description": "Single 1-based page number"}},
         "required": []}},
]


def normalize_needle_call(name: str, arguments: dict[str, Any], query: str, doc_id: Optional[str]) -> dict[str, Any]:
    """Expand flat Needle arguments to real oxr-mcp arguments.

    Page ranges and multi-type requests are recovered from the query text,
    which is more reliable than asking a tiny model to emit arrays.
    """
    args = dict(arguments or {})
    if name in {"get_blocks", "get_tables", "get_markdown"}:
        page = args.pop("page", None)
        pages = _pages(query) or ([int(page)] if isinstance(page, (int, float)) and int(page) >= 1 else [])
        if pages:
            args["pages"] = pages
        if args.get("doc_id") and str(args["doc_id"]) not in query:
            args.pop("doc_id")  # hallucinated id, e.g. ':02'
        if doc_id:
            args["doc_id"] = doc_id
        args = {k: v for k, v in args.items() if v not in (None, "", [])}
    if name == "get_blocks":
        block_type = args.pop("block_type", None)
        types = _block_types(query)
        if not types and isinstance(block_type, str) and block_type.strip():
            types = [BLOCK_TYPE_ALIASES.get(block_type.strip().lower(), block_type.strip())]
        if types:
            args["types"] = types
        if not args.get("contains"):
            contains = _contains(query)
            if contains:
                args["contains"] = contains
    if name == "parse_document" and not args.get("source"):
        source = _source(query)
        if source:
            args["source"] = source
    return args


def _load_needle_agent() -> Any:
    """Import cactus-needle (import needle) or its successor cactus-compute."""
    os.environ.setdefault("NEEDLE_TELEMETRY", "0")
    os.environ.setdefault("CACTUS_TELEMETRY", "0")
    os.environ.setdefault("DO_NOT_TRACK", "1")
    try:
        import needle  # type: ignore

        try:
            return needle.Needle(tools=NEEDLE_TOOLS)
        except Exception:
            # Some platforms have no Needle 3 engine wheel yet (observed
            # manylinux2014_x86_64 404 on 2026-12-18); Needle 2 still loads.
            return needle.Needle(tools=NEEDLE_TOOLS, generation=2)
    except ImportError:
        import cactus  # type: ignore

        return cactus.Cactus(tools=NEEDLE_TOOLS)


class NeedleRouter:
    """On-device Needle routing with rule fallback.

    agent_factory is injectable for tests. Any import/runtime failure, empty
    call list, or confidence below threshold falls back to RuleRouter.
    """

    def __init__(self, min_confidence: float = 0.35, agent_factory: Optional[Callable[[], Any]] = None):
        self.min_confidence = min_confidence
        self.agent_factory = agent_factory or _load_needle_agent
        self._agent: Any = None
        self._agent_failed = False
        self.rules = RuleRouter()

    def _get_agent(self) -> Any:
        if self._agent is None and not self._agent_failed:
            try:
                self._agent = self.agent_factory()
            except Exception:
                self._agent_failed = True
        return self._agent

    @property
    def needle_available(self) -> bool:
        return self._get_agent() is not None

    def route(self, query: str, doc_id: Optional[str] = None) -> Optional[ToolCall]:
        agent = self._get_agent()
        if agent is None:
            call = self.rules.route(query, doc_id)
            if call:
                call.source = "rules"
            return call
        start = time.perf_counter()
        try:
            if hasattr(agent, "reset"):
                agent.reset()
            response = agent.complete(query)
        except Exception:
            call = self.rules.route(query, doc_id)
            if call:
                call.source = "needle+rules-fallback"
            return call
        latency = (time.perf_counter() - start) * 1000
        if isinstance(response, str):
            import json

            try:
                response = json.loads(response)
            except ValueError:
                response = {}
        calls = (response or {}).get("function_calls") or []
        confidence = (response or {}).get("confidence")
        if not calls or (confidence is not None and confidence < self.min_confidence):
            call = self.rules.route(query, doc_id)
            if call:
                call.source = "needle+rules-fallback"
                call.confidence = confidence
                call.latency_ms = latency
            return call
        first = calls[0]
        name = first.get("name")
        if name not in TOOL_NAMES:
            call = self.rules.route(query, doc_id)
            if call:
                call.source = "needle+rules-fallback"
            return call
        return ToolCall(
            name=name,
            arguments=normalize_needle_call(name, first.get("arguments") or {}, query, doc_id),
            confidence=confidence,
            source="needle",
            reasoning=(response or {}).get("reasoning"),
            latency_ms=latency,
        )


def make_router(kind: str = "hybrid") -> Any:
    if kind == "rules":
        return RuleRouter()
    if kind in {"needle", "hybrid"}:
        return NeedleRouter()
    raise ValueError(f"Unknown router kind: {kind!r} (use rules, needle or hybrid)")
