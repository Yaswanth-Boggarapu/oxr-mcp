# Privacy Policy

Last updated: 20 December 2026

This policy covers Poneglyph, the open-source MCP server and Claude plugin in this repository ("Poneglyph", "the plugin"). It is written by the developer, Yaswanth Boggarapu, who maintains it.

## Summary

- Poneglyph runs on your own computer. The developer runs no server, collects no data and has no analytics or telemetry.
- When you ask it to parse a document, the document is sent to the OXR parsing API you have configured. By default that is SoMark's free public API at `https://free-oxr.somark.ai`, which is operated by SoMark, not by the developer.
- Parsed results are stored only on your computer, in a local cache that you can delete at any time.

## What data the plugin handles

| Data | Where it goes | Why |
|-|-|-|
| The file you ask it to parse (PDF or image), and its file name | The OXR API set in the plugin's "OXR API URL" setting | To parse the document into text, tables, formulas and figures |
| A web address you give it instead of a file | Poneglyph downloads that address from your computer, then sends the downloaded file to the OXR API | Same as above |
| The OXR API key, if you set one | The OXR API, with each parse request | Some self-hosted OXR servers check a key. The free API and a default self-hosted OXR accept any value |
| Parsed results: the document's text, tables, formulas, figure references, page layout and the source path or URL | Your computer only, in the plugin's data folder (`~/.claude/plugins/data/...`) or `~/.cache/poneglyph` when run on its own | So the same file is never sent twice and later questions are answered locally |

Poneglyph does not read your conversations with Claude, your memory, other files on your computer, or anything you have not asked it to parse. It does not send data anywhere other than the OXR API you configured and, when you give it one, the web address you asked it to download.

## Third-party sharing: SoMark

With the default setting, every document you parse is sent to SoMark's free OXR API. SoMark decides how it handles, stores and retains those documents, under SoMark's own terms. The developer does not control SoMark's service, cannot see what you send to it, and cannot delete anything from it.

At the time of writing, the developer has not found a privacy policy published specifically for SoMark's free API. Before parsing anything confidential, check SoMark's current terms at [somark.ai](https://somark.ai) or contact SoMark at official@somark.ai.

To keep documents entirely under your control, [self-host OXR](https://github.com/SoMarkAI/OXR#1-run-locally) and set the plugin's "OXR API URL" to your own server. Poneglyph then sends nothing to any third party except web addresses you explicitly ask it to download.

## Data retention

- **On your computer:** parsed results stay in the local cache until you delete them. Delete the cache folder to remove them all. Uninstalling the plugin from Claude Code also removes its data folder, unless you choose to keep it.
- **At the OXR API:** retention is set by whoever runs that server: SoMark for the default free API, or you for a self-hosted server.
- **With the developer:** nothing is retained, because nothing is sent to the developer.

## Children

Poneglyph is a developer tool and is not directed at children under 18.

## Changes to this policy

Changes are made in this file and are visible in the repository's history. A material change, such as a new place that data is sent, will be noted in the release notes.

## Contact

Questions or requests about this policy: open an issue at [github.com/Yaswanth-Boggarapu/oxr-mcp/issues](https://github.com/Yaswanth-Boggarapu/oxr-mcp/issues).
