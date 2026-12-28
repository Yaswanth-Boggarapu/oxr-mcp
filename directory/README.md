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

None. The hosted plugin asks for no keys or passwords and sends no credentials anywhere.

## Where your documents go

1. The Poneglyph server downloads the URL you give it.
2. It sends the file to SoMark's free OXR API for parsing, up to 10 MB and 20 pages per document. SoMark deletes documents within 30 days, except ones it selects to train and improve OXR, which it may keep longer.
3. The server keeps the result for 24 hours so Claude can query it, then deletes it.

Don't parse confidential documents through the free API.

## Limits

SoMark's free API is free and queued, and SoMark doesn't guarantee its stability or speed. It parses one document at a time from the Poneglyph server, so at busy times you may be asked to try again in a minute or two.

To keep the shared free API usable for everyone, the server also limits how many new documents one address can send per hour, and how many it sends per day in total. Documents you already parsed don't count.

## Need more?

The [local Poneglyph plugin](https://github.com/Yaswanth-Boggarapu/oxr-mcp#install-as-a-claude-code-plugin) runs on your own computer and can:

- parse files on your computer, not just URLs;
- use SoMark's paid service with your own SoMark key, for documents up to 200 MB and 300 pages, which SoMark states it never uses for training. Your key goes straight from your computer to SoMark;
- use your own self-hosted OXR server, so documents never leave your infrastructure.

## Support and privacy

- Issues: <https://github.com/Yaswanth-Boggarapu/oxr-mcp/issues>
- Email: poneglyph.dev@gmail.com
- Privacy policy: <https://github.com/Yaswanth-Boggarapu/oxr-mcp/blob/main/PRIVACY.md>

## License

Poneglyph is MIT licensed. OXR is under the [OXR Open Source License](https://github.com/SoMarkAI/OXR/blob/main/LICENSE): Apache 2.0 with additional terms. Personal use and non-commercial research are free. Organizations whose funding or annual revenue, counted together with their affiliates, exceeds USD 2 million need a commercial license from SoMark for any use of OXR. See the [main README](https://github.com/Yaswanth-Boggarapu/oxr-mcp#license).
