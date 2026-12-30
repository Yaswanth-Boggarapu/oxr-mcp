# Poneglyph

Read PDFs and scanned pages block by block in Claude: tables as rows, formulas as LaTeX, figures and running text in reading order, each with its page and bounding box.

Powered by [SoMark OXR](https://github.com/SoMarkAI/OXR), a 1.3B document parsing model.

Poneglyph is an independent open-source project. It is not an official SoMark product. SoMark gave permission for it to use their API.

## What it can read

Poneglyph parses PDFs and page images (PNG, JPEG, WebP, BMP, TIFF) that are published at a public web address. It cannot read files on your computer.

## Tools

| Tool | What it does |
|---|---|
| `parse_document` | Fetches the document, parses it, and returns a `doc_id` with the page count, block counts and an outline |
| `list_documents` | Documents you parsed in this session |
| `get_blocks` | Blocks filtered by type, page or text |
| `get_tables` | Tables with their captions, as HTML and as rows of cells |
| `get_markdown` | The document, or chosen pages, as Markdown, in parts |

## Where your documents go

1. The Poneglyph server fetches the document.
2. It sends the file to SoMark's free OXR API for parsing, up to 10 MB and 20 pages per document. SoMark deletes documents within 30 days, except ones it selects to train and improve OXR, which it may keep longer.
3. The server keeps the result for 24 hours so Claude can query it, then deletes it.

Don't parse confidential documents with this plugin.

## Limits

SoMark's free API is free and queued, and SoMark doesn't guarantee its stability or speed. It parses one document at a time for the Poneglyph server, so at busy times you may be asked to try again in a minute or two.

The server also limits how many new documents each user can send per hour, and how many it sends per day in total. Documents you already parsed don't count.

## More options

The Poneglyph repository also has a version that runs on your own computer. It can parse local files, use SoMark's paid service for documents up to 200 MB and 300 pages, or use your own OXR server so documents never leave your infrastructure.

## Support and privacy

Questions and problems: poneglyph.dev@gmail.com, or the issue tracker linked from this listing. The privacy policy is linked from this listing too.

## License

Poneglyph is MIT licensed. OXR is under the OXR Open Source License: Apache 2.0 with additional terms. Personal use and non-commercial research are free. Organizations whose funding or annual revenue, counted together with their affiliates, exceeds USD 2 million need a commercial license from SoMark for any use of OXR.
