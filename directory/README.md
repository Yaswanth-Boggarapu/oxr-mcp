# Poneglyph (hosted)

Read PDFs and scanned pages block by block in Claude: tables as rows, formulas as LaTeX, figures and running text in reading order, each with its page and bounding box.

Powered by [SoMark OXR](https://github.com/SoMarkAI/OXR), a 1.3B document parsing model.

This plugin connects Claude to the hosted Poneglyph server at `https://poneglyph-dev.duckdns.org/mcp`. Nothing is installed or run on your computer.

Poneglyph is an independent open-source project. It is not an official SoMark product. SoMark gave permission for it to use their API.

## Install

Install Poneglyph from Claude's plugin directory. To connect to the same server without the plugin, run this in a terminal:

```bash
claude mcp add --transport http poneglyph https://poneglyph-dev.duckdns.org/mcp
```

## What it can read

The hosted server parses **public http(s) URLs** of PDFs and page images (PNG, JPEG, WebP, BMP, TIFF). It cannot read files on your computer. For local files, use the [local Poneglyph plugin](https://github.com/Yaswanth-Boggarapu/oxr-mcp#install-as-a-claude-code-plugin), which runs on your machine.

## Tools

| Tool | What it does |
|---|---|
| `parse_document` | Fetches the URL, parses it, and returns a `doc_id` with the page count, block counts and an outline |
| `list_documents` | Documents you parsed in this session |
| `get_blocks` | Blocks filtered by type, page or text |
| `get_tables` | Tables with their captions, as HTML and as rows of cells |
| `get_markdown` | The document, or chosen pages, as Markdown, in parts |

## Settings

| Setting | Default | What it does |
|---|---|---|
| SoMark API key | blank | Blank: documents go to SoMark's free OXR API, for getting started. A key starting with `sk-` from [somark.ai](https://somark.ai): documents go to SoMark's paid service under your own account, for regular or larger documents |

## Where your documents go

1. The Poneglyph server downloads the URL you give it.
2. It sends the file to SoMark for parsing:
   - **Without a key:** SoMark's free OXR API, up to 10 MB and 20 pages per document. SoMark deletes documents within 30 days, except ones it selects to train and improve OXR, which it may keep longer.
   - **With your SoMark key:** SoMark's paid service, up to 200 MB and 300 pages. SoMark states it never uses customer documents for training.
3. The server keeps the result for 24 hours so Claude can query it, then deletes it.

Don't parse confidential documents through the free API. For those, use your own SoMark key, or run the local plugin against your own OXR server.

## Limits

SoMark's free API is free and queued, and SoMark doesn't guarantee its stability or speed. It parses one document at a time from the Poneglyph server, so at busy times you may be asked to try again in a minute or two. For dependable, faster parsing, set your own SoMark key.

To keep the shared free API usable for everyone, the server also limits how many new documents one address can send per hour, and how many it sends to the free API per day. Documents you already parsed don't count. Your own SoMark key gets a higher hourly limit.

## Your SoMark key

If you set a SoMark key, Claude Code stores it as a sensitive setting and sends it to the Poneglyph server over HTTPS with each request. The server uses it only to sign your requests to SoMark. It never writes the key to disk or to any log, keeps it only in memory, and forgets it after a day without use or when the server restarts. You can revoke the key at any time from your SoMark account.

## Support and privacy

- Issues: <https://github.com/Yaswanth-Boggarapu/oxr-mcp/issues>
- Email: poneglyph.dev@gmail.com
- Privacy policy: <https://github.com/Yaswanth-Boggarapu/oxr-mcp/blob/main/PRIVACY.md>

## License

Poneglyph is MIT licensed. OXR is under the [OXR Open Source License](https://github.com/SoMarkAI/OXR/blob/main/LICENSE): Apache 2.0 with additional terms. Personal use and non-commercial research are free. Organizations whose funding or annual revenue, counted together with their affiliates, exceeds USD 2 million need a commercial license from SoMark for any use of OXR. See the [main README](https://github.com/Yaswanth-Boggarapu/oxr-mcp#license).
