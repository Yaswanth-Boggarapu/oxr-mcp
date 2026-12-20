"""Local natural-language router for the five poneglyph tools.

This backs the ``poneglyph ask`` CLI command, for use without an LLM. It is
deliberately not an MCP tool: an MCP client is already a large model whose
job is choosing tools, so asking a tiny model or a set of regexes to choose
for it would add a round trip and a weaker decision-maker.

Routing defaults to a deterministic rule router: in benchmarks it beat the
optional Needle model on both accuracy and speed, so Needle is opt-in
(``--router hybrid`` or ``--router needle``), never a surprise download or a
slower, less accurate default. Either way routing never depends on a cloud
LLM and never hard-fails because an optional dependency is missing.
"""

from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional

from .blocks import TYPE_ALIASES

TOOL_NAMES = ("parse_document", "list_documents", "get_blocks", "get_tables", "get_markdown")


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    # Confidence of whichever router actually made this choice.
    confidence: Optional[float] = None
    # Needle's own score, kept separate so a rule fallback does not inherit
    # the rejected Needle score as if the rules were that unsure.
    needle_confidence: Optional[float] = None
    source: str = "rules"  # "needle" | "rules" | "needle+rules-fallback"
    reasoning: Optional[str] = None
    latency_ms: Optional[float] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_year(n: int) -> bool:
    # "the figures on page 2024" is a year that wandered in, not a page.
    # Trade-off: a genuine page range in a very long document, such as
    # "tables on pages 1990 to 1995", is dropped too, so the request
    # returns all tables instead of that range. Years in queries are far
    # more common than 1900+ page documents, so the guard stays.
    return 1900 <= n <= 2099


def _pages(text: str) -> list[int]:
    text = text.lower()
    m = re.search(r"pages?\s+(\d+)\s*(?:to|through|-|–)\s*(\d+)", text)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        if _is_year(lo) or _is_year(hi):
            return []
        lo, hi = min(lo, hi), max(lo, hi)  # "pages 5-3" means 3 to 5
        if hi - lo <= 200:
            return list(range(lo, hi + 1))
        return []
    m = re.search(r"pages?\s+([\d,\s]+(?:and\s+\d+)?)", text)
    if m:
        nums = [int(n) for n in re.findall(r"\d+", m.group(1))]
        return [n for n in nums if 1 <= n <= 5000 and not _is_year(n)][:50]
    return []


def _doc_id(text: str) -> Optional[str]:
    m = re.search(r"doc(?:ument)?[_\s-]?id\s*[:=]?\s*([A-Za-z0-9][A-Za-z0-9_-]{2,})", text, re.I)
    if m:
        return m.group(1)
    m = re.search(r"\bdocument\s+([a-f0-9]{8,})\b", text, re.I)
    return m.group(1) if m else None


def _clean_contains(value: str) -> Optional[str]:
    value = value.strip(" .?'\"")
    if len(value) < 2 or value.lower() in TYPE_ALIASES:
        return None
    return value


def _contains(text: str) -> Optional[str]:
    quoted = re.search(r"['\"“]([^'\"”]{2,80})['\"”]", text)
    if quoted and re.search(r"mention|contain|about|search|find|with the (?:word|phrase|text)", text, re.I):
        return _clean_contains(quoted.group(1))
    # An output-format suffix is not part of the search text:
    # "the section about methods as markdown" searches for "methods".
    stop = r"(?:\s+on pages?|\s+in (?:the|this)|\s+as\s+(?:markdown|text)|\?|$)"
    patterns = [
        rf"(?:mention(?:s|ing)?|containing|contains)\s+([A-Za-z0-9][\w -]{{1,60}}?){stop}",
        # "What does this document say about data retention?"
        rf"(?:say|talk|written|write|discuss(?:es)?)\s+about\s+([A-Za-z0-9][\w -]{{1,60}}?){stop}",
        rf"what does (?:the|this) (?:document|report|paper|file) (?:say )?about\s+([A-Za-z0-9][\w -]{{1,60}}?){stop}",
        # "Find text about loss functions", "anything about revenue?"
        rf"(?:text|anything|something|passages?|paragraphs?|sections?|content|material)\s+about\s+([A-Za-z0-9][\w -]{{1,60}}?){stop}",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.I)
        if m:
            value = _clean_contains(m.group(1))
            if value:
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


def _block_types(text: str, contains: Optional[str] = None) -> list[str]:
    low = text.lower()
    if contains:
        # The search text is not a type request: "paragraphs that mention
        # table tennis" wants Text blocks, not tables.
        low = low.replace(contains.lower(), " ", 1)
    hits: list[tuple[int, str]] = []
    for alias, canonical in TYPE_ALIASES.items():
        if alias == "text":
            continue  # bare "text" is usually "full text" (markdown), not a type
        m = re.search(rf"\b{re.escape(alias)}\b", low)
        if m:
            hits.append((m.start(), canonical))
    found: list[str] = []
    for _, canonical in sorted(hits):
        if canonical not in found:
            found.append(canonical)
    if "Table" in found and len(found) > 1 and not re.search(r"\btables\b", low):
        # "formulas near Table 3": a singular, numbered table is a reference
        # to one table, not a request for tables. Plural "tables and
        # formulas" keeps both.
        found.remove("Table")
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

        # Types and search text are checked before the bare word "table":
        # "formulas near Table 3" and "paragraphs mentioning table tennis"
        # are block requests that happen to contain the word table.
        contains = _contains(text)
        types = _block_types(text, contains)
        non_table_types = [t for t in types if t != "Table"]
        if contains or non_table_types:
            return ToolCall("get_blocks", self._block_args(doc, types, pages, contains, low))

        if re.search(r"\btable of contents\b", low):
            return ToolCall("get_blocks", self._block_args(doc, ["Title"], pages, None, low))

        if types == ["Table"] or re.search(r"\btables?\b", low):
            args: dict[str, Any] = {}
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

        if re.search(r"\b(blocks?|sections? mentioning|passages?)\b", low):
            return ToolCall("get_blocks", self._block_args(doc, types, pages, contains, low))

        if source:  # A bare path/URL is almost certainly a parse request.
            return ToolCall("parse_document", {"source": source}, confidence=0.6)
        # "Parse my thesis" lands here: no path or URL, so refuse rather
        # than guess a source.
        return None

    @staticmethod
    def _block_args(doc, types, pages, contains, low) -> dict[str, Any]:
        args: dict[str, Any] = {}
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
        return args


# Raw JSON schemas: accepted by needle.Needle / cactus.Cactus and kept simple
# (single page/type slots) because small tool-call models do better with flat
# arguments. Normalisation below expands them to the real poneglyph arguments.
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
    """Expand flat Needle arguments to real poneglyph arguments.

    Page ranges and multi-type requests are recovered from the query text,
    which is more reliable than asking a tiny model to emit arrays.
    """
    args = dict(arguments or {})
    if name in {"get_blocks", "get_tables", "get_markdown"}:
        page = args.pop("page", None)
        pages = _pages(query) or (
            [int(page)] if isinstance(page, (int, float)) and int(page) >= 1 and not _is_year(int(page)) else []
        )
        if pages:
            args["pages"] = pages
        if args.get("doc_id") and str(args["doc_id"]) not in query:
            args.pop("doc_id")  # hallucinated id, e.g. ':02'
        if doc_id:
            args["doc_id"] = doc_id
        args = {k: v for k, v in args.items() if v not in (None, "", [])}
    if name == "get_blocks":
        block_type = args.pop("block_type", None)
        contains = args.get("contains") or _contains(query)
        types = _block_types(query, contains)
        if not types and isinstance(block_type, str) and block_type.strip():
            types = [TYPE_ALIASES.get(block_type.strip().lower(), block_type.strip())]
        if types:
            args["types"] = types
        if contains:
            args["contains"] = contains
    if name == "parse_document" and not args.get("source"):
        source = _source(query)
        if source:
            args["source"] = source
    return args


def _load_needle_agent() -> Any:
    """Import cactus-needle (import needle) or its successor cactus-compute.

    stateless=True: each query is independent, so there is no conversation
    state to reset between calls (and none for concurrent calls to clobber).
    The first construction downloads the engine and weights; in the CLI that
    happens once at startup of an ``ask`` invocation, not inside an MCP tool
    call with a client timeout.
    """
    os.environ.setdefault("NEEDLE_TELEMETRY", "0")
    os.environ.setdefault("CACTUS_TELEMETRY", "0")
    os.environ.setdefault("DO_NOT_TRACK", "1")
    try:
        import needle  # type: ignore

        try:
            return needle.Needle(tools=NEEDLE_TOOLS, stateless=True)
        except TypeError:
            # Older cactus-needle without the stateless option.
            try:
                return needle.Needle(tools=NEEDLE_TOOLS)
            except Exception:
                return needle.Needle(tools=NEEDLE_TOOLS, generation=2)
        except Exception:
            # Some platforms have no Needle 3 engine wheel yet (observed
            # manylinux2014_x86_64 404 on 2026-12-18); Needle 2 still loads.
            return needle.Needle(tools=NEEDLE_TOOLS, generation=2, stateless=True)
    except ImportError:
        import cactus  # type: ignore

        return cactus.Cactus(tools=NEEDLE_TOOLS)


class NeedleRouter:
    """On-device Needle routing, optionally with rule fallback.

    agent_factory is injectable for tests. With fallback=True (hybrid), any
    import/runtime failure, empty call list, or confidence below threshold
    falls back to RuleRouter. With fallback=False (raw Needle, for the
    benchmark), those cases return None instead, and a missing Needle raises
    so a benchmark run cannot silently measure the rules.
    """

    def __init__(
        self,
        min_confidence: float = 0.35,
        agent_factory: Optional[Callable[[], Any]] = None,
        fallback: bool = True,
    ):
        self.min_confidence = min_confidence
        self.agent_factory = agent_factory or _load_needle_agent
        self.fallback = fallback
        self._agent: Any = None
        self._agent_failed = False
        self._agent_error: Optional[Exception] = None
        # One shared agent: serialise calls so concurrent use cannot
        # interleave state, stateless or not.
        self._lock = threading.Lock()
        self.rules = RuleRouter()

    def _get_agent(self) -> Any:
        if self._agent is None and not self._agent_failed:
            try:
                self._agent = self.agent_factory()
            except Exception as error:  # noqa: BLE001 - reported, not hidden
                self._agent_failed = True
                self._agent_error = error
        return self._agent

    @property
    def needle_available(self) -> bool:
        return self._get_agent() is not None

    def _fallback(
        self, query: str, doc_id: Optional[str], needle_confidence: Optional[float], latency: Optional[float]
    ) -> Optional[ToolCall]:
        if not self.fallback:
            return None
        call = self.rules.route(query, doc_id)
        if call:
            call.source = "needle+rules-fallback"
            # call.confidence stays the rules' own score; Needle's rejected
            # score is reported separately.
            call.needle_confidence = needle_confidence
            if latency is not None:
                call.latency_ms = latency
        return call

    def route(self, query: str, doc_id: Optional[str] = None) -> Optional[ToolCall]:
        with self._lock:
            return self._route(query, doc_id)

    def _route(self, query: str, doc_id: Optional[str]) -> Optional[ToolCall]:
        agent = self._get_agent()
        if agent is None:
            if not self.fallback:
                raise RuntimeError(
                    "cactus-needle is not available, so raw Needle routing cannot run. "
                    "Install it with: pip install 'poneglyph[needle]'"
                ) from self._agent_error
            call = self.rules.route(query, doc_id)
            if call:
                call.source = "rules"
            return call
        start = time.perf_counter()
        try:
            response = agent.complete(query)
        except Exception:
            latency = (time.perf_counter() - start) * 1000
            return self._fallback(query, doc_id, None, latency)
        latency = (time.perf_counter() - start) * 1000
        if isinstance(response, str):
            import json

            try:
                response = json.loads(response)
            except ValueError:
                response = {}
        calls = (response or {}).get("function_calls") or []
        confidence = (response or {}).get("confidence")
        # The confidence gate is a hybrid feature. Raw Needle (fallback=False)
        # returns the model's choice even when it is unsure, so the benchmark
        # measures the model, not the gate.
        if not calls or (self.fallback and confidence is not None and confidence < self.min_confidence):
            return self._fallback(query, doc_id, confidence, latency)
        first = calls[0]
        name = first.get("name")
        if name not in TOOL_NAMES:
            return self._fallback(query, doc_id, confidence, latency)
        return ToolCall(
            name=name,
            arguments=normalize_needle_call(name, first.get("arguments") or {}, query, doc_id),
            confidence=confidence,
            needle_confidence=confidence,
            source="needle",
            reasoning=(response or {}).get("reasoning"),
            latency_ms=latency,
        )


def make_router(kind: str = "rules") -> Any:
    """rules: deterministic only (CLI default: fastest and most accurate in
    benchmarks). needle: raw Needle, no fallback (benchmark).
    hybrid: Needle with confidence gate and rule fallback, opt-in."""
    if kind == "rules":
        return RuleRouter()
    if kind == "needle":
        return NeedleRouter(fallback=False)
    if kind == "hybrid":
        return NeedleRouter(fallback=True)
    raise ValueError(f"Unknown router kind: {kind!r} (use rules, needle or hybrid)")
