# Routing benchmark: hybrid

- Cases: 40 (repeats: 1, warm-up/load 5708 ms excluded)
- Tool accuracy: 95.0%
- Argument accuracy: 95.0%
- Latency ms: mean 1347.91, p50 992.41, p95 2621.42, max 8107.52

| Expected tool | Cases | Tool correct | Args correct |
|---|---:|---:|---:|
| <refuse> | 5 | 5 | 5 |
| get_blocks | 19 | 17 | 17 |
| get_markdown | 3 | 3 | 3 |
| get_tables | 5 | 5 | 5 |
| list_documents | 3 | 3 | 3 |
| parse_document | 5 | 5 | 5 |

## Failures

- 'Show me the figures on page 2024': expected get_blocks {'types': ['Picture']}, got get_markdown {}
- 'Tables and formulas on page 2': expected get_blocks {'types': ['Table', 'Formula'], 'pages': [2]}, got get_tables {'pages': [2]}
