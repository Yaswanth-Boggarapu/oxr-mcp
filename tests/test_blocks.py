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


# ---- table captions: layouts seen in real papers

from poneglyph.blocks import table_captions


def _b(page, order, kind, content=""):
    return {"page": page, "order": order, "type": kind, "content": content}


def _captions(blocks):
    return {key: c["content"].split(".")[0] for key, c in table_captions(blocks).items()}


def test_captions_below_stacked_tables_resnet_page_6():
    # CVPR style: each caption sits below its table, so between two tables.
    page = [_b(6, 0, "Table"), _b(6, 1, "Caption", "Table 3. Error rates (%, 10-crop testing)."),
            _b(6, 2, "Table"), _b(6, 3, "Caption", "Table 4. Error rates (%) of single-model results."),
            _b(6, 4, "Table"), _b(6, 5, "Caption", "Table 5. Error rates (%) of ensembles.")]
    assert _captions(page) == {(6, 0): "Table 3", (6, 2): "Table 4", (6, 4): "Table 5"}


def test_captions_above_tables_ieee_style():
    page = [_b(2, 0, "Caption", "TABLE I: Datasets."), _b(2, 1, "Table"),
            _b(2, 2, "Caption", "TABLE II: Results."), _b(2, 3, "Table")]
    assert _captions(page) == {(2, 1): "TABLE I: Datasets", (2, 3): "TABLE II: Results"}


def test_direction_is_decided_by_the_whole_document():
    # Page 8 alone is ambiguous (one caption between two tables); the other pages
    # show this document puts captions below, so page 8 follows suit.
    doc = [_b(5, 0, "Table"), _b(5, 1, "Caption", "Table 1. Architectures."),
           _b(5, 4, "Table"), _b(5, 5, "Caption", "Table 2. Top-1 error."),
           _b(8, 8, "Table"), _b(8, 9, "Caption", "Table 7. PASCAL VOC."),
           _b(8, 10, "Table"), _b(8, 11, "Caption", "Table 8. COCO.")]
    assert _captions(doc) == {(5, 0): "Table 1", (5, 4): "Table 2", (8, 8): "Table 7", (8, 10): "Table 8"}


def test_body_text_that_mentions_a_table_is_not_a_caption():
    page = [_b(12, 0, "Table"), _b(12, 1, "Caption", "Table 13. Localization error (%)."),
            _b(12, 7, "Text", "Table 13 compares the localization results. Following [41], we..."),
            _b(12, 8, "Table")]
    assert _captions(page) == {(12, 0): "Table 13"}


def test_figure_caption_is_never_used_and_far_captions_are_ignored():
    page = [_b(1, 1, "Picture"), _b(1, 2, "Caption", "Figure 4. Training on ImageNet."), _b(1, 3, "Table")]
    assert _captions(page) == {}
    far = [_b(1, 1, "Caption", "Table 8. Far away."), *[_b(1, i, "Text", "x") for i in range(2, 7)],
           _b(1, 7, "Table")]
    assert _captions(far) == {}


def test_labelled_caption_typed_as_text_beats_a_paragraph_typed_as_caption():
    page = [_b(7, 1, "Caption", "We compare with previous best single-model results ..."),
            _b(7, 2, "Table"), _b(7, 3, "Text", "Table 5. Error rates of ensembles.")]
    assert _captions(page) == {(7, 2): "Table 5"}


def test_unlabelled_caption_used_when_nothing_names_a_table():
    assert _captions([_b(1, 1, "Table"), _b(1, 2, "Caption", "Accuracy by method.")]) == {(1, 1): "Accuracy by method"}
    assert _captions([_b(1, 1, "Table"), _b(1, 2, "Caption", "Fig. 3: A plot.")]) == {}


def test_bold_and_roman_labels():
    assert _captions([_b(1, 1, "Caption", "**TABLE IV:** Results"), _b(1, 2, "Table")]) == {(1, 2): "**TABLE IV:** Results"}
    assert _captions([_b(1, 1, "Caption", "Table 2\nResults by year"), _b(1, 2, "Table")]) == {(1, 2): "Table 2\nResults by year"}
