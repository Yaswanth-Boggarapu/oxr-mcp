# Poneglyph

Read PDFs and scanned pages block by block in Claude. Tables come back as rows, formulas as LaTeX, and figures and text in reading order, each with its page and bounding box.

Poneglyph is an MCP server and Claude plugin. It sends documents to [SoMark OXR](https://github.com/SoMarkAI/OXR), a 1.3B document parsing model, caches the result on your computer, and gives Claude tools to pull out only the parts it needs: "the tables on pages 3 to 5", "every formula", "the paragraphs that mention revenue". It is named after ancient stone tablets of text that only a few can read.

Powered by [SoMark OXR](https://github.com/SoMarkAI/OXR). Poneglyph is an independent project and is not affiliated with or endorsed by SoMark or Anthropic.

## Why

Most agents read a PDF by extracting its text, which loses the structure: two-column pages get interleaved, tables become runs of numbers, formulas get flattened, and there is no way to point back to where an answer came from. OXR returns typed blocks (Text, Title, Table, Formula, Picture, Code Block, Caption, Footnote, Chemical Structure and more), each with a bounding box and a reading-order position. Poneglyph turns that into tools Claude can call selectively, so it reads only the parts of a document it needs.

## Install as a Claude plugin

Requires [uv](https://docs.astral.sh/uv/getting-started/installation/). uv installs the right Python and the plugin's pinned dependencies by itself the first time the plugin starts, so the first start takes a little longer.

In Claude Code, run:

```text
/plugin install poneglyph --marketplace Yaswanth-Boggarapu/oxr-mcp
```

On Claude Code versions before 2.1.275, add the marketplace first, then install:

```text
/plugin marketplace add Yaswanth-Boggarapu/oxr-mcp
/plugin install poneglyph@poneglyph
```

The plugin asks for two settings, and the defaults work with no setup:

| Setting | Default | Meaning |
|-|-|-|
| OXR API URL | `https://free-oxr.somark.ai/api/v1` | Where documents are sent for parsing. Point it at your own [self-hosted OXR](https://github.com/SoMarkAI/OXR#1-run-locally) to keep documents on your own machines. |
| OXR API key | `dummy` | Only needed if your OXR server checks keys. |

The plugin runs on your computer, so it works in Claude Code and in Cowork running on your desktop. It does not load in claude.ai chat in a web browser.

## Install as a standalone MCP server

For Claude Desktop or any other MCP client. Requires Python 3.12 or later.

```bash
git clone https://github.com/Yaswanth-Boggarapu/oxr-mcp.git
cd oxr-mcp
pip install -e .
```

Add this to `claude_desktop_config.json` (Settings, Developer, Edit Config) and restart Claude Desktop:

```json
{
  "mcpServers": {
    "poneglyph": {
      "command": "poneglyph"
    }
  }
}
```

If `poneglyph` is not on Claude Desktop's PATH, use the full path that `which poneglyph` prints.

## Tools

| Tool | What it does | Reads or writes |
|-|-|-|
| `parse_document` | Parses a local file or URL with OXR. Returns a `doc_id`, page count, block counts by type and an outline of titles. Results are cached by file hash, so a second call is instant. | Sends the file to the OXR API and writes the result to the local cache |
| `get_blocks` | Blocks in reading order, filtered by type, page and text. Each block has its page, type, content, pixel bbox and page-relative bbox. Paginated. | Read-only, local cache |
| `get_tables` | Every table with its page, nearest caption, raw HTML or Markdown, and the cells as a grid of rows (merged cells are expanded). | Read-only, local cache |
| `get_markdown` | Markdown for the whole document or selected pages, returned in parts for long documents. | Read-only, local cache |
| `list_documents` | Documents already parsed and cached. | Read-only, local cache |

Every tool declares a title and MCP annotations: the four query tools are marked read-only, and `parse_document` is marked as reaching an external service. None of them deletes anything.

## What Poneglyph sends, and where

- **The documents you ask it to parse** go to the OXR API in the plugin's "OXR API URL" setting. By default that is SoMark's free public API, which SoMark operates under its own terms, with no uptime guarantee and a shared queue. Do not send confidential documents to it unless SoMark's terms suit you; self-host OXR instead.
- **A URL you give `parse_document`** is downloaded from your computer, then sent to the OXR API like a local file.
- **Parsed results** stay in a local cache on your computer.
- **Nothing else.** There is no telemetry, and the developer runs no server.

See the [Privacy Policy](#privacy-policy) below for the details.

## How it works

```mermaid
flowchart LR
    A[Claude] -->|parse_document| S[Poneglyph]
    S -->|POST /parse/async, poll /parse/async_check| O[OXR API]
    O -->|blocks + bbox + markdown| S
    S --> C[(Local cache)]
    A -->|get_blocks / get_tables / get_markdown| S
    S -->|reads| C
```

Parsing happens once per file. Every query after that is served from the local cache, so Claude can explore a document freely without new API calls.

## Configuration

When run as a plugin, the two plugin settings above set `OXR_BASE_URL` and `OXR_API_KEY`, and the cache lives in the plugin's data folder. When run on its own, everything is an environment variable:

| Variable | Default | Meaning |
|-|-|-|
| `OXR_BASE_URL` | `https://free-oxr.somark.ai/api/v1` | OXR API. Use `http://localhost:8000/v1` for a self-hosted OXR. |
| `OXR_API_KEY` | `dummy` | The free API and self-hosted OXR accept any value. |
| `OXR_MODE` | `async` | `async` submits a task and polls it; `sync` waits on one request. |
| `OXR_TIMEOUT` | `600` | Seconds to wait for one document. |
| `OXR_POLL_INTERVAL` | `2` | Seconds between status checks in async mode. |
| `OXR_CACHE_DIR` | `~/.cache/poneglyph` | Where parsed results are kept. |

## Example prompts

- "Parse ~/papers/attention.pdf and list every formula on pages 3 to 5."
- "Pull all the tables from this annual report and tell me which year had the highest operating margin."
- "Find the paragraphs that mention 'data retention' and give me their page numbers."
- "Parse ~/Downloads/thesis.pdf and give me its outline, then the methods section as Markdown."

## Troubleshooting

- **The plugin's server doesn't start:** check that `uv --version` works in a terminal. Claude Code starts the server with `uv`, so uv must be on your PATH.
- **The first parse is slow or times out:** the free API has a shared queue. Long documents can take minutes; raise `OXR_TIMEOUT` when running standalone, or self-host OXR.
- **"Could not reach OXR":** the OXR API URL is wrong or the service is down. Check the URL setting, and try again later if you use the free API.
- **"No parsed document with id ...":** call `parse_document` first, or use `list_documents` to see what is cached.
- **Stale or unwanted results:** call `parse_document` with `refresh` set to true, or delete the cache folder.

## Ask from the command line (no LLM)

`poneglyph ask` routes a plain-English request locally and runs it against the
parsed-document cache. This is a CLI command, not an MCP tool: an MCP client
is already a large model whose job is choosing tools, so routing only earns
its keep when there is no LLM in the loop.

```bash
poneglyph ask "parse ~/papers/attention.pdf"
poneglyph ask "tables on page 4"            # uses the only cached document
poneglyph ask --doc-id abc123abc123 "formulas on pages 3 to 5"
poneglyph ask --dry-run "headings that mention revenue"   # print the routed call only
```

Routing is deterministic rules by default: they handle the common phrasings,
refuse off-topic requests instead of guessing, and in the benchmark below
they beat the small model on accuracy and speed, so they are the default
rather than the fallback. `pip install -e '.[needle]'` adds
[cactus-needle](https://github.com/cactus-compute/needle), a tiny on-device
tool-calling model, as an opt-in: `--router hybrid` lets Needle choose when
it is confident and falls back to the rules when it is missing or unsure, and
`--router needle` uses raw Needle with no fallback. Telemetry is disabled.
The first Needle run downloads the engine and weights, so it is slower than
later runs; the default rules router never downloads anything.

The routing benchmark is reproducible from the repo:

```bash
python benchmarks/benchmark.py --router rules
python benchmarks/benchmark.py --router needle --output benchmarks/results-needle.md
python benchmarks/benchmark.py --router hybrid --output benchmarks/results-hybrid.md
```

See `benchmarks/RESULTS.md` for the last measured run and an honest read of
it: on these cases the rules beat the small model, which is exactly why the
rules are the default and Needle is opt-in.

## Development

```bash
pip install -e '.[dev]'
pytest
```

The tests run every tool through a real MCP client against a mock OXR server that returns OXR's actual response format, so they need no GPU or network access. Validate the plugin and marketplace with Claude Code:

```bash
claude plugin validate .
claude plugin validate .claude-plugin/marketplace.json
```

## Support

Report bugs and ask questions in [GitHub issues](https://github.com/Yaswanth-Boggarapu/oxr-mcp/issues).

## Privacy Policy

Poneglyph collects nothing for its developer: there is no telemetry and no developer-run server. Documents you parse are sent to the OXR API you configure (SoMark's free API by default, operated under SoMark's own terms), and parsed results are kept only in a local cache on your computer until you delete them. The full policy, covering what is collected, where it goes, third-party sharing, retention and contact, is in [PRIVACY.md](PRIVACY.md).

## License

MIT for this repository's code. OXR itself is under the [OXR Open Source License](https://github.com/SoMarkAI/OXR/blob/main/LICENSE) (Apache 2.0 with additional terms): if you offer a product or service built on OXR to others, you must show "Powered by SoMark OXR" with a link to the OXR repository, and organisations above USD 2M in funding or annual revenue need a commercial license from SoMark, including for internal use.
