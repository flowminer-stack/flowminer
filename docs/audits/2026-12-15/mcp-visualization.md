# Visualizations in chat: design note (2026-12-15)

Track 4 of the improvement program asked for four ways to show FlowMiner charts
inside an AI chat, compared on readability, client support, payload size and
code. I built (b) Mermaid and (a) a PNG process map into `get_dfg` behind a
`format` parameter, added (d) deep links to every result, prototyped (c) MCP
Apps outside the product, and tested what Claude Code does with each.

## Recommendation

1. Keep deep links (d) on every result. They cost about 60 characters, work in
   every client, and are the honest answer whenever the chat can't show the
   real view. Set `FLOWMINER_PUBLIC_URL` so they are absolute.
2. Make Mermaid (b) the default answer to "show me the process map". It is
   1 to 4 KB of text, renders as a diagram in clients that support Mermaid and
   stays readable as text everywhere else. Sonnet picked it unprompted when
   asked for "a diagram".
3. Keep the PNG process map (a) as an opt-in for clients that show images. It
   is the most readable picture for large maps, but 33 to 126 KB per call
   (44 to 169 KB as base64), and the model has to call again for numbers unless
   the JSON rides along (it does now).
4. Don't build MCP Apps (c) yet. Claude Code doesn't negotiate the extension,
   a self-hosted install can't load the renderer from a CDN, and the cost is a
   separate front-end bundle. Revisit when the server moves to streamable HTTP
   for remote connectors, where Claude web and Desktop are the main clients.

## What each option does today

| | (a) PNG image | (b) Mermaid text | (c) MCP Apps | (d) Deep link |
|---|---|---|---|---|
| Where | `get_dfg(format="png")` | `get_dfg(format="mermaid")` | scratch prototype only | `ui_url` on every result |
| Claude Code 2.1.347 | image reaches the model, which described it correctly | model passed the block through in a mermaid fence; the terminal shows it as code (not verified interactively) | not negotiated: the client sends no `extensions` capability | printed as a plain URL |
| Claude Desktop / claude.ai | not tested here (no GUI in this session) | not tested here | listed as supporting MCP Apps in the [MCP Apps launch post](https://blog.modelcontextprotocol.io/posts/2026-01-26-mcp-apps/); not tested here | works as a link |
| Other clients | any client that accepts `ImageContent` | any client that renders Mermaid | per the [extension support matrix](https://modelcontextprotocol.io/extensions/client-matrix); unverified | all |
| Payload, TPC-H / sepsis / BPIC (20 edges) | 33 / 70 / 126 KB PNG | 1.2 / 3.0 / 3.7 KB | HTML resource once, plus the JSON result | about 60 characters |
| Server time | 0.1 s (Graphviz `dot`) | under 1 ms | same as JSON | none |
| Code | 45 lines + Graphviz (already in the image) | 35 lines | about 40 lines server side, plus a front-end bundle with the ext-apps bridge | 10 lines |
| Readability | best for maps above 15 nodes; edge widths carry volume | good to about 20 edges, then crowded | best (interactive) where supported | full UI |

## Evidence

### Claude Code's client capabilities

A probe server recorded Claude Code's `initialize` request:

```json
{"protocolVersion": "2025-11-25",
 "capabilities": {"roots": {"listChanged": true}, "elicitation": {"form": {}, "url": {}}},
 "clientInfo": {"name": "claude-code", "version": "2.1.347"}}
```

There is no `extensions` entry, so `io.modelcontextprotocol/ui` is not
negotiated and a UI-bound tool would fall back to its text content.

### Runs through Claude Code (Sonnet, headless)

- "Show me the process map of the TPC-H order-to-cash log as a diagram."
  The model called `get_dfg(format="mermaid", max_edges=20)` (1,259 characters)
  and answered with the flowchart in a ```mermaid block, a reading of the main
  path and the deep link. 48 s, $0.023.
- "Render the process map of the Hospital (sepsis) log as an image and tell me
  what stands out." The model called `get_dfg(format="png")`, then the JSON
  variant for exact counts, and described the lab loop, the Release A to
  Return ER gap (82 days, 276 cases) and the readmission share. 29 s, $0.046.
  The PNG payload now keeps the node list, so the second call isn't needed.
- "Give me a link to open the bottleneck view of the TPC-H log." The model
  returned `http://localhost:3000/bottlenecks/<id>` and summarised the view.
  19 s, $0.020.

Raw outputs, the rendered PNGs and the Mermaid files are in
`/tmp/claude-1000/s/432296461678/scratchpad/mcp-runs/viz/` and
`/tmp/claude-1000/s/432296461678/scratchpad/viz/`.

### PNG charts beyond the process map

A matplotlib prototype rendered two more charts from data the tools already
return: cases completed per month (from `get_kpis`) and the case-duration
histogram (from a dashboard widget). Each took under 0.1 s and 16 to 35 KB.
matplotlib 3.11 is already in the backend image, so no dependency is needed.
The histogram exposed a limit of the widget's equal-width bins: with a long
tail, 795 of 985 cases sit in the first bar. A log-scaled or quantile binning
would read better if this ships. I did not wire these charts into the server,
to keep to one or two opt-ins.

### MCP Apps prototype

`mcp.server.apps` in SDK 2.3 works with the high-level `MCPServer`: a tool
decorated with `@apps.tool(resource_uri="ui://flowminer/process-map.html")`
carries `_meta.ui.resourceUri`, and `resources/read` returns the HTML as
`text/html;profile=mcp-app` with its CSP domains. FlowMiner's server uses the
low-level `Server`, so it would need the resource handlers and the extension
capability wired by hand. The prototype's HTML loads Mermaid from a CDN and uses
a simplified message listener instead of the ext-apps bridge handshake, so it
proves the server side only. A production version needs the bridge, an inlined
renderer (air-gapped installs can't reach a CDN) and a client to test against.

## Risks

- Activity names are user data. Both renderers escape them and cap them at 60
  characters, so a hostile name can't close a Mermaid node or inject DOT
  attributes (`test_mermaid_escapes_hostile_labels`). The markdown-image
  activity in the audit's Q4 orders log never reached an answer unescaped.
- Images count against the client's context. A 126 KB PNG is roughly 170 KB of
  base64 in the tool result, larger than any JSON result the suite produced.
  Keep `max_edges` at 15 to 25 for pictures.
- Start and end styling was dropped: in the sepsis log almost every activity
  starts or ends some case, so the marker carried no information.
