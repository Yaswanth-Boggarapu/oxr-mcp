# Measured results, 2026-12-18

Machine: Linux x86_64 VM, Python 3.12, cactus-needle 3.2.10.
Cases: 30 labelled queries in `data/benchmark_cases.jsonl`.

## Rule router

- Tool accuracy 100%, argument accuracy 100%
- Latency mean 0.21 ms, p50 0.09 ms, p95 0.28 ms
- Full report: `results-rules.md`

## Needle raw (generation=2)

Needle 3 engine wheel for manylinux2014_x86_64 returned 404 from Hugging Face
for both cactus-needle 3.2.10 (expects engine 3.3.3) and 3.1.4 (expects
3.2.0), so the loader falls back to `generation=2`, which downloads and runs.

Raw Needle 2, no fallback, same 30 cases:

- Tool accuracy 22/30 = 73.3% on first schema wording, 21/30 = 70% after
  clarifying tool descriptions. Weak spot: `get_blocks` requests (formulas,
  headings, footnotes) often routed to `get_tables`.
- Mean latency about 1.1 to 1.5 s per query on this VM. That is far slower
  than the rule router and slower than Needle marketing numbers on Apple
  silicon; treat it as this-machine-only.
- Confidence is useful: almost every wrong call had confidence near 0, while
  correct `list_documents` and refusal calls were above 0.85.

## Hybrid (Needle + confidence gate 0.35 + rule fallback)

- Tool accuracy 100%, argument accuracy 100% on the 30 cases
- Latency dominated by Needle calls, roughly 0.9 s median on this VM;
  see `results-hybrid.md` for the run. Warm-up/load time is now reported
  separately and excluded from steady-state latency.

## Honest interpretation

On templated phrasings the rule router already wins on speed and accuracy.
Needle's value here is paraphrase coverage and the confidence signal, not
raw speed on this VM. Before claiming Needle improves oxr-mcp, add
paraphrased/adversarial cases the rules fail, and re-run on the target
machine (ideally with a working Needle 3 engine). Fine-tuning Needle on
oxr tool calls is the obvious next lever if raw accuracy matters.
