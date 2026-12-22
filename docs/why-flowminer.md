# Why FlowMiner

FlowMiner is a process mining product you host yourself. It does process
discovery, conformance checking, simulation, object-centric mining and AI
chat over your own data. It is free, and there is no paid edition.

The other choices each cost you something. Celonis and SAP Signavio go
deep, but they run in the vendor's cloud and sell on multi-year contracts
in six figures. pm4py and ProM are free, but they are a library and a
research workbench, not a product your team logs in to. Apromore had a free
community edition, without conformance checking or simulation, and archived
it in August 2025.

This page says what FlowMiner does today. Where it falls short, it says that
too.

## At a glance

| | **FlowMiner** | Celonis | Apromore CE (archived Aug 2025) | Disco | pm4py |
|---|---|---|---|---|---|
| **License** | MIT, with one part under review ([section 1](#1-one-edition-under-mit)) | Proprietary | Open-core (LGPL core, enterprise features closed) | Proprietary | AGPL-3.0 (copyleft) |
| **Self-host** | Yes, the full stack | Not yet. A self-hosted "Sovereign" option was announced on 2 Dec 2026, with no date | Yes, until it was archived | Desktop only | Yes (library) |
| **Conformance** | Yes (fitness, precision, deviations) | Yes | Enterprise tier | No | Yes (library) |
| **Simulation** | Yes (discrete-event, parameters mined from the log) | Yes | Enterprise tier | No | Partial (library) |
| **Object-centric** | Yes, OCEL 2.0 with object states | Yes (flagship) | Limited | No | Yes (library) |
| **AI assistant** | Yes, chat that calls the mining tools, plus an MCP server | Yes (Process Copilot, cloud) | No | No | No |
| **Connectors** | CSV, XES, OCEL 2.0, REST, SQL, Jira, GitHub, Zendesk, Odoo | 60 to 100+ (enterprise) | Enterprise tier | File import only | File import (library) |
| **Pricing** | Free | Six-figure, multi-year | Paid enterprise (the free CE is archived) | Per-seat licence | Free (AGPL) |

Other products run on your own servers too. IBM Process Mining (on
OpenShift), UiPath (Automation Suite), QPR ProcessAnalyzer and mpmX all do,
under commercial licences. FlowMiner is free and its source is open.

## 1. One edition, under MIT

You can run FlowMiner, fork it, change it and build on it. Conformance,
simulation, object-centric mining, the connectors and the AI assistant are
all in one repository. Nothing is held back for a paid tier.

FlowMiner used to run on pm4py, which is AGPL-3.0. It no longer does. The
mining algorithms are now FlowMiner's own, most of them in a Rust extension
(`backend/rust_accel`), and neither the app nor its Docker images contain
pm4py. The test suite still installs it, to check that both give the same
results.

**One part isn't settled.** FlowMiner's Inductive Miner began as a
translation of pm4py's. A review on 22 December 2026 found that about ten
functions, plus a loop in the log skeleton code, still follow pm4py's source
too closely to call them independent. Until they are rewritten, treat those
parts as AGPL-3.0. That makes no difference if you run FlowMiner unchanged
for your own team. If you plan to change FlowMiner and offer it over a
network, or ship it inside a product, ask your lawyer first.

The libraries FlowMiner uses keep their own licences.
[`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) lists the Rust ones
that are not MIT.

## 2. You can leave

Once your event data and dashboards live in a vendor's cloud, moving out is
a project. The public dispute between Celonis and SAP over data-access
pricing shows that the cost of reaching your own ERP data can also change
while you are under contract.

FlowMiner keeps your data in your own Postgres database and on your own
disk, and gives you ways out:

- **Project export.** `GET /projects/{id}/export` returns a project's
  metadata, dashboards, alerts, KPIs, initiatives and rules as one JSON
  file, and `POST /projects/import` reads it back. The file lists the event
  logs by SHA-256 checksum and does not contain them. You copy the log files
  yourself, and the import matches them by checksum.
- **Open formats out.** Results export to CSV and Excel, and discovered
  models to BPMN XML. Object-centric logs stay in OCEL 2.0.
- **Open formats in.** CSV, XES, OCEL 2.0, Parquet and Excel files, REST
  APIs, SQL databases, and connectors for Jira, GitHub, Zendesk and Odoo.
  Any source works if it has a case ID, an activity and a timestamp.

## 3. One analyst can run it

A Celonis rollout often means a Center of Excellence, a systems integrator to
build the data model, and analysts who know PQL, Celonis's own query
language. FlowMiner is built for one analyst to get results on the first
day.

- **Column mapping.** When you upload a file, FlowMiner guesses which column
  is the case ID, activity, timestamp, resource and cost, and shows how sure
  it is of each. You confirm or correct it.
- **Ask AI.** Ask "where are the bottlenecks?" and the assistant runs the
  mining tools on your log and answers with the numbers. It can draw a
  chart or suggest a filter. It works with OpenRouter, Anthropic, OpenAI or
  a local Ollama model.
- **Extraction Copilot.** If your data is still in a source system, the
  copilot asks about your tables and writes the PostgreSQL query that turns
  them into an event log. It explains the query and says how confident it
  is.
- **MCP server.** Claude Desktop, Cursor and Zed can query your FlowMiner
  instance directly.

## 4. Quick to start

Disco is popular because you open a file and see a map. FlowMiner tries to
be nearly that quick, with accounts, sharing and storage on top.

```bash
git clone https://github.com/flowminer-stack/flowminer.git
cd flowminer
make init-env
make up
```

`make up` starts the API, Postgres, Redis, the workers and the web app, and
waits until they are healthy. Register the first user, who becomes the
admin. Then upload `docs/examples/running-example.csv`, confirm the mapping,
and you have a process map. The stack is sized for a server with 4 GB of
memory.

## 5. It runs inside your network

Banks, hospitals and defence suppliers often can't send process data to a
vendor's cloud. Celonis and Signavio are cloud products today.

All of FlowMiner runs on machines you control. Connector passwords and other
secrets are encrypted in the database with a key you hold. Data leaves your
network only through what you set up yourself, such as an AI provider, a
connector or a webhook. With a local Ollama model, the AI stays inside too.

Three privacy controls ship with it:

- **Pseudonyms.** FlowMiner can replace resource names, case IDs and chosen
  columns with stable tokens. The same input always gives the same token, so
  anyone who can list the possible values can reverse it. This is
  pseudonymisation. It does not meet the GDPR standard for anonymous data.
- **Roles.** Admins, analysts and viewers have different rights, and you
  decide which roles may see the original values. This is what stops people
  from identifying someone, not the tokens.
- **Audit log.** FlowMiner records every change.

## 6. Object-centric mining

A real order touches items, deliveries and invoices, and one case ID can't
describe all of them. Object-centric mining follows each object. FlowMiner
includes:

- OCEL 2.0 import, and OCEL 2.0 as the internal format.
- Object-centric directly-follows graphs and Petri nets, object lifecycles,
  and reports across object types.
- Object states, after Kretzschmann, Berti and van der Aalst (EDOC 2025).
  FlowMiner adds an event when an object changes state, so you can study
  lifecycles in logs that never recorded them. Any OCEL 2.0 reader can open
  the result.

It does not include OPerA performance figures (synchronization, pooling,
lagging and flow time on the object-centric Petri net). They need the `ocpa`
package, which requires a pm4py version from before OCEL 2.0, so FlowMiner
leaves it out. `GET /api/v1/ocel/{id}/opera-performance` says so.

## When to pick something else

- You need a large catalogue of connectors that a vendor maintains under an
  SLA. FlowMiner has far fewer than Celonis.
- You want a vendor to build the data model, run the rollout and answer for
  support. FlowMiner is software you run yourself.
- You need OPerA performance figures on object-centric models.

The [README](../README.md) has the full quick start, and
[`docs/roadmap/`](./roadmap/) has the plans.
