# oxr-mcp

An MCP server that lets AI agents read documents as structured blocks instead of a wall of text.

It sends PDFs and page images to [SoMark OXR](https://github.com/SoMarkAI/OXR), a 1.3B document parsing model, and exposes the result as tools. An agent can ask for "only the tables on pages 3 to 5", "every formula", or "the blocks that mention revenue", and get back typed content in reading order with bounding boxes.

Powered by [SoMark OXR](https://github.com/SoMarkAI/OXR).

## Why

Most agents read a PDF by extracting its text, which loses the structure: two-column pages get interleaved, tables become runs of numbers, formulas get flattened, and there is no way to point back to where an answer came from. OXR returns 13 block types (Text, Title, Table, Formula, Picture, Code Block, Caption, Footnote, Chemical Structure and more), each with a bounding box and a reading-order position. This server turns that into tools an agent can call selectively, so it pulls in only the parts of a document it needs.

## Tools

| Tool | What it does |
|-|-|
| `parse_document` | Parses a local file or URL. Returns a `doc_id`, page count, block counts by type and an outline of titles. Results are cached by file hash, so a second call is instant. |
| `get_blocks` | Blocks in reading order, filtered by type, page and text. Each block has its page, type, content, pixel bbox and page-relative bbox. Paginated. |
| `get_tables` | Every table with its page, nearest caption, raw HTML or Markdown, and the cells as a grid of rows (merged cells are expanded). |
| `get_markdown` | Markdown for the whole document or selected pages, returned in parts for long documents. |
| `list_documents` | Documents already parsed and cached. |
| `route_query` | Maps a plain-English request to an oxr tool call locally (optional Needle model, rule fallback). Returns the call without executing it. |

## How it works

```mermaid
flowchart LR
    A[Agent] -->|parse_document| S[oxr-mcp]
    S -->|POST /parse/async, poll /parse/async_check| O[OXR API]
    O -->|blocks + bbox + markdown| S
    S --> C[(Local cache<br/>~/.cache/oxr-mcp)]
    A -->|get_blocks / get_tables / get_markdown| S
    S -->|reads| C
```

Parsing happens once per file. Every query after that is served from the local cache, so the agent can explore a document freely without new API calls.

## Setup

Requires Python 3.10+.

```bash
git clone https://github.com/Yaswanth-Boggarapu/oxr-mcp.git
cd oxr-mcp
pip install -e .
```

### Claude Desktop

Add this to `claude_desktop_config.json` (Settings, Developer, Edit Config) and restart Claude Desktop:

```json
{
  "mcpServers": {
    "oxr": {
      "command": "oxr-mcp"
    }
  }
}
```

If `oxr-mcp` is not on Claude Desktop's PATH, use the full path to the script, or set `"command"` to your Python executable with `"args": ["-m", "oxr_mcp"]`.

### Claude Code

```bash
claude mcp add oxr -- oxr-mcp
```

## Configuration

All settings are environment variables. The defaults work with no setup.

| Variable | Default | Meaning |
|-|-|-|
| `OXR_BASE_URL` | `https://free-oxr.somark.ai/api/v1` | OXR API. Use `http://localhost:8000/v1` for a self-hosted OXR. |
| `OXR_API_KEY` | `dummy` | The free API and self-hosted OXR accept any value. |
| `OXR_MODE` | `async` | `async` submits a task and polls it; `sync` waits on one request. |
| `OXR_TIMEOUT` | `600` | Seconds to wait for one document. |
| `OXR_POLL_INTERVAL` | `2` | Seconds between status checks in async mode. |
| `OXR_CACHE_DIR` | `~/.cache/oxr-mcp` | Where parsed results are kept. |

The free API is run by SoMark with no uptime guarantee and a shared queue, so it suits demos and personal use. For anything heavier, [self-host OXR](https://github.com/SoMarkAI/OXR#1-run-locally) (needs a 24 GB NVIDIA GPU) and point `OXR_BASE_URL` at it.

## Example prompts

- "Parse ~/papers/attention.pdf and list every formula on pages 3 to 5."
- "Pull all the tables from this annual report and tell me which year had the highest operating margin."
- "Find the paragraphs that mention 'data retention' and give me their page numbers."

## Local routing with Needle (optional)

`pip install -e '.[needle]'` adds [cactus-needle](https://github.com/cactus-compute/needle),
a tiny on-device tool-calling model. `route_query` then routes plain-English
requests locally, with a confidence gate and deterministic rule fallback when
Needle is missing or unsure; telemetry is disabled. Without the extra, the
rule router alone handles routing.

Measured 2026-12-18 on 30 labelled cases (`benchmarks/`): rules 100% tool
accuracy at 0.21 ms mean; raw Needle 2 70-73% at about 1.1-1.5 s per query on
a Linux VM (Needle 3 engine wheel 404ed there); hybrid 100% at roughly 0.9 s
median. Honest read: rules win on templated phrasings, Needle adds paraphrase
coverage and a confidence signal. See `benchmarks/RESULTS.md`.

## Development

```bash
pip install -e '.[dev]'
pytest
```

The tests run every tool through a real MCP client against a mock OXR server that returns OXR's actual response format, so they need no GPU or network access.

## License

MIT for this repository's code. OXR itself is under the [OXR Open Source License](https://github.com/SoMarkAI/OXR/blob/main/LICENSE) (Apache 2.0 with additional terms): if you offer a product or service built on OXR to others, you must show "Powered by SoMark OXR" with a link to the OXR repository, and organisations above USD 2M in funding or annual revenue need a commercial license from SoMark.
