from oxr_mcp.router import NeedleRouter, RuleRouter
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
    assert report["cases"] == 30
    assert report["tool_accuracy"] >= 0.95
    assert report["argument_accuracy"] >= 0.95
    assert report["latency_ms"]["p95"] < 50
