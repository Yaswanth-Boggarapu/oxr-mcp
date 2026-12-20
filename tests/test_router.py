from poneglyph.router import NeedleRouter, RuleRouter
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
from benchmark import load_cases, run_benchmark

CASES = Path(__file__).resolve().parents[1] / "benchmarks" / "benchmark_cases.jsonl"


def test_rule_router_core_routes():
    r = RuleRouter()
    assert r.route("Parse ~/papers/attention.pdf").name == "parse_document"
    assert r.route("List cached documents").name == "list_documents"
    call = r.route("List every formula on pages 3 to 5")
    assert call.name == "get_blocks"
    assert call.arguments["types"] == ["Formula"]
    assert call.arguments["pages"] == [3, 4, 5]
    assert r.route("Tables on page 4").arguments["pages"] == [4]
    assert r.route("Whole document as markdown").name == "get_markdown"
    assert r.route("What is the weather?") is None


def test_rule_router_contains_and_doc_id():
    call = RuleRouter().route("Find paragraphs that mention 'data retention'", doc_id="abc123")
    assert call.arguments["contains"] == "data retention"
    assert call.arguments["doc_id"] == "abc123"


class FakeAgent:
    def __init__(self, response):
        self.response = response
        self.reset_calls = 0

    def reset(self):
        self.reset_calls += 1

    def complete(self, query):
        return self.response


def test_needle_router_uses_confident_call_and_normalizes():
    agent = FakeAgent({
        "function_calls": [{"name": "get_blocks", "arguments": {"block_type": "Formula", "page": 3}}],
        "confidence": 0.94,
        "reasoning": "formulas pages 3 to 5",
    })
    router = NeedleRouter(agent_factory=lambda: agent)
    call = router.route("List every formula on pages 3 to 5", doc_id="doc9")
    assert call.source == "needle"
    assert call.confidence == 0.94
    assert call.arguments == {"doc_id": "doc9", "pages": [3, 4, 5], "types": ["Formula"]}


def test_needle_router_falls_back_on_empty_low_confidence_and_errors():
    empty = NeedleRouter(agent_factory=lambda: FakeAgent({"function_calls": [], "confidence": 0.9}))
    assert empty.route("Show tables on page 2").source == "needle+rules-fallback"

    low = NeedleRouter(agent_factory=lambda: FakeAgent({
        "function_calls": [{"name": "get_markdown", "arguments": {}}], "confidence": 0.1}))
    call = low.route("Show tables on page 2")
    assert call.name == "get_tables" and call.source == "needle+rules-fallback"

    def boom():
        raise ImportError("no needle")

    missing = NeedleRouter(agent_factory=boom)
    call = missing.route("Show tables on page 2")
    assert call.name == "get_tables" and call.source == "rules"
    assert missing.needle_available is False


def test_benchmark_rules_accuracy():
    report = run_benchmark(load_cases(CASES), router_kind="rules")
    assert report["cases"] >= 40
    assert report["tool_accuracy"] >= 0.95
    assert report["argument_accuracy"] >= 0.95
    assert report["latency_ms"]["p95"] < 50


def test_rule_router_review_cases():
    """Cases from PR review: the word "table" must not hijack block requests."""
    r = RuleRouter()
    call = r.route("Find the formulas near Table 3")
    assert call.name == "get_blocks" and call.arguments["types"] == ["Formula"]
    assert "pages" not in call.arguments

    call = r.route("Which paragraphs mention table tennis?")
    assert call.name == "get_blocks"
    assert call.arguments["types"] == ["Text"]
    assert call.arguments["contains"] == "table tennis"

    call = r.route("Show the equations on pages 5-3")
    assert call.arguments["pages"] == [3, 4, 5]

    call = r.route("Show me the figures on page 2024")
    assert call.name == "get_blocks" and call.arguments["types"] == ["Picture"]
    assert "pages" not in call.arguments  # a year is not a page

    call = r.route("What does this document say about data retention?")
    assert call.name == "get_blocks" and call.arguments["contains"] == "data retention"

    assert r.route("Parse my thesis") is None  # no path, refuse to guess

    call = r.route("Tables and formulas on page 2")
    assert call.name == "get_blocks" and call.arguments["types"] == ["Table", "Formula"]


def test_fallback_confidence_is_the_rules_score():
    low = NeedleRouter(agent_factory=lambda: FakeAgent({
        "function_calls": [{"name": "get_markdown", "arguments": {}}], "confidence": 0.1}))
    call = low.route("Show tables on page 2")
    assert call.source == "needle+rules-fallback"
    assert call.confidence == 0.8  # the rules made this choice
    assert call.needle_confidence == 0.1  # Needle's rejected score, kept separate


def test_raw_needle_has_no_fallback():
    import pytest

    low = NeedleRouter(
        agent_factory=lambda: FakeAgent({
            "function_calls": [{"name": "get_markdown", "arguments": {}}], "confidence": 0.1}),
        fallback=False,
    )
    # Raw mode ignores the confidence gate: the model's choice is returned
    # even when unsure, so the benchmark measures the model.
    call = low.route("Show tables on page 2")
    assert call.name == "get_markdown" and call.source == "needle" and call.confidence == 0.1

    empty = NeedleRouter(
        agent_factory=lambda: FakeAgent({"function_calls": [], "confidence": 0.9}),
        fallback=False,
    )
    assert empty.route("Show tables on page 2") is None

    def boom():
        raise ImportError("no needle")

    missing = NeedleRouter(agent_factory=boom, fallback=False)
    with pytest.raises(RuntimeError, match="cactus-needle is not available"):
        missing.route("Show tables on page 2")


def test_cli_ask_dry_run(capsys):
    import json

    from poneglyph.cli import main

    assert main(["ask", "--router", "rules", "--dry-run", "tables on page 4"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["tool"] == "get_tables" and out["arguments"]["pages"] == [4]

    assert main(["ask", "--router", "rules", "what is the weather?"]) == 2


def test_cli_default_router_is_rules(capsys):
    """Re-review: hybrid measured worse than rules, so rules is the default
    even when the needle extra is installed."""
    import json

    from poneglyph.cli import main
    from poneglyph.router import RuleRouter, make_router

    assert isinstance(make_router(), RuleRouter)
    assert main(["ask", "--dry-run", "tables on page 4"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["tool"] == "get_tables" and out["source"] == "rules"


def test_cli_unknown_argument_errors_instead_of_serving(capsys):
    from poneglyph.cli import main

    assert main(["aks", "tables on page 4"]) == 2
    assert "Unknown argument" in capsys.readouterr().err
    assert main(["--version"]) == 2
    assert "Unknown argument" in capsys.readouterr().err
    assert main(["--help"]) == 0


def test_rule_router_text_about():
    r = RuleRouter()
    call = r.route("Find text about loss functions")
    assert call.name == "get_blocks" and call.arguments["contains"] == "loss functions"
    call = r.route("Anything about revenue?")
    assert call.name == "get_blocks" and call.arguments["contains"] == "revenue"
    # The output format is not part of the search text.
    call = r.route("Show the section about methods as markdown")
    assert call.name == "get_blocks" and call.arguments["contains"] == "methods"


def test_cli_ask_executes_against_cache(tmp_path, monkeypatch, capsys):
    import json

    from poneglyph import cli, server
    from poneglyph.store import DocumentStore

    cache = tmp_path / "cache"
    cache.mkdir()
    record = {
        "doc_id": "abc123abc123", "file_name": "paper.pdf", "source": "paper.pdf",
        "options": {}, "parsed_at": "2026-12-18T00:00:00+00:00", "metadata": {},
        "markdown": "# Hi",
        "pages": [{"page_num": 3, "page_size": {"w": 100, "h": 100}, "blocks": [
            {"idx": 0, "type": "Table", "content": "| a | b |\n|---|---|\n| 1 | 2 |",
             "bbox": [0, 0, 10, 10]},
        ]}],
    }
    (cache / "abc123abc123.json").write_text(json.dumps(record))
    monkeypatch.setattr(server, "store", DocumentStore(cache))

    # No --doc-id: the only cached document is used.
    assert cli.main(["ask", "--router", "rules", "tables on page 4"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["count"] == 1 and out["tables"][0]["rows"] == [["a", "b"], ["1", "2"]]
