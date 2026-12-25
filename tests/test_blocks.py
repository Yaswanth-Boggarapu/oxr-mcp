import pytest

from mock_oxr import MARKDOWN, PAGES
from poneglyph.blocks import (
    html_table_to_rows, iter_blocks, markdown_table_to_rows, page_markdown,
    resolve_types, summarize,
)

RECORD = {
    "doc_id": "abc123abc123", "file_name": "paper.pdf", "parsed_at": "2026-12-10T12:00:00+00:00",
    "metadata": {"processing_time_ms": 1234}, "markdown": MARKDOWN, "pages": PAGES,
}


def test_merged_cells_are_expanded():
    rows = html_table_to_rows(PAGES[0]["blocks"][4]["content"])
    assert rows == [
        ["Model", "Score", "Score"],
        ["Model", "OCR", "Layout"],
        ["OXR", "91.2", "88.4"],
        ["Baseline", "74.0", "69.1"],
    ]


def test_markdown_table_skips_separator():
    assert markdown_table_to_rows("| a | b |\n|---|:-:|\n| 1 | 2 |") == [["a", "b"], ["1", "2"]]


def test_type_aliases_and_unknown_type():
    assert resolve_types(["figure", "Equation", "code_block"]) == {"Picture", "Formula", "Code Block"}
    with pytest.raises(ValueError, match="Unknown block type"):
        resolve_types(["sidebar"])


def test_filters_combine():
    hits = list(iter_blocks(RECORD, types=["text"], pages=[1], query="RETENTION"))
    assert len(hits) == 1
    assert hits[0]["page"] == 1 and hits[0]["bbox_relative"] == [0.1, 0.1143, 0.48, 0.4286]
    assert list(iter_blocks(RECORD, types=["table"], pages=[2])) == []


def test_summary_counts_and_outline():
    s = summarize(RECORD)
    assert s["pages"] == 2
    assert s["block_counts"]["Title"] == 2 and s["block_counts"]["Table"] == 1
    assert [o["page"] for o in s["outline"]] == [1, 2]


def test_page_markdown_wraps_formulas_and_keeps_order():
    md = page_markdown(RECORD, [1])
    assert md.startswith("<!-- page 1 -->")
    assert "$$\nE = mc^2" in md
    assert md.index("Layout-Aware") < md.index("We study") < md.index("Table 1")
