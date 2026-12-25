"""Accuracy and latency benchmark for poneglyph tool routing.

Run it from the repo root, e.g.:

    python benchmarks/benchmark.py --router rules
    python benchmarks/benchmark.py --router needle --output benchmarks/results-needle.md
    python benchmarks/benchmark.py --router hybrid --output benchmarks/results-hybrid.md

--router needle is raw Needle with no rule fallback for the tool choice
(argument normalisation still applies); it fails loudly if cactus-needle is
not installed instead of silently measuring the rules.
"""

from __future__ import annotations

import json
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from poneglyph.router import make_router


def load_cases(path: str | Path) -> list[dict[str, Any]]:
    cases = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            cases.append(json.loads(line))
    return cases


def _args_match(expected: dict[str, Any], actual: dict[str, Any]) -> bool:
    """Every expected argument must be present and equal; extras are allowed."""
    return all(actual.get(k) == v for k, v in expected.items())


def run_benchmark(cases: list[dict[str, Any]], router_kind: str = "hybrid", repeats: int = 1) -> dict[str, Any]:
    router = make_router(router_kind)
    # Warm up: first Needle call downloads/loads the engine and weights.
    # That load time is real, but it is not steady-state routing latency.
    warm_start = time.perf_counter()
    try:
        router.route("List cached documents")
    except Exception:
        pass
    warmup_ms = (time.perf_counter() - warm_start) * 1000
    rows: list[dict[str, Any]] = []
    latencies: list[float] = []
    per_tool: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "tool_correct": 0, "args_correct": 0})

    for case in cases:
        best = None
        for _ in range(max(1, repeats)):
            start = time.perf_counter()
            call = router.route(case["query"], doc_id=case.get("doc_id"))
            elapsed = (time.perf_counter() - start) * 1000
            latencies.append(elapsed)
            best = call
        expected_tool = case.get("tool")  # None means: should refuse / no call
        actual_tool = best.name if best else None
        tool_correct = actual_tool == expected_tool
        args_correct = tool_correct and (
            expected_tool is None or _args_match(case.get("arguments", {}), best.arguments if best else {})
        )
        bucket = per_tool[expected_tool or "<refuse>"]
        bucket["total"] += 1
        bucket["tool_correct"] += int(tool_correct)
        bucket["args_correct"] += int(args_correct)
        rows.append({
            "query": case["query"],
            "expected_tool": expected_tool,
            "actual_tool": actual_tool,
            "expected_arguments": case.get("arguments", {}),
            "actual_arguments": best.arguments if best else {},
            "tool_correct": tool_correct,
            "args_correct": args_correct,
            "source": best.source if best else None,
            "confidence": best.confidence if best else None,
        })

    total = len(cases) or 1
    sorted_lat = sorted(latencies) or [0.0]

    def pct(p: float) -> float:
        idx = min(len(sorted_lat) - 1, max(0, int(round(p / 100 * len(sorted_lat))) - 1))
        return sorted_lat[idx]

    return {
        "router": router_kind,
        "warmup_ms": warmup_ms,
        "cases": len(cases),
        "repeats": repeats,
        "tool_accuracy": sum(r["tool_correct"] for r in rows) / total,
        "argument_accuracy": sum(r["args_correct"] for r in rows) / total,
        "latency_ms": {
            "mean": statistics.fmean(sorted_lat),
            "p50": pct(50),
            "p95": pct(95),
            "max": sorted_lat[-1],
        },
        "per_tool": dict(per_tool),
        "failures": [r for r in rows if not r["args_correct"]],
        "rows": rows,
    }


def format_markdown(report: dict[str, Any]) -> str:
    lat = report["latency_ms"]
    lines = [
        f"# Routing benchmark: {report['router']}",
        "",
        f"- Cases: {report['cases']} (repeats: {report['repeats']}, warm-up/load {report.get('warmup_ms', 0):.0f} ms excluded)",
        f"- Tool accuracy: {report['tool_accuracy']:.1%}",
        f"- Argument accuracy: {report['argument_accuracy']:.1%}",
        f"- Latency ms: mean {lat['mean']:.2f}, p50 {lat['p50']:.2f}, p95 {lat['p95']:.2f}, max {lat['max']:.2f}",
        "",
        "| Expected tool | Cases | Tool correct | Args correct |",
        "|---|---:|---:|---:|",
    ]
    for tool, stats in sorted(report["per_tool"].items()):
        lines.append(f"| {tool} | {stats['total']} | {stats['tool_correct']} | {stats['args_correct']} |")
    if report["failures"]:
        lines += ["", "## Failures", ""]
        for row in report["failures"]:
            lines.append(
                f"- {row['query']!r}: expected {row['expected_tool']} {row['expected_arguments']}, "
                f"got {row['actual_tool']} {row['actual_arguments']}"
            )
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Benchmark poneglyph tool routing accuracy and latency.")
    parser.add_argument("--router", choices=["rules", "needle", "hybrid"], default="rules")
    parser.add_argument("--cases", default=str(Path(__file__).with_name("benchmark_cases.jsonl")),
                        help="Labelled cases JSONL (default: benchmark_cases.jsonl beside this file)")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--output", help="Also write the markdown report to this path")
    parser.add_argument("--json-output", help="Also write the full JSON report to this path")
    args = parser.parse_args(argv)

    try:
        report = run_benchmark(load_cases(args.cases), router_kind=args.router, repeats=args.repeats)
    except RuntimeError as error:
        print(str(error))
        return 1
    markdown = format_markdown(report)
    print(markdown, end="")
    if args.output:
        Path(args.output).write_text(markdown, encoding="utf-8")
    if args.json_output:
        Path(args.json_output).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
