# Poneglyph

Read PDFs and scanned pages block by block in Claude. Tables come back as rows, formulas as LaTeX, and figures and text in reading order, each with its page and bounding box.

Poneglyph is an MCP server and Claude plugin. It sends documents to [SoMark OXR](https://github.com/SoMarkAI/OXR), a 1.3B document parsing model (or to SoMark's paid service, or your own OXR server), caches the result, and gives Claude tools to pull out only the parts it needs: "the tables on pages 3 to 5", "every formula", "the paragraphs that mention revenue". It is named after ancient stone tablets of text that only a few can read.

Powered by [SoMark OXR](https://github.com/SoMarkAI/OXR). Poneglyph is an independent project, not an official SoMark product, and is not affiliated with or endorsed by SoMark or Anthropic. SoMark has given permission for Poneglyph to use its free OXR API as the default.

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

The plugin asks for three settings, and the defaults work with no setup. Read [Choosing a parsing service](#choosing-a-parsing-service) before parsing anything confidential.

| Setting | Default | Meaning |
|-|-|-|
| OXR API URL | `https://free-oxr.somark.ai/api/v1` | Where documents are sent when no SoMark key is set. Point it at your own [self-hosted OXR](https://github.com/SoMarkAI/OXR#1-run-locally) to keep documents on your own machines. |
| OXR API key | blank | Only needed if your own OXR server checks keys. |
| SoMark API key | blank | Set an `sk-` key from [somark.ai](https://somark.ai) to use SoMark's paid service instead. |

The plugin runs on your computer, so it works in Claude Code and in Cowork running on your desktop. It does not load in claude.ai chat in a web browser.

## Use the hosted server instead

If you only need to parse documents that are online, you can skip the install and connect to the hosted Poneglyph server. It has the same five tools, but `parse_document` takes only public http(s) URLs: a server can't read files on your computer.

```bash
claude mcp add --transport http poneglyph https://poneglyph-dev.duckdns.org/mcp
```

The [`directory/`](directory/) folder is the same connection packaged as a plugin, which is what Claude's plugin directory lists.

The hosted server takes no API keys or other credentials. It sends documents to SoMark's free OXR API, keeps results for 24 hours, and limits how many new documents one address can send per hour. To use SoMark's paid service with your own key, use the local plugin, so the key goes straight from your computer to SoMark. See [directory/README.md](directory/README.md) and [PRIVACY.md](PRIVACY.md#the-hosted-plugin).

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
| `parse_document` | Parses a local file or URL with OXR. Returns a `doc_id`, page count, block counts by type and an outline of titles. Results are cached by file hash, and URLs are remembered too, so a second call is instant and doesn't download or upload anything. Pass `refresh` to re-download a URL whose content may have changed. | Sends the file to the OXR API and writes the result to the local cache |
| `get_blocks` | Blocks in reading order, filtered by type, page and text. Each block has its page, type, content, pixel bbox and page-relative bbox. Paginated. | Read-only, local cache |
| `get_tables` | Every table with its page, nearest caption, raw HTML or Markdown, and the cells as a grid of rows (merged cells are expanded). | Read-only, local cache |
| `get_markdown` | Markdown for the whole document or selected pages, returned in parts for long documents. | Read-only, local cache |
| `list_documents` | Documents already parsed and cached. | Read-only, local cache |

Every tool declares a title and MCP annotations: the four query tools are marked read-only, and `parse_document` is marked as reaching an external service. None of them deletes anything.

## Choosing a parsing service

All three services speak the same API, so switching is a settings change. Every parse result says which service received the file (`parsed_by`) and what it does with it (`data_notice`).

| | SoMark's free OXR API (default) | SoMark's paid service | Your own OXR server |
|-|-|-|-|
| How to choose it | Default settings | Set a SoMark API key | Set the OXR API URL to your server |
| Per document | Up to 10 MB and 20 pages | Up to 200 MB and 300 pages | Whatever your server allows |
| Your documents | Deleted within 30 days, **except ones SoMark selects to train and improve OXR**, which may be kept longer | SoMark states it never uses customer documents for training | Never leave your infrastructure |
| Cost | Free and queued. SoMark doesn't guarantee its stability or speed, and it parses one document at a time per IP address | 2,000 free pages a month, then paid ([pricing](https://somark.ai)) | Your hardware (a 24 GB NVIDIA GPU) |
| Good for | Trying it out and public documents | Long documents, regular use, and confidential documents you're happy to send to SoMark | Confidential documents that must stay in-house |

Do not send confidential documents to the free API. Poneglyph tells Claude this too: the parse tool's description asks Claude to warn you before uploading a document that looks confidential.

The free-API limits and retention terms, and the paid service's figures, are as SoMark stated them in December 2026. SoMark reports that its paid service is more accurate and faster than OXR ([comparison](https://docs.somark.ai/en/documentation/somark-vs-oxr)).

## What Poneglyph sends, and where

- **The documents you ask it to parse** go to the service chosen above. Files over that service's size or page limit are refused on your computer, before anything is uploaded, with a message explaining your options.
- **A URL you give `parse_document`** is downloaded from your computer, then uploaded to that service like a local file.
- **Parsed results** stay in a local cache on your computer, so a file is never uploaded twice, and a URL parsed before isn't downloaded again unless you ask for a refresh.
- **Nothing else.** There is no telemetry, and the developer runs no server.

Poneglyph sends one document at a time. If the service says it is busy (HTTP 429), Poneglyph waits for the current task and retries, as SoMark asks.

A parse that takes longer than about a minute doesn't block Claude. `parse_document` returns `status: "pending"`, Claude tells you the document is queued, and calling it again with the same file keeps waiting on the same task without uploading it again.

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

When run as a plugin, the three plugin settings above reach the server as `CLAUDE_PLUGIN_OPTION_OXR_BASE_URL`, `CLAUDE_PLUGIN_OPTION_OXR_API_KEY` and `CLAUDE_PLUGIN_OPTION_SOMARK_API_KEY`, which take priority over the variables below, and the cache lives in the plugin's data folder. When run on its own, everything is an environment variable:

| Variable | Default | Meaning |
|-|-|-|
| `OXR_BASE_URL` | `https://free-oxr.somark.ai/api/v1` | OXR API. Use `http://localhost:8000/v1` for a self-hosted OXR. |
| `OXR_API_KEY` | unset | Only needed if your OXR server checks keys; the free API and a default self-hosted OXR need none. |
| `OXR_MODE` | `async` | `async` submits a task and polls it; `sync` waits on one request. |
| `OXR_TIMEOUT` | `600` | Seconds before Poneglyph gives up on a document that is still queued. |
| `OXR_WAIT` | `60` | Seconds one `parse_document` call waits before returning `pending`. |
| `OXR_POLL_INTERVAL` | `2` | Seconds between status checks in async mode. |
| `OXR_CACHE_DIR` | `~/.cache/poneglyph` | Where parsed results are kept. |
| `SOMARK_API_KEY` | unset | An `sk-` key. When set, documents go to SoMark's paid service instead of `OXR_BASE_URL`. |
| `SOMARK_BASE_URL` | `https://somark.ai/api/v1` | SoMark's API. Use `https://somark.cn/api/v1` in mainland China. |

## Example prompts

- "Parse ~/papers/attention.pdf and list every formula on pages 3 to 5."
- "Pull all the tables from this annual report and tell me which year had the highest operating margin."
- "Find the paragraphs that mention 'data retention' and give me their page numbers."
- "Parse ~/Downloads/thesis.pdf and give me its outline, then the methods section as Markdown."

## Tested against the live API

Version 0.3.2, run in Claude Code on 25 December 2026 against SoMark's free OXR API, with two public arXiv papers: [Attention Is All You Need](https://arxiv.org/abs/1706.03762) (15 pages) and [BERT](https://arxiv.org/abs/1810.04805) (16 pages).

| Step | Tool | What it checks | Result | Time | Notes |
|-|-|-|-|-|-|
| 1 | `claude plugin list` | Installed version | Passed | 0.7 s | `poneglyph@poneglyph` 0.3.2, enabled |
| 2 | `parse_document` | Attention paper, parsed in an earlier session | Passed | 5.2 s | `cached: true`, 15 pages; one download to remember the URL, no upload |
| 3 | `parse_document` | Same URL again | Passed | 3.0 s | `cached: true`, same `doc_id`, no download |
| 4 | `get_tables` | Tables with captions | Passed | 6.6 s | 4 tables, on pages 6, 8, 9 and 10 |
| 5 | `parse_document` | BERT, first parse | Passed | 43.1 s | `status: done` on the first call; 16 pages, 8 tables, 4 formulas; 19.0 s of processing at SoMark |
| 6 | `parse_document` | BERT again | Passed | 3.0 s | `cached: true`, same `doc_id`, no download |

Times are measured from Claude Code and include its own overhead between calls. The purely local `get_tables` step took 6.6 seconds, so the roughly 3-second repeat parses are cache hits, not downloads. An earlier run of the same kind also confirmed that a 41-page PDF is refused before upload, with a message explaining the free API's 20-page limit.

## Troubleshooting

- **The plugin's server doesn't start:** check that `uv --version` works in a terminal. Claude Code starts the server with `uv`, so uv must be on your PATH.
- **`parse_document` says "pending":** the document is uploaded and waiting in the service's queue. Ask Claude to check again in a minute; it won't upload the file twice. The free API has one shared queue, so this is common at busy times.
- **"did not finish ... so Poneglyph gave up on that task":** the free API kept it queued for over 10 minutes. Try again later, use a SoMark API key, or raise `OXR_TIMEOUT` when running standalone.
- **"... has 41 pages; SoMark's free OXR API accepts at most 20 pages":** the free API takes up to 10 MB and 20 pages per document. Split the file, set a SoMark API key, or use your own OXR server.
- **"... is busy and kept asking us to wait":** the free API's queue is full. Try again in a few minutes.
- **"... parses one document at a time from this address":** the free API allows one unfinished document per IP address, and an earlier one is still being parsed. Poneglyph waits for it before uploading the next, and gives up with this message if it takes too long. Try again in a minute or two.
- **"SoMark rejected the API key" or "no pages left":** check your key and your plan's usage at somark.ai.
- **"Could not reach ...":** the URL is wrong or the service is down. Check the settings, and try again later if you use the free API.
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

## Run your own hosted server

The [`deploy/`](deploy/) folder sets up a hosted server like the one above on a small Ubuntu 24.04 VM. Oracle Cloud's Always Free AMD Micro VM is enough, because the server only fetches files and forwards them to the parsing service: it never runs the model.

1. Create the VM, open TCP ports 80 and 443 in its network's security list, and point a domain at its public IP. A free [DuckDNS](https://www.duckdns.org) name works.
2. On the VM, run:

   ```bash
   sudo git clone https://github.com/Yaswanth-Boggarapu/oxr-mcp /opt/poneglyph
   sudo bash /opt/poneglyph/deploy/setup.sh your-name.duckdns.org
   ```

   This installs Caddy for HTTPS, opens the VM's own firewall, adds swap on small VMs, installs the pinned dependencies with uv, and runs `poneglyph serve` as a locked-down systemd service.
3. Check `https://your-name.duckdns.org/health`. Update later with `sudo bash /opt/poneglyph/deploy/update.sh`.

Settings are in `/etc/poneglyph/poneglyph.env`: the parsing service, how long results are kept, and hourly and daily limits. A hosted server never accepts users' API keys. Run `poneglyph serve --help` for the server's own options. Hosted mode only accepts public URLs, refuses private and internal addresses, and stops downloads at the parsing service's size limit.

If you run a public server on OXR, OXR's license asks you to show "Powered by SoMark OXR" with a link to the OXR repository, and organisations above its funding or revenue threshold need a commercial license (see [License](#license)). SoMark's free API allows one unfinished document per IP address, so a shared server parses one document at a time; Poneglyph queues the rest. Check with SoMark before sending other people's traffic to its free API.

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

Email poneglyph.dev@gmail.com, or report bugs and ask questions in [GitHub issues](https://github.com/Yaswanth-Boggarapu/oxr-mcp/issues). Please report security issues by email, not in a public issue.

## Privacy Policy

The local plugin collects nothing for its developer: there is no telemetry, and parsed results are kept only in a local cache on your computer until you delete them. The hosted server receives the URLs you ask it to parse and keeps results for 24 hours, then deletes them. Either way, documents are uploaded to a parsing service: by default SoMark's free OXR API, which deletes documents within 30 days except ones SoMark selects to train and improve OXR, which it may keep longer. For confidential documents, use your own OXR server or a SoMark API key. The full policy, covering what is collected, where it goes, third-party sharing, retention and contact, is in [PRIVACY.md](PRIVACY.md).

## License

MIT for this repository's code.

OXR itself is under the [OXR Open Source License](https://github.com/SoMarkAI/OXR/blob/main/LICENSE) (Apache 2.0 with additional terms). Personal use and non-commercial research are free. Organisations whose funding or annual revenue, counted together with their affiliates, exceeds USD 2M need a commercial license from SoMark for any use of OXR, including internal use. If you offer a product or service built on OXR to others without a commercial license, you must show "Powered by SoMark OXR" with a link to the OXR repository. Read the license for the exact terms. SoMark's paid service is covered by your own agreement with SoMark.
