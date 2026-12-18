# Routing benchmark: needle

- Cases: 40 (repeats: 1, warm-up/load 6229 ms excluded)
- Tool accuracy: 55.0%
- Argument accuracy: 55.0%
- Latency ms: mean 1512.84, p50 1076.05, p95 3391.21, max 10722.36

| Expected tool | Cases | Tool correct | Args correct |
|---|---:|---:|---:|
| <refuse> | 5 | 4 | 4 |
| get_blocks | 19 | 2 | 2 |
| get_markdown | 3 | 3 | 3 |
| get_tables | 5 | 5 | 5 |
| list_documents | 3 | 3 | 3 |
| parse_document | 5 | 5 | 5 |

## Failures

- 'List every formula on pages 3 to 5': expected get_blocks {'types': ['Formula'], 'pages': [3, 4, 5]}, got get_tables {'pages': [3, 4, 5]}
- 'Show the headings in this document': expected get_blocks {'types': ['Title']}, got get_tables {'pages': [1]}
- "Find paragraphs that mention 'data retention'": expected get_blocks {'types': ['Text'], 'contains': 'data retention'}, got None {}
- 'Show me the figures and captions': expected get_blocks {'types': ['Picture', 'Caption']}, got get_tables {'pages': [1]}
- 'Get the footnotes on page 10': expected get_blocks {'types': ['Footnote'], 'pages': [10]}, got get_tables {'pages': [10]}
- 'First 5 code blocks': expected get_blocks {'types': ['Code Block'], 'limit': 5}, got get_tables {'pages': [5]}
- 'Equations on page 1': expected get_blocks {'types': ['Formula'], 'pages': [1]}, got get_markdown {'pages': [1]}
- 'Write a poem about the sea': expected None {}, got parse_document {'source': 'https://www.example.com/pokem_sea.pdf', 'refresh': False}
- 'Titles and headings on pages 1-2': expected get_blocks {'types': ['Title'], 'pages': [1, 2]}, got get_tables {'doc_id': '1-2', 'pages': [1, 2]}
- 'Find the formulas near Table 3': expected get_blocks {'types': ['Formula']}, got get_tables {'pages': [3]}
- 'Which paragraphs mention table tennis?': expected get_blocks {'types': ['Text'], 'contains': 'table tennis'}, got get_tables {'pages': [1]}
- 'Show the equations on pages 5-3': expected get_blocks {'types': ['Formula'], 'pages': [3, 4, 5]}, got get_markdown {'doc_id': '5-3', 'pages': [3, 4, 5]}
- 'Show me the figures on page 2024': expected get_blocks {'types': ['Picture']}, got get_markdown {}
- 'What does this document say about data retention?': expected get_blocks {'contains': 'data retention'}, got get_markdown {}
- 'Any footnotes mentioning Smith?': expected get_blocks {'types': ['Footnote'], 'contains': 'Smith'}, got get_tables {'pages': [1]}
- 'Headings that mention revenue': expected get_blocks {'types': ['Title'], 'contains': 'revenue'}, got get_tables {'pages': [1]}
- 'Tables and formulas on page 2': expected get_blocks {'types': ['Table', 'Formula'], 'pages': [2]}, got get_tables {'pages': [2]}
- 'Show the table of contents': expected get_blocks {'types': ['Title']}, got get_tables {'doc_id': 'contents', 'pages': [1]}
