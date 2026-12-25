# Privacy Policy

Last updated: 25 December 2026

This policy covers Poneglyph, the open-source MCP server and Claude plugin in this repository ("Poneglyph", "the plugin"). It is written by the developer, Yaswanth Boggarapu, who maintains it. Poneglyph is an independent project and is not an official SoMark product.

## Summary

- Poneglyph runs on your own computer. The developer runs no server, collects no data and has no analytics or telemetry.
- When you ask it to parse a document, the document is uploaded to a parsing service. **By default that is SoMark's free OXR API, which deletes documents within 30 days, except documents SoMark selects to train and improve OXR, which it may keep longer.**
- For confidential or sensitive documents, use your own self-hosted OXR server, or SoMark's paid service with your own API key, instead of the free API.
- Parsed results are stored only on your computer, in a local cache that you can delete at any time.

## Which service receives your documents

You choose this in the plugin's settings:

| Setting | Service | What happens to your documents there |
|-|-|-|
| Default (no SoMark key, default OXR API URL) | SoMark's free OXR API, `free-oxr.somark.ai` | Deleted within 30 days, except documents SoMark selects for training and improving OXR, which may be kept longer. Up to 10 MB and 20 pages per document. |
| A SoMark API key is set | SoMark's paid parsing service, `somark.ai`, under your own SoMark account | Governed by your agreement with SoMark. SoMark states that it never uses customer documents for training. |
| The OXR API URL points to your own server | Your self-hosted OXR server | Nothing leaves your infrastructure. |

The free API's retention and training terms are as SoMark stated them to the developer in December 2026, and SoMark has agreed that they may be published here. SoMark describes the training use in its [OXR FAQ](https://github.com/SoMarkAI/OXR/blob/main/docs/FAQ.md). SoMark controls its own services, and its terms can change; check [somark.ai](https://somark.ai) or contact official@somark.ai for the current terms. The developer cannot see, retrieve or delete anything you send to SoMark.

Every parse result tells Claude which service received the file and what that service does with it, and the parse tool's description tells Claude to warn you before parsing a document that looks confidential.

## What data the plugin handles

| Data | Where it goes | Why |
|-|-|-|
| The file you ask it to parse (PDF or image), and its file name | The parsing service chosen above | To parse the document into text, tables, formulas and figures |
| A web address you give it instead of a file | Poneglyph downloads that address from your computer, then uploads the downloaded file to the parsing service | Same as above |
| Your SoMark API key or OXR API key, if you set one | Sent with each request to the service it belongs to; stored by Claude Code as a sensitive plugin setting | Authentication |
| Parsed results: the document's text, tables, formulas, figure references, page layout and the source path or URL | Your computer only, in the plugin's data folder (`~/.claude/plugins/data/...`) or `~/.cache/poneglyph` when run on its own | So the same file is never uploaded twice and later questions are answered locally |

Poneglyph does not read your conversations with Claude, your memory, other files on your computer, or anything you have not asked it to parse. It sends data nowhere other than the parsing service you chose and, when you give it one, the web address you asked it to download.

## Data retention

- **On your computer:** parsed results stay in the local cache until you delete them. Delete the cache folder to remove them all. Uninstalling the plugin from Claude Code also removes its data folder, unless you choose to keep it.
- **At the parsing service:** see the table above. Retention is set by SoMark for its services, or by you for a self-hosted server.
- **With the developer:** nothing is retained, because nothing is sent to the developer.

## Children

Poneglyph is a developer tool and is not directed at children under 18.

## Changes to this policy

Changes are made in this file and are visible in the repository's history. A material change, such as a new place that data is sent, will be noted in the release notes.

## Contact

Questions or requests about this policy: email poneglyph.dev@gmail.com or open an issue at [github.com/Yaswanth-Boggarapu/oxr-mcp/issues](https://github.com/Yaswanth-Boggarapu/oxr-mcp/issues). Security issues: email poneglyph.dev@gmail.com rather than opening a public issue.
