# Privacy Policy

Last updated: 28 December 2026

This policy covers Poneglyph, the open-source MCP server and Claude plugins in this repository ("Poneglyph"). It is written by the developer, Yaswanth Boggarapu, who maintains it. Poneglyph is an independent project and is not an official SoMark product.

Poneglyph comes in two forms, and they handle data differently:

- **The local plugin** runs on your own computer. The developer receives nothing.
- **The hosted plugin** (the `directory/` folder, listed in Claude's plugin directory) connects Claude to a server the developer runs at `poneglyph-dev.duckdns.org`. That server receives the web addresses you ask it to parse.

## Summary

- Either way, a document you ask Poneglyph to parse is uploaded to a parsing service. **By default that is SoMark's free OXR API, which deletes documents within 30 days, except documents SoMark selects to train and improve OXR, which it may keep longer.**
- For confidential or sensitive documents, use SoMark's paid service with your own API key, or the local plugin with your own self-hosted OXR server, instead of the free API.
- The local plugin stores results only on your computer.
- The hosted server keeps results for 24 hours, then deletes them. It has no analytics or telemetry, and the developer does not look at, share or sell what it processes.

## Which service receives your documents

| Setting | Service | What happens to your documents there |
|-|-|-|
| Default (no SoMark key) | SoMark's free OXR API, `free-oxr.somark.ai` | Deleted within 30 days, except documents SoMark selects for training and improving OXR, which may be kept longer. Up to 10 MB and 20 pages per document. |
| A SoMark API key is set | SoMark's paid parsing service, `somark.ai`, under your own SoMark account | Governed by your agreement with SoMark. SoMark states that it never uses customer documents for training. |
| Local plugin only: the OXR API URL points to your own server | Your self-hosted OXR server | Nothing leaves your infrastructure. |

The free API's retention and training terms are as SoMark stated them to the developer in December 2026, and SoMark has agreed that they may be published here. SoMark makes no commitment about the free API's stability or speed. SoMark describes the training use in its [OXR FAQ](https://github.com/SoMarkAI/OXR/blob/main/docs/FAQ.md). SoMark controls its own services, and its terms can change; check [somark.ai](https://somark.ai) or contact official@somark.ai for the current terms. The developer cannot see, retrieve or delete anything held by SoMark.

Every parse result tells Claude which service received the file and what that service does with it, and Poneglyph's instructions tell Claude to warn you before parsing a document that looks confidential.

## The local plugin

| Data | Where it goes | Why |
|-|-|-|
| The file you ask it to parse (PDF or image), and its file name | The parsing service chosen above | To parse the document into text, tables, formulas and figures |
| A web address you give it instead of a file | Poneglyph downloads that address from your computer, then uploads the file to the parsing service | Same as above |
| Your SoMark API key or OXR API key, if you set one | Sent with each request to the service it belongs to; stored by Claude Code as a sensitive plugin setting | Authentication |
| Parsed results: the document's text, tables, formulas, figure references, page layout and the source path or URL | Your computer only, in the plugin's data folder (`~/.claude/plugins/data/...`) or `~/.cache/poneglyph` when run on its own | So the same file is never uploaded twice and later questions are answered locally |

The local plugin does not read your conversations with Claude, your memory, other files on your computer, or anything you have not asked it to parse. Parsed results stay in the local cache until you delete it. Uninstalling the plugin from Claude Code also removes its data folder, unless you choose to keep it.

## The hosted plugin

The hosted server runs on an Oracle Cloud virtual machine in Frankfurt, Germany, operated by the developer. Oracle provides the machine and its network; it does not process the documents.

| Data | What the server does with it | How long it is kept |
|-|-|-|
| The web address (URL) you ask it to parse | Downloads the file from that address. It refuses addresses on private or internal networks. | Stored with the result, deleted after 24 hours |
| The downloaded file | Sent to the parsing service chosen above, then discarded | Held in memory only while it is being uploaded |
| Parsed results: text, tables, formulas, figure references and page layout | Stored so Claude can query them with `get_blocks`, `get_tables` and `get_markdown` | Deleted after 24 hours |
| Your SoMark API key, if you set one | Claude Code sends it over HTTPS in a request header. The server uses it only to call SoMark's paid API on your behalf. | Held in the server's memory, never written to disk or logs. Forgotten after a day without use, or when the server restarts. |
| Your IP address | Used to count how many documents one address sends per hour | Held in memory for about an hour after your last upload, never written to disk |
| Which session parsed which document | Used so `list_documents` shows you only your own documents | Held in memory while the session is active |

### Your SoMark key

SoMark uses API keys only to authenticate requests; keeping your key safe on the Poneglyph side is the developer's commitment to you:

- The key travels only over HTTPS, from Claude Code to the server and from the server to SoMark.
- The server uses it for nothing except your own requests to SoMark's paid API.
- It is never written to disk, to the cache or to any log, and never appears in error messages.
- It is kept in memory only, and forgotten after a day without use or when the server restarts.

If you think your key was exposed, revoke it in your SoMark account and create a new one.

Results on the server are stored by a hash of the file's contents. Someone else who parses the same public file gets the same cached result, and a result can be read by anyone who has its `doc_id`, which can only be worked out from the file itself. `list_documents` never shows anyone else's documents.

The server writes no access logs of the addresses you parse. Its service log records start-ups and errors, and an error message can include a URL that could not be downloaded. The machine deletes these logs after 7 days.

Don't parse URLs that contain secrets, such as private signed links, through the hosted server unless you're comfortable with the server and SoMark receiving the file.

## Data retention

- **Local plugin:** results stay on your computer until you delete them.
- **Hosted server:** results and URLs are deleted after 24 hours, and service logs after 7 days. Rate-limit counts and API keys are kept in memory only.
- **At the parsing service:** see the table above. Retention is set by SoMark for its services, or by you for a self-hosted server.

## Your choices and requests

To have your results deleted from the hosted server before the 24 hours are up, email the developer with the URL you parsed. The developer will delete the result. Results held by SoMark can only be deleted by SoMark: contact official@somark.ai.

## Children

Poneglyph is a developer tool and is not directed at children under 18.

## Changes to this policy

Changes are made in this file and are visible in the repository's history. A material change, such as a new place that data is sent, will be noted in the release notes.

## Contact

Questions or requests about this policy: email poneglyph.dev@gmail.com or open an issue at [github.com/Yaswanth-Boggarapu/oxr-mcp/issues](https://github.com/Yaswanth-Boggarapu/oxr-mcp/issues). Security issues: email poneglyph.dev@gmail.com rather than opening a public issue.
