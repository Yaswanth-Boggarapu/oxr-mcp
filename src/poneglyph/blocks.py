"""Querying parsed OXR output: filter blocks, summarise a document, read tables."""

from collections import Counter
from html.parser import HTMLParser

# OXR's JSON "type" values, keyed by the lowercase names an agent is likely to use.
# Single source of truth for block-type names, singular and plural. The CLI
# router imports this instead of keeping its own copy.
TYPE_ALIASES = {
    "text": "Text",
    "text block": "Text",
    "text blocks": "Text",
    "paragraph": "Text",
    "paragraphs": "Text",
    "title": "Title",
    "titles": "Title",
    "heading": "Title",
    "headings": "Title",
    "outline": "Title",
    "caption": "Caption",
    "captions": "Caption",
    "footnote": "Footnote",
    "footnotes": "Footnote",
    "formula": "Formula",
    "formulas": "Formula",
    "formulae": "Formula",
    "equation": "Formula",
    "equations": "Formula",
    "math": "Formula",
    "table": "Table",
    "tables": "Table",
    "picture": "Picture",
    "pictures": "Picture",
    "figure": "Picture",
    "figures": "Picture",
    "image": "Picture",
    "images": "Picture",
    "stamp": "Stamp",
    "stamps": "Stamp",
    "code": "Code Block",
    "code block": "Code Block",
    "code blocks": "Code Block",
    "chemical structure": "Chemical Structure",
    "chemical structures": "Chemical Structure",
    "chemical equation": "Chemical Equation",
    "chemical equations": "Chemical Equation",
    "page-header": "Page-header",
    "header": "Page-header",
    "headers": "Page-header",
    "page-footer": "Page-footer",
    "footer": "Page-footer",
    "footers": "Page-footer",
}
BLOCK_TYPES = sorted(set(TYPE_ALIASES.values()))


def resolve_types(names: list[str] | None) -> set[str] | None:
    if not names:
        return None
    resolved = set()
    for name in names:
        key = name.strip().lower().replace("_", " ")
        if key not in TYPE_ALIASES:
            raise ValueError(f"Unknown block type {name!r}. Use one of: {', '.join(BLOCK_TYPES)}")
        resolved.add(TYPE_ALIASES[key])
    return resolved


def _relative_bbox(bbox, size) -> list[float] | None:
    w, h = size.get("w"), size.get("h")
    if not w or not h or len(bbox) != 4:
        return None
    x1, y1, x2, y2 = bbox
    return [round(x1 / w, 4), round(y1 / h, 4), round(x2 / w, 4), round(y2 / h, 4)]


def iter_blocks(record: dict, types=None, pages=None, query: str | None = None):
    """Yield blocks in reading order. pages are 1-based, as a person counts them."""
    wanted_types = resolve_types(types)
    wanted_pages = set(pages) if pages else None
    needle = query.lower() if query else None

    for page in record["pages"]:
        page_no = page["page_num"] + 1
        if wanted_pages and page_no not in wanted_pages:
            continue
        size = page.get("page_size", {})
        for block in sorted(page["blocks"], key=lambda b: b["idx"]):
            if wanted_types and block["type"] not in wanted_types:
                continue
            content = block.get("content") or ""
            if needle and needle not in content.lower():
                continue
            yield {
                "page": page_no,
                "order": block["idx"],
                "type": block["type"],
                "content": content,
                "bbox": block["bbox"],
                "bbox_relative": _relative_bbox(block["bbox"], size),
            }


def summarize(record: dict) -> dict:
    blocks = list(iter_blocks(record))
    counts = Counter(b["type"] for b in blocks)
    outline = [
        {"page": b["page"], "title": b["content"].strip()[:120]}
        for b in blocks
        if b["type"] == "Title" and b["content"].strip()
    ]
    return {
        "doc_id": record["doc_id"],
        "file_name": record["file_name"],
        "pages": len(record["pages"]),
        "block_counts": dict(sorted(counts.items())),
        "outline": outline[:50],
        "parsed_at": record["parsed_at"],
        "processing_time_ms": record["metadata"].get("processing_time_ms"),
        "parsed_by": (record.get("backend") or {}).get("label"),
        "data_notice": (record.get("backend") or {}).get("data_notice"),
    }


def page_markdown(record: dict, pages: list[int]) -> str:
    """Markdown for selected pages, rebuilt from blocks in reading order."""
    parts = []
    for page_no in sorted(set(pages)):
        chunks = []
        for block in iter_blocks(record, pages=[page_no]):
            text = block["content"].strip()
            if not text:
                continue
            kind = block["type"]
            if kind == "Title":
                text = text if text.startswith("#") else f"## {text}"
            elif kind in {"Formula", "Chemical Equation"} and not text.startswith("$"):
                text = f"$$\n{text}\n$$"
            elif kind == "Picture" and not text.startswith("!["):
                text = f"![]({text})"
            chunks.append(text)
        parts.append(f"<!-- page {page_no} -->\n\n" + "\n\n".join(chunks))
    return "\n\n".join(parts)


class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows: list[list[tuple[str, int, int]]] = []
        self._cell: list[str] | None = None
        self._span = (1, 1)

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in {"td", "th"}:
            if not self.rows:
                self.rows.append([])
            a = dict(attrs)
            self._span = (_int(a.get("rowspan")), _int(a.get("colspan")))
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self._cell is not None:
            text = " ".join("".join(self._cell).split())
            self.rows[-1].append((text, *self._span))
            self._cell = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _int(value) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return 1


def html_table_to_rows(html: str) -> list[list[str]]:
    """Flatten an HTML table to a grid, copying merged cells into every slot they cover."""
    parser = _TableParser()
    parser.feed(html)
    grid: dict[tuple[int, int], str] = {}
    for r, row in enumerate(parser.rows):
        c = 0
        for text, rowspan, colspan in row:
            while (r, c) in grid:  # skip slots filled by a rowspan from above
                c += 1
            for dr in range(rowspan):
                for dc in range(colspan):
                    grid[(r + dr, c + dc)] = text
            c += colspan
    if not grid:
        return []
    height = max(r for r, _ in grid) + 1
    width = max(c for _, c in grid) + 1
    return [[grid.get((r, c), "") for c in range(width)] for r in range(height)]


def markdown_table_to_rows(text: str) -> list[list[str]]:
    rows = []
    for line in text.strip().splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if all(set(cell) <= set(":- ") for cell in cells):
            continue  # the |---|---| separator
        rows.append(cells)
    return rows


def table_rows(content: str) -> list[list[str]]:
    if "<t" in content.lower():
        return html_table_to_rows(content)
    return markdown_table_to_rows(content)
