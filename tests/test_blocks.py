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


# ---- table captions: layouts seen in the ResNet paper (arXiv 1512.03385)

from poneglyph.blocks import table_captions


def _b(order, kind, content=""):
    return {"order": order, "type": kind, "content": content}


def _captions(blocks):
    return {order: c["content"][:8] for order, c in table_captions(blocks).items()}


def test_figure_caption_is_not_used_for_a_table():
    page = [_b(1, "Picture"), _b(2, "Caption", "Figure 4. Training on ImageNet."),
            _b(3, "Table"), _b(4, "Caption", "Table 2. Top-1 error (%).")]
    assert _captions(page) == {3: "Table 2."}


def test_each_caption_goes_to_one_table():
    page = [_b(1, "Caption", "Table 3. Error rates on ImageNet validation."), _b(2, "Table"),
            _b(3, "Caption", "Table 4. Single-model results."), _b(4, "Table")]
    assert _captions(page) == {2: "Table 3.", 4: "Table 4."}


def test_labelled_caption_typed_as_text_wins_over_a_paragraph_typed_as_caption():
    page = [_b(1, "Caption", "We compare with previous best single-model results on page 7 ..."),
            _b(2, "Table"), _b(3, "Text", "Table 5. Error rates of ensembles.")]
    assert _captions(page) == {2: "Table 5."}


def test_caption_above_wins_a_tie_and_far_captions_are_ignored():
    page = [_b(1, "Caption", "Table 6. Above."), _b(2, "Table"), _b(3, "Caption", "Table 7. Below.")]
    assert _captions(page) == {2: "Table 6."}
    far = [_b(1, "Caption", "Table 8. Far away."), *[_b(i, "Text", "x") for i in range(2, 7)], _b(7, "Table")]
    assert _captions(far) == {}


def test_unlabelled_caption_is_used_when_nothing_names_a_table():
    page = [_b(1, "Table"), _b(2, "Caption", "Accuracy by method.")]
    assert _captions(page) == {1: "Accuracy"}
    assert _captions([_b(1, "Table"), _b(2, "Caption", "Fig. 3: A plot.")]) == {}


def test_roman_and_bold_table_labels():
    page = [_b(1, "Caption", "**TABLE IV:** Results."), _b(2, "Table")]
    assert _captions(page) == {2: "**TABLE "}
