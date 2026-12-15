# Feature gaps and what to build next

Track 3 of the 2026-12 improvement program. Written 2026-12-15 on the worktree branch at `1a3bf09`. Research covers 13 competitors or tools, 59 papers (15 seed references, 44 newer papers), pm4py's repository, and a code check of every capability in the matrix.

Ids used here are `R-NNN` (ranked opportunities), `L-NN` (literature) and `D-NN` (do not build). Every URL and its access date is in `docs/research/2026-12-15-sources.md`.

## 0. How to read this, and what the evidence can and can't support

Status labels for FlowMiner follow the program rules.

- **done**: shipped and reachable in the UI or API.
- **hidden**: the backend exists, and a search of `frontend/src` finds no caller (or no way to reach it).
- **broken**: reproduced against the running stack on 2026-12-15 (the shared stack on port 3000, GET requests only).
- **missing**: searched `backend/app` and `frontend/src`, nothing found.
- **partial**: some of the capability is done, and the text says which part.

Limits on the external evidence. These matter for how far to trust the matrix.

- Reddit (r/processmining) and LinkedIn were not reachable by the fetch tool, and no Reddit thread surfaced in search. There are no Reddit quotes in this report. The community themes in section 7 come from academic studies, vendor posts and review aggregates instead.
- G2, Gartner Peer Insights, Capterra and TrustRadius returned HTTP 403. Review quotes marked "snippet" come from search-result text. PeerSpot and AWS Marketplace pages (which mirror G2 reviews) were readable and are the main review source.
- The Gartner Magic Quadrant text is paywalled. Placements come from vendor press releases, and they are marked as vendor claims.
- Vendor pages are marketing. A feature listed as "Y" in the matrix means a vendor page or release note says it ships, not that I tested it.
- FlowMiner has no customer reports in the repo that this track could read, so none are used.
- "Unverified" means I could not confirm a claim from a page I opened. I left those out of conclusions unless the text says otherwise.
- The research subagents that collected the competitor and paper notes were told to flag unverified items. I re-opened a sample (the Celonis Sovereign announcement, the QPR page on the 2026 Gartner name, PyPI for pm4py, and three arXiv entries) and all matched.

## 1. Summary: what to do next

The June 2026 audits said FlowMiner has the depth and loses on findability. That still holds. Six months later three things changed the picture.

1. **The analyst bar moved.** Gartner replaced the "Magic Quadrant for Process Mining Platforms" with the "Magic Quadrant for Process Intelligence Platforms" (5 May 2026). Process modeling, task mining, closed-loop action and AI agent observability are now in the scope vendors describe. Object-centric mining is table stakes. Microsoft went GA in June 2026, Signavio in January 2026, and QPR and IBM ship it.
2. **AI plus MCP is no longer a differentiator on its own.** Celonis, QPR and Pega ship MCP servers. UiPath published a skill for coding agents (public preview, 16 Sept 2026). A community `pm4py-mcp` exists. FlowMiner's MCP server (12 read-only tools, stdio) is a baseline now, not a lead.
3. **FlowMiner has a licence problem the June audits did not see.** pm4py (imported in 29 backend files) is AGPL-3.0 on PyPI, and `docs/why-flowminer.md` sells FlowMiner as "no AGPL trap" under MIT. This needs a legal answer before the sovereignty pitch goes any further (R-001).

The ranked list in section 8 has 21 items. The first ten:

| Rank | Id | What | Impact | Effort | Sets us apart | Status today |
|---|---|---|---|---|---|---|
| 1 | R-001 | Resolve the pm4py AGPL exposure | critical | M to XL | high | missing |
| 2 | R-002 | Put the data-quality report in the first-run path | high | S to M | medium | hidden |
| 3 | R-003 | Fix two broken endpoints and label degraded modes | medium | S | low (trust) | broken |
| 4 | R-004 | Account security and team admin UI (MFA, password reset, teams) | high | S to M | low (blocker) | hidden |
| 5 | R-005 | Close the cheap open items from the June audits | medium | S | medium | missing |
| 6 | R-006 | Surface the analyses that have a backend and no page | high | M | medium | hidden |
| 7 | R-007 | Goal-first chooser on top of the analyses catalog | high | M | high | missing |
| 8 | R-008 | Widen the chat tools and MCP tools, add remote MCP | high | M | medium | partial |
| 9 | R-009 | Import BPMN and PNML as conformance reference models | high | S to M | low | missing |
| 10 | R-010 | Explain why cases wait (waiting-time causes) | high | M | high | partial |

The "do not build" list is in section 9. The short version. No PQL clone, no process modeling suite, no warehouse-native engine, no deeper task mining, no neural prediction models, no federated or homomorphic process mining.

## 2. What the June audits recommended, and where each item stands

Source files: `docs/audits/competitive-ux-audit-2026-06-10.md` (the "June report") and `docs/audits/fable5-audit-2026-06-10.md` (the "Fable audit"). Status checked in code on this branch.

| Item (Fable rank) | Status 2026-12-15 | Evidence |
|---|---|---|
| Tag `v0.1.0`, release pipeline (1) | done | `git tag` shows `v0.1.0` and `v0.1.1`. The first working release is `v0.1.1` (project memory). |
| Replace `<you>` clone URLs (1) | open | `README.md:83`, `CONTRIBUTING.md:24`, `docs/why-flowminer.md:169` still contain `github.com/<you>/flowminer`. |
| Fresh-install embarrassments (2): `/` shortcut | done | `frontend/src/hooks/useKeyboardShortcuts.ts:10` says the command palette owns `/` and Cmd/Ctrl+K. |
| Fresh-install embarrassments (2): AI-without-key card, tour selector, `dvh` | not checked here | Track 2 covers UI. `llm_configured` is not referenced in `MissionControlPage.tsx`. |
| Deploy the demo, bake in rust_accel and optional deps (3, 6) | done | Both June reports carry a correction note. `lingam`, `shap`, `simpy`, `duckdb` are in `backend/requirements.txt`. |
| Data-quality banner on Mission Control (4) | open | `DataQualityCard` is used in `ProcessViewPage.tsx:57` and `UploadPage.tsx`. `MissionControlPage.tsx` has no quality reference. |
| Depth-first copy, publish support pricing (5) | open for pricing | `SUPPORT.md` lists four services and "email us", no tiers, no price. |
| Degraded-mode labels (6) | partial | OPerA returns a clear 501 when `ocpa` is missing (honest, but the feature is dead by default). `causal.py:81-106` still falls back to a Pearson graph. |
| Apromore and Disco migration wizard (7) | open | No competitor-specific importer. XES import works (`xes_connector.py`). |
| Analyses catalog (8) | done | `AnalysisPalette`, `ProjectSubnav`, global palette (project memory, 2026-06-07). |
| Goal-first chooser (8) | open | No component for it in `frontend/src`. |
| Widen chat tools to slowest cases, SLA risk, SNA, what-if (9) | open | `backend/app/services/ai/chat_tools.py` still has 7 tools: `show_bottlenecks`, `show_rework`, `show_variants`, `show_events_over_time`, `get_summary`, `show_conformance`, `propose_filters`. |
| ProcessView declutter, filter unification (10) | not checked here | Track 2. |
| Connector test with unsaved config (11) | open | No `test-config` route in the API or frontend. |
| Jira write-back slice (12) | done, and wider than asked | `action_engine.py:647` `create_external_record`. Connectors with `supports_write_back=True`: Jira, ServiceNow, Salesforce, GitHub. UI option at `ActionRulesPage.tsx:83`. |
| Live Ops page on the stream (13) | open | `GET /streaming/live-kpis` and `POST /streaming/ingest` have no frontend caller. |
| Templates auto-seed, enterprise recipes (14) | not checked here | `TemplatesPage.tsx:69` still has a manual seed call. |
| Collaboration honesty, graph builtins in KPIs (15) | open | `CommentThread.tsx:123` placeholder says "@mentions supported", and `annotations.py` has no mention handling. `infra/safe_expression.py` has no graph builtins. |

New since June that the earlier audits could not know: the Gartner category change, OC mining GA at Microsoft and Signavio, MCP servers at three competitors, Celonis announcing a self-hosted "Sovereign" option, the Apromore acquisition closing, pm4py moving repository, and the licence point in R-001.

## 3. Market snapshot

### 3.1 What Gartner expects

- The 2026 edition is the **Magic Quadrant for Process Intelligence Platforms**, published 5 May 2026 (QPR page, Celonis and SAP releases). It replaces the "Process Mining Platforms" title used up to the 15 April 2025 edition.
- Confirmed 2026 Leaders (from vendor releases): Celonis, SAP Signavio, Pega, ARIS. QPR is a Visionary (its fourth year). Microsoft, UiPath, IBM, Apromore and mpmX were evaluated per a trade-press list, but I could not confirm their placement.
- SAP's reading of the new market definition covers process mining, task mining, modeling, analysis, optimization, monitoring, automation discovery and governed repositories in one environment. ARIS relays Gartner guidance to prefer closed-loop execution over passive discovery, to include agent mining and observability, and to treat process intelligence as part of AI governance. The Critical Capabilities abstract headings are Process Mining, Holistic Discovery, Process Modeling, Data Access and Integration, Operational Management, and Predictive Analytics and Simulation, plus AI and governance (search snippet of gartner.com/doc/7843781).
- Reading for FlowMiner: a discovery-only tool sits outside the category as now defined. FlowMiner already covers mining, closed-loop action, simulation, prediction and some governance. It is thin on modeling, task mining and agent observability. Section 9 explains why the answer is not to chase all three.

### 3.2 Vendor facts that change the story

| Vendor | Deployment | Public price | 2024 to 2026 headline | Recurring complaint |
|---|---|---|---|---|
| Celonis | SaaS. "Celonis Sovereign" self-hosted option announced 2 Dec 2026, no date. | None. Free self-serve plan reported gated in May 2026 (community post). | Context Model GA, Apollo GA, Delphi prediction models in private preview, Process Simulation, MCP server, Orchestration Engine GA (Celosphere 2025, 2026). | Cost, steep PQL learning curve, UI churn and outages, sovereignty. |
| SAP Signavio | Multi-tenant cloud (AWS). | None. 30-day trial. | Object-centric data model GA Jan 2026. Joule assistant GA. Data-driven simulation GA mid-2026. AI process modeler beta. | Cost, thinner mining depth, slow on large data, weak outside SAP. |
| Apromore | Enterprise cloud. The free self-hosted Community Edition was archived 29 Aug 2025. | None. 30-day trial, free academic licence. | Salesforce completed the acquisition 3 Nov 2025. Copilot family, native task mining (10.3), Compliance Center. | Small review base. Connectors and complexity. |
| UiPath Process Mining | SaaS or Automation Suite (self-hosted). | Consumption units: 1 Platform Unit = 625 event-log rows. No dollar price. | Root cause analysis GA Feb 2026. Process Insights GA Oct 2026. Simulation GA in Suite 2.2610. Coding-agent skill in preview (Sept 2026). | Cost, dbt and SQL data prep, SAP integration, adoption. |
| Microsoft Power Automate Process Mining | Cloud plus a Windows desktop client. | $5,000 per tenant per month (add-on to Power Automate Premium). | Object-centric GA 5 June 2026. Process intelligence experience and custom KPIs GA. Copilot (Data Lake only). | Heavy desktop client, no ETL, weak outside Microsoft data. Few process-mining-specific reviews. |
| IBM Process Mining | SaaS or on-prem (OpenShift). | $4,250 per month SaaS, $2,885 per month on-prem (published). | 2.0 (Dec 2024): assistant, object-centric model, simulation. 2.1: data-analyst agent, organization mining GA. 2.2.1 (Sept 2026): on-prem AI assistant, direct JDBC ingest, auto data modeling. | Needs clean event data, learning curve, large-data slowness (Capterra snippet). |
| Fluxicon Disco | Desktop only. | Not published. Free demo, academic licences. | Disco 4.0 (Jun 2024) and 5.0 (4 Dec 2026) are maintenance releases. No AI, simulation or OC. | "Great for only process discovery but not beyond" (Gartner snippet). |
| QPR ProcessAnalyzer | Snowflake Native App, cloud, hybrid, on-prem. | Not published. 30-day trial. | MCP server (2026.4, 2026.5). AI root cause on Snowflake. OCEL 2.0 support claimed. "AI Agent Mining" claimed. | Hard expression language, script tooling (old reviews). |
| Mehrwerk mpmX | On-prem or cloud, native on Databricks, Snowflake, Qlik. | Not public. | Rebranded to mpmX, AI Context Layer, Fortino Capital acquisition (2025). | Small sample of reviews. No release notes found. |
| ABBYY Timeline | Cloud. | Not public. | 6.2.0 (Jan 2026) queue-time metrics. IDP analytics digital twin (Jul 2025). No AI or OC in release notes. | Template setup, learning curve. |
| Everflow (Pega) | Folded into Pega in 2022. `everflow.ai` does not resolve. | Not public. | Pega Platform 26 exposes an MCP service. Pega is a 2026 Leader. | No reviews found. |
| ProM | Desktop (Java), free. | Free. | 6.14 (2024), 6.15 (2025). Active packages: DiSCover, Ebi (stochastic), object-centric local process models. Core repo quiet since 2023-11. | GUI-bound research software. |
| pm4py | Python library. AGPL-3.0, commercial licence by quote. | Free or quote. | 2.7.23.17 on 2026-12-14. Repository moved to `process-intelligence-solutions/pm4py`. Release notes stop at 2.7.22. | Single-threaded, in-memory, soundness and determinism bugs in classic algorithms. |

Apromore's "SaaS only" status comes from one German tool review (ki-syndikat.de). GitHub confirms the Community Edition is deprecated, not that self-hosting is gone for paying customers. Treat that as probable, not certain.

Two legal items affect FlowMiner more than most features.

- **Celonis patent.** The Munich I Regional Court (7 O 12849/25) ruled on 24 Sept 2026 for Celonis on EP 3 139 274 B1, a method for computing net throughput time between events that excludes periods such as nights and weekends. It enjoins one Signavio feature in Germany. SAP is appealing and has a nullity action pending. This bears on R-019.
- **SAP API policy (April 2026).** SAP restricts non-published APIs, large-scale extraction and AI agents that plan API call sequences outside SAP-endorsed paths. Forrester told CIOs to pause multiyear third-party AI deals that depend on SAP data. FlowMiner's SAP connector uses OData, RFC and change documents. Current enforcement is unverified. Keep the connector on published OData and CDS interfaces and say so in the docs.

## 4. Competitor feature matrix

Legend for competitor columns. **Y** a vendor page or release note says it ships. **P** partial, preview, beta or announced without a date. **N** not offered per the pages read. **?** could not verify. The last column is FlowMiner's status from section 5.

Columns: Cel Celonis, Sig Signavio, Apr Apromore, UiP UiPath, MS Microsoft, IBM, Dis Disco, QPR, mpm mpmX, ABB ABBYY, Pega (incl. Everflow), ProM, pm4py.

| Capability | Cel | Sig | Apr | UiP | MS | IBM | Dis | QPR | mpm | ABB | Pega | ProM | pm4py | FlowMiner |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Object-centric mining | Y | Y | ? | P | Y | Y | N | Y | ? | N | ? | Y | Y | done (OC-DFG, OC Petri net, state-aware) |
| OC performance metrics | Y | ? | ? | ? | ? | ? | N | ? | ? | N | ? | ? | ? | broken (OPerA returns 501 by default) |
| Conformance to an imported BPMN or Petri net | ? | Y | Y | Y | ? | P | N | Y | P | ? | P | Y | Y | missing (JSON reference model only) |
| Simulation, what-if | P | Y | Y | Y | ? | Y | N | ? | ? | Y | ? | Y | P | done (DES, parameter mining). Monte Carlo hidden |
| Predictive models | P | ? | Y | ? | ? | ? | N | P | ? | Y | ? | ? | P | done (cases at risk, SHAP). Four endpoints hidden |
| Prescriptive advice | P | ? | Y | ? | ? | Y | N | ? | ? | ? | ? | ? | N | missing (counterfactual endpoint hidden) |
| Closed loop, write-back, orchestration | Y | P | P | Y | ? | Y | N | P | ? | P | Y | N | N | done (action rules, 4 write-back connectors) |
| AI assistant, natural language | Y | Y | Y | P | Y | Y | N | Y | P | ? | Y | N | P | done (7 chat tools, narrate, extract) |
| MCP server or agent access | Y | ? | ? | P | ? | ? | N | Y | ? | ? | Y | N | P | done (12 tools, stdio, read-only) |
| Observability of AI agents | P | ? | ? | ? | ? | ? | N | Y | ? | ? | ? | N | N | partial (bot vs human classification only) |
| Task mining | Y | ? | Y | Y | Y | Y | N | P | ? | Y | Y | N | P | partial (prototype agent, cross-link endpoint) |
| Process modeling (BPMN editor) | ? | Y | Y | ? | ? | P | N | Y | P | ? | P | Y | P | partial (viewer, export, text-to-BPMN) |
| Automatic root cause | P | P | Y | Y | ? | Y | N | Y | ? | ? | ? | P | P | done (root cause, LiNGAM DAG) |
| Query or metric language | Y (PQL) | N | ? | Y (dbt, SQL) | ? | Y (OpenSQL) | N | Y (expressions) | ? | ? | ? | N | P | partial (filter DSL, SQL sandbox, KPI expressions) |
| Connector library | Y (60 to 100+) | Y (SAP-led) | P | Y | P | P | N | Y | ? | Y | ? | N | N | done (18 connectors) |
| AI-assisted data modeling | Y | ? | ? | P | Y | P | N | ? | ? | ? | ? | N | N | done (column mapper, log builder suggestions) |
| Real-time or streaming | ? | ? | ? | ? | ? | Y | N | ? | ? | ? | ? | N | P | hidden (backend only) |
| Business-calendar net time | Y | Y | ? | ? | ? | ? | Y | ? | ? | ? | ? | ? | P | missing |
| Warehouse-native compute | Y | ? | ? | ? | P | ? | N | Y | Y | ? | ? | N | N | missing (by design, see D-03) |
| Self-hosted option | P | N | N | Y | N | Y | Y (desktop) | Y | Y | N | ? | Y | Y | done |
| Public price or free tier | N | N | N | P | Y | Y | N | N | N | N | ? | Y | Y | free (MIT). Support tiers unpublished |

Notes on cells that carry a judgement.

- Celonis "simulation P" and "prediction P" are announcements or private preview as of Celosphere 2026. Signavio "agents P" is beta per its own release notes.
- IBM "prescriptive Y" is the product page claim. I found no release note that explains the method.
- QPR "agent observability Y" is a vendor claim ("AI Agent Mining"). No release note describes it.
- Apromore object-centric support is listed by one vendor-landscape blog (Kai Waehner) and I found no Apromore release note. I kept it as "?".
- ProM "object-centric Y" rests on research packages (object-centric local process models) in the `promworkbench` GitHub organisation.
- pm4py "predictive P" counts the `ml` feature extraction extra. It has no predictive module.

## 5. FlowMiner code check

How this was done. Searched `backend/app/api`, `backend/app/services`, `frontend/src/pages` and `frontend/src/components` for each capability. For "hidden" I compared the 317 operations in the saved OpenAPI schema with every string in `frontend/src` and then grepped by name for each candidate. For "broken" I called the endpoint on the shared stack with the `admin` account (GET only) and saved the response.

### 5.1 Done and verified live

| Capability | Evidence |
|---|---|
| Stochastic conformance (EMD) | `GET /mining/conformance/{id}/stochastic` on sepsis returned `emd_distance 0.3658`, 1.8 s. Code: `services/conformance.py:859`. |
| Queue mining | `GET /mining/queue-mining/{id}` 200 in 0.1 s. `services/queue_mining.py` splits waiting time into resource contention, inter-batch wait and a residual. |
| Causal DAG (LiNGAM) | `GET /mining/causal-dag/{id}` 200 in 4.1 s. |
| Data-quality report | `GET /mining/quality/{id}` 200, score 85 on sepsis. |
| DCR rules, decision rules | Both 200. DMN export exists (`services/dmn_export.py`). |
| Staff assignment, automation candidates | Both 200. |
| OC Petri net | `GET /ocel/{id}/oc-petri-net` 200 in 1.7 s on the container log. |
| Write-back | `action_engine.py:647`. Connectors with write-back: Jira, ServiceNow, Salesforce, GitHub. |
| Alerts to email, Slack, Teams, webhook | `services/infra/notifier.py`. |
| BI feeds for Power BI, Tableau, Looker | `api/bi.py`, 7 flat endpoints. |
| Python SDK | `sdk/flowminer` (async client). |
| SSO, SAML | `api/sso.py`, `api/saml.py`. |
| Log builder and recipes | `api/log_builder.py`, `services/recipes/`. |

### 5.2 Exists but hidden (no frontend caller found)

| Backend | What it is | Name searched in `frontend/src` |
|---|---|---|
| `GET /mining/predict/next-activity`, `/suffix`, `/remaining-time`, `/outcome` | Four prediction models | Only `cases-at-risk`, `explain`, `model-health` have UI types. |
| `GET /mining/counterfactual/{id}` | Counterfactual search | 0 hits for `counterfactual`. |
| `POST /mining/simulate/monte-carlo` | Monte Carlo simulation | 0 hits. |
| `POST /mining/ltl-check/{id}` | LTL property checking | 0 hits. |
| `GET /mining/staff-assignment/{id}` | Who does which activity | 0 hits for `staff-assign`. |
| `POST /mining/cluster-dbscan/{id}` | Second clustering method | 0 hits. |
| `/streaming/live-kpis`, `/streaming/ingest` | WebSocket and ingest for live KPIs | Only the dashboard collab socket exists. |
| `/case-tags` | Tag cases | 0 hits. |
| `/etl` pipelines | ETL pipeline CRUD, preview, execute | No ETL client in `frontend/src/api`. |
| `/templates/install-from-url` | Install a template from a URL | 0 hits. |
| `GET /event-logs/{id}/export/xes` | XES export | 0 hits for `export/xes`. |
| `/auth/mfa/enroll`, `/verify`, `/disable` | TOTP-style MFA | 0 hits for `mfa`, `totp`, `authenticator`. |
| `/auth/forgot-password`, `/reset-password`, `/verify-email`, `/send-verification` | Password reset and email verification | 0 hits for `forgot`. |
| `/teams` and `/teams/{id}/members` | Team CRUD and membership | No teams client. Teams in the test stack were created by API. |
| `GET /mining/digital-twin/{id}` | DES parameter bundle | 0 hits (and it is broken, see below). |

### 5.3 Exists but broken (reproduced)

| Endpoint | What happens | Evidence |
|---|---|---|
| `GET /ocel/{id}/opera-performance` | HTTP 501 on the default install: "OPerA performance metrics require the optional 'ocpa' package". `ocpa` is deliberately excluded by the pm4py pin (`backend/requirements.txt:104-115`). The feature shipped (`docs/roadmap/ocel-tools.md` marks it DONE) but is dead for every default install, including the live stack. | Response saved 2026-12-15. |
| `GET /mining/digital-twin/{id}` | HTTP 500 `UnboundLocalError: cannot access local variable 'sorted_df'` on the sepsis log. `services/mining/advanced_discovery.py` assigns `sorted_df` inside an `if` block (about line 313) and reads it unconditionally about 25 lines later. No frontend caller, so users cannot hit it, but any API client can. | Response saved 2026-12-15. |

### 5.4 Missing

BPMN or PNML import for conformance (no `read_bpmn` or `read_pnml` in `backend/app`, and `SideBySideConformance.tsx:15-17` says "We don't have a BPMN upload path yet"). OCEL export (no write endpoint, only `write_ocel_to_disk` internally). Object-centric conformance and object-centric prediction. Event abstraction. Business-calendar-aware durations (only an "events outside business hours" insight in `mining/insights.py:573`). Goal-first chooser. Connector test with unsaved config. Competitor-specific importers. Internationalisation (no `i18next` or similar). Graph-aware KPI builtins. Treatment-effect (uplift) recommendations. Agent-trace ingestion. Remote or authenticated MCP.

### 5.5 Partial

- Task mining. `tools/capture_agent` is a prototype, and `services/task_mining.py` is a small pattern counter. The task-to-process cross-link endpoint is the distinctive part.
- Agent mining. `services/ai/agent_mining.py` classifies resources as human, bot or system by name patterns and timing. It does not observe AI agents.
- Streaming. Backend is real. No page.
- Collaboration. Threaded annotations work. `@mentions` are a placeholder.

## 6. Literature notes
Every paper below was opened or queried (Crossref, Semantic Scholar, arXiv, Springer, an open PDF or GitHub) on 2026-12-15. DBLP, ScienceDirect and ACM pages blocked automated access. "Abstract only" in a paragraph means the full text was not read. Ids L-01 to L-33 come from the first scan and L-50 to L-79 from the second. Four ids (L-52, L-57, L-64, L-79) were duplicates of L-30, L-11, L-15 and L-22 and were removed, so the numbering has gaps. Each entry ends with a "FlowMiner today" line from the code check.

### 6.1 Seed references from the plan, verified

| Seed in the plan | Result | Correct citation |
|---|---|---|
| van der Aalst, *Process Mining: Data Science in Action* (2016) | verified | W. van der Aalst, *Process Mining: Data Science in Action*, 2nd ed., Springer, 2016. DOI 10.1007/978-3-662-49851-4 (L-01) |
| Suriadi et al., "Event log imperfection patterns for process mining", Information Systems (2017) | verified, title was shortened | S. Suriadi, R. Andrews, A. ter Hofstede, M. Wynn, "Event log imperfection patterns for process mining: Towards a systematic approach to cleaning event logs", Information Systems 64, 2017, 132-150. DOI 10.1016/j.is.2016.07.011 (L-02). Crossref also lists a 2026 Information Systems 137 record with the same title and only Andrews and Wynn as authors (DOI 10.1016/j.is.2025.102645). I could not open it. Do not cite it. |
| Leemans, Fahland, van der Aalst, Inductive Miner family (2013 onward) | verified, three papers named | L-03, L-04, L-05 |
| Augusto et al., Split Miner (2017, 2019) | corrected | The 2017 paper is at IEEE ICDM, not ICPM. The journal version is Knowledge and Information Systems 59(2), online 2018, print 2019 (L-06, L-07) |
| Teinemaa et al., ACM TKDD (2019) | verified | ACM TKDD 13(2), 2019. DOI 10.1145/3301300 (L-08) |
| Tax et al., LSTM, CAiSE (2017) | verified | CAiSE 2017, LNCS, 477-492. DOI 10.1007/978-3-319-59536-8_30 (L-09). The CAiSE name comes from the LNCS volume, not from the conference page. |
| Camargo et al., Simod | corrected | The 2020 paper is in Decision Support Systems 134, article 113284, not Information Systems (L-10). The 2023 Information Systems paper is "Learning business process simulation models: A hybrid process mining and deep learning approach", IS 117, 102248 (L-54). The current tool paper is SoftwareX 30 (2025), 102157 (L-11). No "2023 Simod update" paper by that name exists. |
| Mannhardt et al., differential privacy for event logs (2019) | verified, subtitle supplied | BISE 61(5), 2019, 595-614. DOI 10.1007/s12599-019-00613-3 (L-12). A short German note with a similar title (Informatik Spektrum 42, 2019) is a different item. |
| Bose et al., concept drift (2014) | corrected title | "Dealing With Concept Drifts in Process Mining", IEEE TNNLS 25(1), 2014, 154-171. DOI 10.1109/TNNLS.2013.2278313 (L-13) |
| Berti et al., OCEL 2.0 specification (2024) | verified | arXiv:2403.01975, 4 March 2024, 13 authors, no venue on arXiv (L-14) |
| Berti, Kourani, van der Aalst, PM-LLM-Benchmark (2024) | verified, venue added | arXiv:2407.13244 (18 July 2024). Published in LNBIP, 2025, 610-623, DOI 10.1007/978-3-031-82225-4_45. The workshop name was not confirmed (L-15) |

Tally: 8 verified as given, 3 corrected, 0 dropped. Three of the plan's seeds expanded into several papers (Inductive Miner, Split Miner, Simod), which is why the list has 15 entries.


### 6.2 Foundations, discovery and data quality

**L-01.** W.M.P. van der Aalst. Process Mining: Data Science in Action. 2nd ed., Springer, 2016. DOI 10.1007/978-3-662-49851-4.

Link: <URL https://link.springer.com/book/10.1007/978-3-662-49851-4>

This is the standard textbook. It covers event log and XES basics, discovery, conformance, enhancement, and organizational and operational support. From general knowledge, since I only opened the catalogue page. There is no dataset or benchmark claim. pm4py and ProM follow its definitions, so FlowMiner already implements most of it. Use it as the vocabulary reference for docs and for the LLM chat's glossary (effort S, no engineering needed).

*FlowMiner today.* Done. Vocabulary reference only.

**L-02.** S. Suriadi, R. Andrews, A.H.M. ter Hofstede, M.T. Wynn. Event log imperfection patterns for process mining: Towards a systematic approach to cleaning event logs. Information Systems 64, 2017, 132-150. DOI 10.1016/j.is.2016.07.011.

Link: <URL https://api.crossref.org/works?query.bibliographic=Event+log+imperfection+patterns+for+process+mining+Suriadi+&rows=3>

The paper names a catalogue of recurring data-quality problems in event logs, such as form-based event capture, inadvertent time travel, unanchored events, and elusive cases. For each it gives a detection and repair approach, per my recollection. I did not re-read it, and evidence from real logs (a case study with a hospital log, from memory) is unchecked. pm4py has generic filters and timestamp fixes, but I did not find a module that detects these named patterns, so I rate it unknown. FlowMiner could ship a data-quality report that checks 6 to 8 of the patterns (duplicate timestamps, same-timestamp ordering, missing case ends, label variants). That is effort M, and it fits the existing connection journey and the "data-quality banner" idea in the backlog.

*FlowMiner today.* Partly done. `services/data_quality.py` checks missing values, duplicates, timestamps and outliers. It has no detectors for the named patterns (elusive cases, form-based events, polluted labels). The report is not shown on Mission Control (R-002).

**L-03.** S.J.J. Leemans, D. Fahland, W.M.P. van der Aalst. Discovering Block-Structured Process Models from Event Logs - A Constructive Approach. PETRI NETS 2013, LNCS, 311-329. DOI 10.1007/978-3-642-38697-8_17.

Link: <URL https://api.crossref.org/works?query.bibliographic=Discovering+Block-Structured+Process+Models+From+Event+Logs+A+Constructive+Approach+Leemans&rows=2>

This introduces the Inductive Miner (IM). It splits the directly-follows graph into sequence, exclusive choice, parallel and loop cuts and recurses, so every output is a sound process tree. Rediscoverability and fitness guarantees are proven in the paper, from general knowledge. pm4py has algo/discovery/inductive. FlowMiner already ships it. No work needed, except the note in the backlog that discover_inductive is slow on BPIC2019 and not ported to Rust.

*FlowMiner today.* Done through pm4py and the Rust port.

**L-04.** S.J.J. Leemans, D. Fahland, W.M.P. van der Aalst. Discovering Block-Structured Process Models from Event Logs Containing Infrequent Behaviour. BPM Workshops 2013, LNBIP, 2014, 66-78. DOI 10.1007/978-3-319-06257-0_6.

Link: <URL https://api.crossref.org/works?query.bibliographic=Discovering+Block-Structured+Process+Models+From+Event+Logs+Containing+Infrequent+Behaviour&rows=3>

IMf adds a noise threshold that filters infrequent directly-follows edges and traces before choosing cuts. It targets real logs with noise where plain IM overgeneralizes. The evaluation, from memory, used real-life logs and a comparison with other miners. pm4py exposes a noise_threshold on the inductive miner (the inductive directory exists, parameter detail not read).

*FlowMiner today.* Done. `services/discovery.py` passes a noise threshold to the Inductive Miner.

**L-05.** S.J.J. Leemans, D. Fahland, W.M.P. van der Aalst. Scalable process discovery and conformance checking. Software & Systems Modeling 17(2), 2018 (online 2016), 599-631. DOI 10.1007/s10270-016-0545-x.

Link: <URL https://api.crossref.org/works?query.bibliographic=Scalable+process+discovery+and+conformance+checking+Leemans+Fahland+van+der+Aalst&rows=3>

This extends IM to work on directly-follows graphs (IMd) and adds log-based and process-tree-based conformance, so discovery scales to large logs with limited memory. From general knowledge, it reports runs on large real logs where classic IM ran out of memory. pm4py has the DFG-based inductive variant. FlowMiner could adopt IMd as the large-log default instead of IM. Effort S if pm4py already exposes it, M if the Rust accelerator must port it.

*FlowMiner today.* Not checked whether the DFG-based variant is the large-log default.

**L-06.** A. Augusto, R. Conforti, M. Dumas, M. La Rosa. Split Miner: Discovering Accurate and Simple Business Process Models from Event Logs. IEEE ICDM 2017, 1-10. DOI 10.1109/ICDM.2017.9.

Link: <URL https://api.crossref.org/works?query.bibliographic=Split+Miner+automated+discovery+of+accurate+and+simple+business+process+models+Augusto&rows=4>

Split Miner builds a filtered DFG, then finds splits and joins to produce a BPMN model. It aims to give high fitness and precision while staying simple. I recall the evaluation compared it to Inductive Miner, Heuristics Miner and Fodina on real logs, but I did not check. pm4py has algo/discovery/split_miner. FlowMiner already lists Split discovery. No new work.

*FlowMiner today.* Done. Split Miner is in `services/discovery.py`.

**L-07.** A. Augusto, R. Conforti, M. Dumas, M. La Rosa, A. Polyvyanyy. Split miner: automated discovery of accurate and simple business process models from event logs. Knowledge and Information Systems 59(2), 2019 (online 2018), 251-284. DOI 10.1007/s10115-018-1214-x.

Link: <URL https://api.crossref.org/works/10.1007/s10115-018-1214-x>

This is the journal extension of L-06, with a longer evaluation and the concurrency oracle. Same library status as L-06. Cite this version in docs. No new work.

*FlowMiner today.* Done. Same as L-06. Cite this journal version.

**L-60.** Sadeghianasl, S., Wynn, M. T., Andrews, R., van der Aalst, W. M. P., Ko, J. "Object-centric event-data imperfection patterns." Information Systems 141 (2026), 102766. DOI 10.1016/j.is.2026.102766. Open access, received 8 June 2023, accepted 29 May 2026.

Link: <https://www.vdaalst.com/publications/z1609.pdf (full text read via pdftotext)>

This extends the Suriadi pattern idea (seed 4) to object-centric logs. It defines eight imperfection patterns, each with a description of the problem, how to detect it, and how to remedy it. Evidence is threefold. The patterns appear in ten real-life datasets, simple detectors were run on BPIC 2017 and BPIC 2020 object-centric logs (one log with natural instances of two patterns, the other with the other six injected) with high recall and accuracy reported, and 24 process mining experts rated pervasiveness and importance in a survey. The authors say datasets and detection code are public, and they point to the PraeclarusPDQ open-source suite as the type of home for such tools. I found no pm4py implementation. Effort M. FlowMiner already has a data-quality report for flat logs, so this adds eight OCEL checks (for example missing or dangling object links) and a repair suggestion for each.

*FlowMiner today.* Missing for OCEL. `GET /ocel/{id}/insights` flags object-type imbalance only (R-012).

**L-61.** Zetzsche, F., Andrews, R., ter Hofstede, A. H. M., Roglinger, M., Schmid, S. J., Wynn, M. T. "Case ID Revealed HERE: Hybrid Elusive Case Repair Method for Transformer-Driven Business Process Event Log Enhancement." Business & Information Systems Engineering 67(3) (2025), pp. 311-337. DOI 10.1007/s12599-025-00935-5.

Link: <https://api.crossref.org/works/10.1007%2Fs12599-025-00935-5>

HERE repairs the "elusive case" imperfection, where events lack a case identifier, by combining a rule-based step with a Transformer model and a human-in-the-loop review. It was built with design science. The evaluation repairs three public event logs and draws on 21 expert interviews, but the abstract text I could read was cut off before the numbers, so accuracy figures are unverified. No open-source release was confirmed. Effort L. FlowMiner's LLM column mapper handles column-level mapping only. Recovering missing case IDs needs a trained sequence model, a review UI and care about wrong merges. A rule-only subset (time window plus shared resource or object attributes) would be an S-size start.

*FlowMiner today.* Missing (R-017).

**L-62.** Ko, J., Wynn, M. T., Comuzzi, M., Maggi, F. M. "A Reinforcement Learning Framework for Event Log Anomaly Detection and Repair." 2025 7th International Conference on Process Mining (ICPM), pp. 1-8. DOI 10.1109/ICPM66919.2025.11220719.

Link: <https://api.semanticscholar.org/graph/v1/paper/DOI:10.1109/icpm66919.2025.11220719>

A reinforcement-learning policy learns to detect and fix common anomaly patterns in traces, and also handles combinations of patterns, extending the authors' earlier semi-supervised rule-based approach. The abstract states it beats trace alignment, edit-distance techniques and unsupervised deep learning on repair accuracy, using synthetic and real logs, and adds a pattern categorization. Dataset names are not in the abstract. Implementation availability is unknown to me. Effort M to L. FlowMiner has timestamp repair, and alignment-based trace repair is a smaller step that uses the existing alignment code, while the RL policy would need training data and a reward design.

*FlowMiner today.* Partly done. `POST /event-logs/{id}/repair-timestamps` repairs timestamps only.

**L-63.** Shirali, M., Fani Sani, M., Ahmadi, Z., Serral, E. "LLM-based event abstraction and integration for IoT-sourced logs." arXiv:2409.03478, 5 September 2024 (12 pages). arXiv lists related DOI 10.1007/978-3-031-78666-2_11, which I did not open, so the published venue is unconfirmed.

Link: <https://arxiv.org/abs/2409.03478>

An LLM is prompted with samples of raw sensor-event labels plus little user input and returns high-level activity labels, and a second step merges logs from several IoT sources into one log. The reported result is an average accuracy of 90 percent in detecting high-level activities in an elderly-care and health-monitoring case study. I found no implementation in pm4py. Effort S to M. FlowMiner's LLM column mapper and LLM chat already call a model, so an "abstract these labels" action is a prompt, a preview of the label mapping and a human accept step. Accuracy outside the one case study is unverified, so it needs a review step before the mapping is applied.

*FlowMiner today.* Missing. `services/ai/mapping_suggester.py` maps columns, not labels (R-017).


### 6.3 Object-centric process mining and OCEL

**L-14.** A. Berti et al. OCEL (Object-Centric Event Log) 2.0 Specification. arXiv:2403.01975, 4 March 2024.

Link: <URL https://arxiv.org/abs/2403.01975>

The specification defines OCEL 2.0 with object-to-object relations, event-to-object qualifiers and attribute changes over time, and gives JSON, XML and SQLite formats. The arXiv page I opened lists 13 authors and no venue. The paper is a standard, so there is no benchmark. pm4py supports OCEL 2.0 (objects/ocel, algo/discovery/ocel, algo/conformance/ocel, objects/ocpn). FlowMiner already has OCEL 2.0 import and OC-DFG and OC-Petri net. Gap is round-trip export of all three formats (effort S to M).

*FlowMiner today.* Done for import (JSON, XML, SQLite in `services/ocel_store.py:72`). Missing: OCEL export (R-012).

**L-16.** T.K. Smit, H.A. Reijers, X. Lu. HOEG: A New Approach for Object-Centric Predictive Process Monitoring. CAiSE 2024 (accepted); arXiv:2404.05316, 8 April 2024.

Link: <URL https://arxiv.org/abs/2404.05316>

The paper encodes an OCEL as a heterogeneous graph where events and objects are different node types, and trains a heterogeneous graph neural network for remaining-time prediction. Three OCELs were used, one from a Dutch financial institution, and it was compared to two graph encodings and two baselines. The authors say HOEG is competitive overall and wins when objects carry informative attributes and event-object links matter. The datasets are not named on the arXiv page. A search summary cites a counter-study (Galanti and de Leoni) finding gradient boosting beats graph models, which I did not open. I did not find a code link, so implementation is unknown. For FlowMiner this is effort L (PyTorch Geometric plus a graph builder on the OCEL store). A cheaper version flattens object counts and attributes into tabular features for the existing GBM (effort M) and tests whether HOEG's gain survives.

*FlowMiner today.* Missing. No object-centric prediction. `GET /ocel/{id}/features/{object_type}` gives tabular features per object type, which is the base for the cheaper tabular variant (R-012).

**L-17.** A. Gianola, M. Montali, S. Winkler. Object-Centric Conformance Alignments with Synchronization (Extended Version). arXiv:2312.08537, 13 December 2023 (v2 April 2024).

Link: <URL https://arxiv.org/abs/2312.08537>

The paper introduces object-centric Petri nets with identifiers and defines alignments for them, solved by encoding into SMT. It claims to fix cases where earlier object-centric conformance misses identity and synchronization violations. Evaluation is on "data from the literature" with no named datasets or numbers in the abstract. pm4py has algo/conformance/ocel but I did not check whether it handles identifiers, so I rate the match unknown. Effort L, because it needs an SMT solver (such as Z3) and a research-grade formalism. The pragmatic step for FlowMiner is to keep pm4py's current OC conformance and cite this as the known limit.

*FlowMiner today.* Missing. No object-centric conformance (R-012).

**L-18.** A. Berti, M. Montali, W.M.P. van der Aalst. Advancements and Challenges in Object-Centric Process Mining: A Systematic Literature Review. arXiv:2311.08795, 15 November 2023.

Link: <URL https://arxiv.org/abs/2311.08795>

It is a systematic review of object-centric process mining that covers deficiency, convergence and divergence in flattened logs, and notes that real-world adoption is still limited. It has no experiments. The paper reads as a map of what exists, so it is a good checklist for FlowMiner's OC roadmap (discovery, conformance, prediction, extraction, querying). Library status is not applicable. Effort S, reading and planning only.

*FlowMiner today.* Reference. `docs/roadmap/ocel-tools.md` already lists most of the same gaps.

**L-19.** J.-V. Benzin, G. Park, S. Rinderle-Ma. Preventing Object-centric Discovery of Unsound Process Models for Object Interactions with Loops in Collaborative Systems: Extended Version. arXiv:2303.16680, 29 March 2023.

Link: <URL https://arxiv.org/abs/2303.16680>

The authors show that the standard object-centric Petri net discovery can return unsound nets when interacting object types have loops. They extend the algorithm and prove soundness is preserved and spurious interactions are avoided. A prototype exists, but the abstract gives no experiments, so the claim rests on a proof. The pm4py objects/ocpn module and the OCPA library implement the original OC Petri net discovery, so FlowMiner probably inherits the flaw, though I did not test it. Effort M, because FlowMiner would need a soundness check on discovered OC nets and the fix needs the authors' prototype or a re-implementation.

*FlowMiner today.* Unknown. `GET /ocel/{id}/oc-petri-net` works (200 on the container log). Soundness of the nets was not checked.

**L-20.** D. Fahland, M. Montali, J. Lebherz, W.M.P. van der Aalst et al. Towards a Simple and Extensible Standard for Object-Centric Event Data (OCED) - Core Model, Design Space, and Lessons Learned. arXiv:2410.14495, 18 October 2024.

Link: <URL https://arxiv.org/abs/2410.14495>

It is a 46-page report from the IEEE Task Force on Process Mining that proposes a core data model for object-centric event data, discusses design trade-offs, and draws on five independent implementations and industrial case studies. There are no benchmarks. Because it describes a candidate successor or sibling to OCEL 2.0, it affects how FlowMiner should store OC data internally. Tool support is described in the report, not verified here. Effort M to adopt an internal model that can export both OCEL 2.0 and OCED, and S to just track it.

*FlowMiner today.* Missing. Track the standard. No OCED export.

**L-21.** W. Gherissi, M. Acheli, J. El Haddad, D. Grigori. Predictive Process Monitoring Using Object-centric Graph Embeddings. ICSOC Workshops 2024; arXiv:2507.15411, 21 July 2025.

Link: <URL https://arxiv.org/abs/2507.15411>

A graph attention network encodes activities and their relations from an OCEL, and an LSTM models time, to predict the next activity and the time to the next event. It was evaluated on one real log and three synthetic logs with "competitive" results versus prior work, and no numbers appear in the abstract. I found no code link, so implementation is unknown. This is a second data point next to L-16 that OC prediction needs graph models, but the evidence is thin. Effort L.

*FlowMiner today.* Missing.


### 6.4 Predictive, prescriptive and explainable monitoring

**L-08.** I. Teinemaa, M. Dumas, M. La Rosa, F.M. Maggi. Outcome-Oriented Predictive Process Monitoring: Review and Benchmark. ACM TKDD 13(2), 2019, 1-57. DOI 10.1145/3301300.

Link: <URL https://api.crossref.org/works/10.1145/3301300>

The paper reviews outcome prediction approaches and benchmarks sequence encodings (aggregation, index-based, last-state) and classifiers (gradient boosting and random forest did best, from memory) on many real-life logs. It is the reference for choosing a baseline. I did not re-read the numbers. pm4py has no predictive module that I found in the algo directory listing, so the benchmark code is external (the authors' Nirdizati lineage). FlowMiner has outcome prediction already. Use the paper to justify a tabular GBM baseline and an evaluation protocol with temporal splits. Effort S.

*FlowMiner today.* Partly done. `services/predictive.py` has an outcome model (random forest) and a remaining-time model (gradient boosting). `/predict/outcome` and `/predict/remaining-time` have no UI (R-006).

**L-09.** N. Tax, I. Verenich, M. La Rosa, M. Dumas. Predictive Business Process Monitoring with LSTM Neural Networks. CAiSE 2017, LNCS, 477-492. DOI 10.1007/978-3-319-59536-8_30.

Link: <URL https://api.crossref.org/works?query.bibliographic=Predictive+business+process+monitoring+with+LSTM+neural+networks+Tax&rows=3>

The paper trains one LSTM to predict next activity, next timestamp, suffix and remaining time. From memory it used the Helpdesk and BPI 2012 logs and beat earlier baselines. Reimplementations exist outside pm4py. FlowMiner already covers next activity, suffix and remaining time, so the paper is background. The benchmark in L-08 shows gradient boosting is competitive, so do not add more neural code on its account. Effort S, citation only.

*FlowMiner today.* Done without an LSTM. Next-activity and suffix endpoints exist and have no UI (R-006).

**L-22.** Z. Dasht Bozorgi, I. Teinemaa, M. Dumas, M. La Rosa, A. Polyvyanyy. Prescriptive process monitoring based on causal effect estimation. Information Systems 116, 2023, 102198. DOI 10.1016/j.is.2023.102198.

Link: <URL https://minerva-access.unimelb.edu.au/server/api/core/bitstreams/410c86c3-85e2-44c4-a044-d79c9adf0330/content (accepted manuscript, May 2023 postprint; volume from Crossref)>

The method estimates the causal effect of an intervention (for example, a premium shipping service or a better loan offer) on each running case, then triggers the intervention by a policy that accounts for cost, so only cases with a positive net gain get treated. The abstract says it is evaluated on four real-life data sets, and a search summary says the earlier 2021 conference version used orthogonal random forests, which I did not verify. I did not find a pm4py module for it. Code availability is unknown. For FlowMiner this builds on the existing cases-at-risk output. Effort M, needing a treatment definition in the UI, an uplift estimator from a library such as EconML or CausalML, and honest warnings that the log must contain the treated and untreated cases.

*FlowMiner today.* Missing. Cases at risk, the counterfactual endpoint (hidden) and action rules exist. No treatment-effect estimation (R-015).

**L-23.** Z. Dasht Bozorgi, M. Dumas, M. La Rosa, A. Polyvyanyy, M. Shoush, I. Teinemaa. Learning When to Treat Business Processes: Prescriptive Process Monitoring with Causal Inference and Reinforcement Learning. CAiSE 2023; arXiv:2303.03572, 7 March 2023.

Link: <URL https://arxiv.org/abs/2303.03572>

The method decides not only whom to treat but when, by combining causal effect estimates with reinforcement learning, and it uses conformal prediction to separate confident cases from uncertain ones, which speeds up RL training. The evaluation uses two real-life data sets (unnamed on the page) and reports beating a state-of-the-art baseline, with no figures given in the abstract. The CAiSE venue comes from search results, not from the arXiv page. I found no implementation in pm4py. Effort L, because RL on logged data needs a simulator or off-policy estimates, and the risk of acting on weak causal assumptions is high. Treat as a research item behind L-22.

*FlowMiner today.* Missing. Not recommended (D-08).

**L-24.** W. Rizzi, M. Comuzzi, C. Di Francescomarino, C. Ghidini, S. Lee, F.M. Maggi, A. Nolte (and others). Explainable predictive process monitoring: a user evaluation. Process Science 1, article 3, 2 October 2024 (arXiv:2202.07760, February 2022).

Link: <URL https://link.springer.com/article/10.1007/s44311-024-00003-3>

It is a qualitative user study of LIME, SHAP and ICE plots as implemented in the Nirdizati tool. Plots were understandable and useful for decisions, but comprehension varied by plot type and by the user's PPM experience, and experts treated them more cautiously because the plots show correlation, not causation. Participants asked for interactive features and what-if analysis. The explainers are in Nirdizati, whose license and current state I did not check. FlowMiner already shows SHAP. The actionable items are a "what-if" panel and a plain-language caveat on every explanation. Effort S for the caveat, M for what-if (re-scoring a case with edited features).

*FlowMiner today.* Partly done. `GET /mining/predict/explain` returns SHAP values. No what-if re-scoring found.


### 6.5 Causal process mining

**L-25.** F. Fournier, L. Limonad, I. Skarbovsky, Y. David. The WHY in Business Processes: Discovery of Causal Execution Dependencies. KI - Kunstliche Intelligenz, 12 January 2025, DOI 10.1007/s13218-024-00883-4 (arXiv:2310.14975, v1 October 2023, v3 29 November 2024).

Link: <URL https://arxiv.org/abs/2310.14975>

The authors run a causal discovery algorithm (LiNGAM) on activity timing and compare the causal graph to the mined process model, flagging three patterns where the model's time-precedence edges contradict the causal graph. They demonstrate it on one synthetic and two open benchmark datasets with two open process mining algorithms and IBM Process Mining, and give no quantitative results in the abstract. LiNGAM already exists in FlowMiner, so this reuses it. I did not find a pm4py implementation. Effort S to M, mostly an overlay that marks model edges as "causal", "precedence only" or "reversed" on the DFG.

*FlowMiner today.* Partly done. `services/causal.py` runs LiNGAM and `CausalMapPage` shows the DAG. No overlay that compares the DAG with the mined model.


### 6.6 Stochastic conformance, conformance at scale and model repair

**L-26.** E. Goulart Rocha, S.J.J. Leemans, W.M.P. van der Aalst. Abstract-and-compare stochastic conformance checking. Process Science 2, article 13, published 11 June 2025. DOI 10.1007/s44311-025-00014-8.

Link: <URL https://link.springer.com/article/10.1007/s44311-025-00014-8>

The paper abstracts both log and model into expected subtrace frequencies (a stochastic Markovian abstraction, computable exactly for bounded, livelock-free stochastic labeled Petri nets) and compares them with existing measures, producing the m^k-EMSC and m^k-uEMSC measures. Experiments cover 20 real logs (BPI, Road Traffic Fines, Hospital Billing, Sepsis), 76 control-flow models and 190 stochastic models, and show better handling of partial mismatches. The authors also report that m^4-EMSC often runs out of memory and their Python m^4-uEMSC ran out of memory on 5 models, so scale is a limit. pm4py has algo/evaluation/earth_mover_distance and objects/stochastic_petri, which cover log-to-log EMD and CTMC analysis, but I did not find these specific measures, so I rate them absent. A search summary says the earlier ICPM 2024 version is "Stochastic Conformance Checking Based on Expected Subtrace Frequency", which I did not open. For FlowMiner, which has JSD and EMD already, effort M to add a k-gram based measure with k capped at 2 or 3 and an explicit memory guard.

*FlowMiner today.* Partly done. `services/conformance.py` has JSD and EMD. No subtrace-frequency measure (R-020).

**L-27.** P. Cry, A. Horvath, P. Ballarini, P. Le Gall. A framework for optimisation based stochastic process discovery. arXiv:2406.10817, 16 June 2024 (v3 2 July 2024).

Link: <URL https://arxiv.org/abs/2406.10817>

It takes a Petri net from any classical miner and fits transition weights by optimization so that the net's stochastic language matches the log, minimizing either KL divergence (maximum likelihood) or earth mover's distance. The abstract says experiments on popular real logs show better accuracy than alternatives, with no log names or numbers. I did not find code and pm4py has no stochastic discovery module in the directories I listed (only CTMC code under stochastic_petri). Effort M, because it needs a weighted-net data model, an exact-or-sampled language computation, and scipy-style optimization. It pairs naturally with L-26 to give FlowMiner a stochastic net it can score.

*FlowMiner today.* Missing (D-14).

**L-28.** P. Cry, P. Ballarini, A. Horvath, P. Le Gall. Statistical process discovery. arXiv:2504.21390, 30 April 2025.

Link: <URL https://arxiv.org/abs/2504.21390>

It replaces exact computation of the model's stochastic language with simulation-based Bayesian parameter inference and statistical model checking, so runtime can be traded for accuracy on larger models. Validation uses several popular real logs, unnamed, with no numbers in the abstract. Authors overlap with L-27, and I found no released code. Effort L. Skip until L-27 is built and shows a scale problem.

*FlowMiner today.* Missing (D-14).

**L-75.** Bogdanov, E., Cohen, I., Gal, A. "A Scalable and Near-Optimal Conformance Checking Approach for Long Traces." arXiv:2406.05439 (8 June 2024, no venue listed).

Link: <https://arxiv.org/abs/2406.05439>

For long traces, exact alignment search grows exponentially. The method slides a window over the trace, aligns each subtrace with the model in turn, and uses global trace and model structure to drop alignments that look good locally but are poor overall. The abstract says it usually finds optimal alignments and gives a complexity analysis, but the page names no datasets or numbers. I did not read the full text. No pm4py implementation known (pm4py has exact and approximate alignment variants but I did not check for this one). Effort M. FlowMiner has alignments, so this would be an optional "fast mode" for logs with long traces, built on its existing model-to-automaton step.

*FlowMiner today.* Missing. No windowed alignment found.

**L-76.** Bogdanov, E., Cohen, I., Gal, A. "Conformance Checking for Less: Efficient Conformance Checking for Long Event Sequences" (ConLES). arXiv:2505.21506 (submitted 9 March 2025 per the page, 17 pages, no venue listed).

Link: <https://arxiv.org/abs/2505.21506>

ConLES refines the sliding-window idea. Split a long trace into subtraces, keep the model state between windows, and prune with global structure. The abstract says it beats leading optimal and heuristic algorithms on long traces, usually finds optimal or near-optimal alignments, shrinks the search space a lot, and works with predefined or discovered models, evaluated "across multiple datasets" that the page does not name. No implementation known to me. Effort M. It is the better of the two Bogdanov papers to read first, since it is newer and covers discovered models. A second practical option, since the paper gives no code I could find, is to bound alignment cost by trace length and fall back to an approximate edit-distance score when traces exceed a cutoff.

*FlowMiner today.* Missing. Same as L-75.

**L-77.** Vinci, F., de Leoni, M. "Repairing Process Models Through Simulation and Explainable AI." BPM 2024, LNCS, pp. 129-145. DOI 10.1007/978-3-031-70396-6_8. Journal extension: Vinci, de Leoni. "Balancing fitness and precision in process model repair: framework formalization, assessment, and benefits for simulation." Process Science 2(1) (2025), article 3. DOI 10.1007/s44311-025-00007-7.

Link: <https://www.math.unipd.it/~deleoni/documenti/V_dL@BPM24.pdf (author copy of the BPM paper, read via pdftotext), https://api.crossref.org/works?query.bibliographic=Vinci+de+Leoni+Repairing+Process+Models+through+Simulation+and+Explainable+AI>

The framework simulates the current model to get a synthetic log, trains a classifier to tell real traces from simulated ones, and uses explainable-AI feature attributions to find what the model gets wrong, then repairs the model accordingly. It was evaluated on four processes (the text names BPIC12W, BPIC17W, Road Traffic Fines and Sepsis) over various models and compared with the state of the art, which tends to favor fitness over precision. The authors report it balances fitness and precision (harmonic mean) better. The extension is known to me only from titles and search snippets. No pm4py implementation known. Effort L. FlowMiner has SHAP and simulation, so the ingredients exist, but model repair also needs a Petri net or process tree edit step and validation of repaired nets. A smaller step is to show the discriminator's top SHAP features as "where the model and reality differ" without repairing anything.

*FlowMiner today.* Missing.


### 6.7 Streaming, online mining and concept drift

**L-13.** R.P.J.C. Bose, W.M.P. van der Aalst, I. Zliobaite, M. Pechenizkiy. Dealing With Concept Drifts in Process Mining. IEEE TNNLS 25(1), 2014, 154-171. DOI 10.1109/TNNLS.2013.2278313.

Link: <URL https://api.crossref.org/works?query.bibliographic=Dealing+with+concept+drift+in+process+mining+Bose&rows=3>

The paper defines drift detection and localization in event logs. It extracts features from relations such as follows and precedes and runs statistical tests over sliding windows, then characterizes the change. From memory it was checked on synthetic logs with known change points and one real log. pm4py has algo/concept_drift (a variants subfolder, and the PyPI page lists ADWIN-based drift under an extra). FlowMiner has drift detection. Effort S as citation, and L-30 is the newer comparison point.

*FlowMiner today.* Done in a different form. `services/drift.py` compares windowed Jensen-Shannon distance of transition distributions, not the feature tests in the paper.

**L-29.** C. Imenkamp, M. Kabierski, H. Reiter, M. Weidlich, W. Hasselbring, A. Koschmider. Determining Window Sizes using Species Estimation for Accurate Process Mining over Streams. arXiv:2510.22314, 25 October 2025.

Link: <URL https://arxiv.org/abs/2510.22314>

The authors choose the window size on the fly with estimators from biodiversity research that judge whether a sample covers the behavior seen so far, which lowers bias when behavior drifts. Evaluation uses "real-world data sets" (unnamed) and reports better accuracy and drift resistance than fixed windows, with no numbers in the abstract. The page links DOI 10.1007/978-3-031-94569-4_7, which may be a published version, but I did not open it. pm4py has a streaming package (algo, connectors, stream, and so on), but I do not know whether it has adaptive windows. Effort M. FlowMiner's live KPIs could use a coverage estimate such as Chao1 to size the window per process, and it is cheap to compute.

*FlowMiner today.* Hidden. `api/streaming.py` computes live KPIs and nothing in the frontend calls it. No adaptive window (R-011).

**L-30.** V. Gallego-Fontenla, P. Gamallo-Fernandez, J.C. Vidal, M. Lama. Gradual Drift Detection in Process Models Using Conformance Metrics. ACM Transactions on Knowledge Discovery from Data 19, 2025. DOI 10.1145/3716169.

Link: <URL https://api.crossref.org/works?query.bibliographic=Gradual+Drift+Detection+in+Process+Models+Using+Conformance+Metrics&rows=2 (metadata and abstract via Crossref; the ACM page returned 403)>

It detects drifts using conformance metrics over time and classifies each change as sudden or gradual, covering gradual drifts where two models overlap for a period. On 120 synthetic logs with varied change distributions it beat leading algorithms on detection and classification accuracy, delay and overlap of the change region, per the Crossref abstract. The evidence is synthetic only. I did not find an implementation, and pm4py's concept_drift module is a separate design. Effort M, since FlowMiner already has drift detection and conformance, and this adds a sudden-versus-gradual label and a changepoint view. Real-log validation is missing, so label the output as indicative.

*FlowMiner today.* Partly done. `drift.py` finds change points. It does not label sudden versus gradual (R-020).

**L-50.** Adams, J. N., van Zelst, S. J., Rose, T., van der Aalst, W. M. P. "Explainable concept drift in process mining." Information Systems 114 (2023), 102177. DOI 10.1016/j.is.2023.102177. Earlier preprint: arXiv:2105.13155.

Link: <https://api.semanticscholar.org/graph/v1/paper/DOI:10.1016/j.is.2023.102177>

The paper extracts time series of process measures from event data, runs drift detectors on each series, and tests pairs of drifts for correlation so that a drift can be linked to a likely cause. It explicitly supports object-centric event data with several case notions, non-linear relationships and any number of measures, which makes it the closest hit I found to "drift in OCEL". Evidence (abstract only) is a sensitivity study of the time-series construction, a scalability test of the cause-effect testing, and one case study that uncovers an explainable drift. There is no head-to-head accuracy comparison with other drift detectors in the abstract. The pm4py README lists a "drift" extra (river, ADWIN, hdbscan) but I did not find this framework in pm4py, and the authors' implementation location is unknown to me. Effort M. FlowMiner already has PELT-style drift, so the work is to build per-object-type and per-measure time series from OCEL, add a Granger-style test between series (statsmodels), and a view that shows which drift came first.

*FlowMiner today.* Partly done. `drift.py` has `_explain_changes`. No per-object-type or cross-measure causal drift (R-020).

**L-51.** Kraus, A., van der Aa, H. "Machine learning-based detection of concept drift in business processes." Process Science 2 (2025). DOI 10.1007/s44311-025-00012-w. Open PDF copy at https://madoc.bib.uni-mannheim.de/69763/1/s44311-025-00012-w.pdf (listed by search, not opened).

Link: <https://api.semanticscholar.org/graph/v1/paper/DOI:10.1007/s44311-025-00012-w>

CV4CDD-4D turns an event log into an image that shows process evolution over time and feeds it to a fine-tuned computer-vision detector. It finds sudden, gradual, incremental and recurring drifts, where most older methods cover only the first two. The model is trained on many synthetic logs with known drifts, produced by a drift-log generator. The abstract claims better accuracy and noise tolerance than existing techniques, but I did not open the full text, so datasets and numbers are unverified. I found no pm4py implementation. Effort L. It needs a labeled synthetic-drift training set, a GPU-trained image model and a model-serving path, which fits a self-hosted product poorly. A cheaper step is to borrow the four-way drift taxonomy and label FlowMiner's PELT output with it.

*FlowMiner today.* Missing (D-06).

**L-53.** Huete, J., Qahtan, A. A., Hassani, M. "PrefixCDD: Effective Online Concept Drift Detection over Event Streams using Prefix Trees." 2023 IEEE 47th Annual Computers, Software, and Applications Conference (COMPSAC), pp. 328-333. DOI 10.1109/COMPSAC57700.2023.00051.

Link: <https://api.semanticscholar.org/graph/v1/paper/DOI:10.1109/compsac57700.2023.00051>

This is an unsupervised online detector. It stores stream components in prefix trees, converts the discrete data to continuous values with PCA, and uses ADWIN to keep only recent information. It was tested on six artificial and three real-life datasets and, per the abstract, beats state-of-the-art techniques on detection quality, detection delay and run time. The ADWIN part is available through the river library, which pm4py lists as an optional "drift" dependency, but PrefixCDD itself I found nowhere. Effort M. FlowMiner would need a streaming ingestion hook (the connector layer already does incremental sync), a prefix-tree state per project, and a persisted drift-alert table. It suits live monitoring better than the current batch PELT run.

*FlowMiner today.* Missing. Streaming ingest exists (`api/streaming.py`). No online drift detection.


### 6.8 Simulation, queue mining and waiting time

**L-10.** M. Camargo, M. Dumas, O. Gonzalez-Rojas. Automated discovery of business process simulation models from event logs. Decision Support Systems 134, 2020, 113284. DOI 10.1016/j.dss.2020.113284.

Link: <URL https://api.crossref.org/works?query.bibliographic=Automated+discovery+of+business+process+simulation+models+from+event+logs+Camargo&rows=3>

This is the Simod method. It discovers a control-flow model, then fits arrival rates, task durations, resource pools, calendars and branching probabilities, and tunes hyperparameters by simulation-based search. From memory the paper compares against baselines on real logs using distances between simulated and real logs. Simod is open source (Apache-2.0, Python, Java dependency, per its GitHub page) and uses the Prosimos engine. FlowMiner has DES simulation, so the gap is automated parameter discovery. Calling Simod as a service is effort M. Re-implementing in-house is L.

*FlowMiner today.* Partly done. `GET /mining/simulate/des-params/{id}` mines arrival, duration, gateway and resource-pool parameters and an hourly arrival calendar. No simulation-based hyperparameter search (R-014).

**L-11.** D. Chapela-Campa, O. Lopez-Pintado, I. Suvorau, M. Dumas. SIMOD: Automated discovery of business process simulation models. SoftwareX 30, 2025, 102157. DOI 10.1016/j.softx.2025.102157.

Link: <URL https://api.crossref.org/works/10.1016/j.softx.2025.102157>

This is the software paper for the current Simod. I only saw Crossref metadata, no abstract. The GitHub page says it takes a CSV log, a config file and an optional BPMN model and outputs a model for Prosimos. The 2024 follow-up on extraneous activity delays (Information Systems 122, 102346) is relevant to FlowMiner's DES because it adds waiting-time effects that plain resource models miss, but I did not open it. Prosimos is on GitHub (Python 3.9+, license not shown on the page I saw). Integration effort M, mostly packaging a Java 1.8 dependency into the Docker image.

*FlowMiner today.* Not integrated. Simod and Prosimos are not in `backend/requirements.txt` (R-014).

**L-54.** Camargo, M., Baron, D., Dumas, M., Gonzalez-Rojas, O. "Learning business process simulation models: A hybrid process mining and deep learning approach." Information Systems 117 (2023), 102248. DOI 10.1016/j.is.2023.102248.

Link: <https://api.crossref.org/works/10.1016/j.is.2023.102248 (Crossref record, no abstract), plus precursor https://arxiv.org/abs/2103.11944>

I could not open the journal abstract (Elsevier blocks it and Semantic Scholar has none), so this paragraph relies on the CAiSE 2022 precursor on arXiv (Camargo, Dumas, Gonzalez-Rojas, "Learning Accurate Business Process Simulation Models from Event Logs via Automated Process Discovery and Deep Learning"). That version extracts a stochastic process model by automated discovery and combines it with a deep-learning model that generates timestamped events. The authors claim the hybrid matches the temporal accuracy of pure deep-learning generators and keeps part of the what-if ability of data-driven simulation. Dataset names and numbers were not on the page I read. The related tools are Simod (L-57) and DeepSimulator, both from the Tartu group. DeepSimulator code location is unknown to me. Effort L. It means training a neural timing model per log, which clashes with a lightweight self-hosted deploy. The cheaper path is Simod-style statistical timing.

*FlowMiner today.* Missing (R-014 prefers statistical timing).

**L-55.** Lopez-Pintado, O., Dumas, M. "Discovery and Simulation of Business Processes with Probabilistic Resource Availability Calendars." 2023 5th International Conference on Process Mining (ICPM), pp. 1-8. DOI 10.1109/ICPM60904.2023.10271965.

Link: <https://api.semanticscholar.org/graph/v1/paper/DOI:10.1109/icpm60904.2023.10271965>

Instead of a crisp calendar (resource on or off in a slot), each time slot gets an availability probability, for example a resource is free on Fridays 14:00-15:00 with probability 0.9. The paper gives an algorithm to discover these calendars from event logs. The abstract states that simulation models with the discovered calendars reproduce the temporal distribution of activity instances and cycle times more closely than crisp calendars. Datasets were not in the abstract. The Prosimos engine (GitHub, AutomatedProcessImprovement/Prosimos) supports resource pools with individual calendars and Simod's example config includes fuzzy calendars, so an open implementation exists. Effort M. FlowMiner's simpy simulator already has resource pools, so the work is a calendar-discovery step over event timestamps and a sampling rule in the simulator.

*FlowMiner today.* Missing. `des-params` returns an hourly arrival calendar only (R-014).

**L-56.** Lopez-Pintado, O., Dumas, M. "Business process simulation: Probabilistic modeling of intermittent resource availability and multitasking behavior." Information Systems 127 (2025), 102471. DOI 10.1016/j.is.2024.102471. Preprint arXiv:2410.16941.

Link: <https://arxiv.org/abs/2410.16941>

This journal extension adds probabilistic multitasking. Each multitasking level has a probability that depends on current workload, and the paper gives algorithms to discover both the calendars and the multitasking capacity from event logs. The arXiv abstract says models with both enhancements replicate activity and cycle-time distributions better than crisp calendars with monotasking. The abstract names no datasets and gives no numbers, and I did not read the full text. The Simod and Prosimos repositories are the likely implementation home, but I did not confirm that this exact multitasking algorithm is in a released version. Effort M to L. Multitasking needs the simulator to let one resource hold several active tasks and needs workload-conditioned sampling, a bigger change than the calendar step alone.

*FlowMiner today.* Missing (R-014).

**L-58.** Lashkevich, K., Milani, F., Chapela-Campa, D., Suvorau, I., Dumas, M. "Why Am I Waiting? Data-Driven Analysis of Waiting Times in Business Processes." CAiSE 2023, LNCS (Advanced Information Systems Engineering), pp. 174-190. DOI 10.1007/978-3-031-34560-9_11. Preprint arXiv:2212.01392. Journal extension: "Unveiling the causes of waiting time in business processes from event logs." Information Systems 126 (2024), 102434. DOI 10.1016/j.is.2024.102434.

Link: <https://arxiv.org/abs/2212.01392 , https://api.crossref.org/works/10.1007%2F978-3-031-34560-9_11>

The method splits the waiting time at each activity transition into direct causes (the thesis page lists batching, resource contention, prioritization, resource unavailability and extraneous delays) and measures each cause's effect on cycle time efficiency. The abstract reports an empirical evaluation and a demonstration on one real-life process, with no dataset names on the page I read. I did not open the Information Systems extension, so its added content is unverified. No pm4py implementation was found, and the group's open tooling is in the Tartu GitHub organization, which I did not search. Effort M. FlowMiner has queue mining, so the new part is attributing each wait to a cause using resource calendars and concurrent workload per resource, plus a waterfall chart per transition.

*FlowMiner today.* Partly done. `services/queue_mining.py` splits waiting time into resource contention (M/M/c clamp), inter-batch wait (heuristic) and a residual. No calendar-based unavailability, prioritization or extraneous-delay causes (R-010).

**L-59.** Bakullari, B., van der Aalst, W. M. P. "High-Level Event Mining: Overview and Future Work." arXiv:2405.14435, 23 May 2024 (technical report, no venue listed).

Link: <https://arxiv.org/abs/2405.14435>

This is an overview, not a new algorithm. It frames congestion as a system-wide phenomenon that spans many cases (like a traffic jam), and surveys how to detect such high-level events from ordinary event data. There are no experiments, so there is no evidence to cite beyond the survey of prior work. Search results (not opened) say it cites congestion-graph work for predicting time to next activity. No library implementation known to me. Effort S for a first step. FlowMiner could add a "congestion episode" view that flags time windows where many cases queue at the same segment, built on the queue-mining data it already computes. Treat the paper as framing, not as a method to port.

*FlowMiner today.* Missing. The queue data needed to build it exists.

**L-71.** Lashkevich, K., Milani, F., Avramenko, M., Dumas, M. "LLM-Assisted Optimization of Waiting Time in Business Processes: A Prompting Method." BPM 2024, LNCS, pp. 474-492. DOI 10.1007/978-3-031-70396-6_27.

Link: <https://api.crossref.org/works/10.1007%2F978-3-031-70396-6_27>

Process mining shows where and why cases wait but does not suggest redesigns. The paper compares a minimal zero-shot prompt with an enhanced prompt that includes descriptions of redesign patterns, both used to ask an LLM for redesign options. It was evaluated through semi-structured interviews and a survey of process analysts who rated relevance, usefulness and diversity. The enhanced prompt gave more relevant and actionable options, while the baseline gave higher-level advice better for managers. The sample size was not on the page I read. No open implementation known to me. Effort S. FlowMiner can pass the waiting-time breakdown (L-58) plus a short catalog of redesign patterns to its LLM chat and show the options as suggestions that can become tasks, which also fits the action-to-task loop already built.

*FlowMiner today.* Missing (R-010).


### 6.9 Privacy

**L-12.** F. Mannhardt, A. Koschmider, N. Baracaldo, M. Weidlich, J. Michael. Privacy-Preserving Process Mining: Differential Privacy for Event Logs. Business & Information Systems Engineering 61(5), 2019, 595-614. DOI 10.1007/s12599-019-00613-3.

Link: <URL https://api.crossref.org/works/10.1007/s12599-019-00613-3>

The paper argues that event logs leak personal data through timestamps, trace variants and resource names, and it applies differential privacy to release noisy directly-follows counts and variants. It also discusses utility loss for discovery. I did not re-read it. pm4py has algo/anonymization with a pripel module (PRIPEL, a different DP method) and trace_variant_query, so some of this exists in the library. FlowMiner has an anonymization config. The newer papers L-31 to L-33 are better implementation targets. Effort S as citation.

*FlowMiner today.* Partly done. `services/anonymizer.py` pseudonymises. `POST /scorecards/dp-benchmark` adds Laplace noise to cross-team KPIs. No differentially private event-log release (R-021).

**L-31.** G. Elkoumy, A. Pankova, M. Dumas. Differentially Private Release of Event Logs for Process Mining. arXiv:2201.03010, 9 January 2022 (v2 15 December 2022).

Link: <URL https://arxiv.org/abs/2201.03010>

The paper releases an event log by sampling cases and adding noise to timestamps so that an attacker's chance of singling out an individual stays under a threshold. It compares utility loss and run time with prior approaches on 14 real-life logs. The arXiv page gives no journal reference, and a search summary says it extends a 2021 conference paper (arXiv:2103.11739). It is older than the 2023 window but it is the base for L-32. I did not find code, and pm4py's anonymization folder holds pripel, a different method. Effort M for a "privacy-safe export" with epsilon and delta controls on FlowMiner's anonymization config.

*FlowMiner today.* Missing (R-021).

**L-32.** M. Schulze, Y. Zisgen, M. Kirschte, E. Mohammadi, A. Koschmider. Differentially Private Inductive Miner. arXiv:2407.04595, 5 July 2024 (v2 4 October 2024).

Link: <URL https://arxiv.org/abs/2407.04595>

DPIM learns the process tree under differential privacy by replacing the Inductive Miner's per-trace operations with operations on sets of traces, so the published model carries a formal guarantee and synthetic traces can be generated from it without further loss. It was evaluated on 14 real-world logs against standard IM using fitness, precision, simplicity and generalization, and the authors report only a small utility loss. The arXiv page links DOI 10.1109/ICPM63005.2024.10680684, which suggests an ICPM 2024 paper, but I did not open it. A search summary says code is public on GitHub, but the guessed repo URL returned 404, so the location is unverified. Effort M. FlowMiner could offer "private model release" for shared or SaaS-hosted logs, with epsilon as a parameter and a warning about utility loss on small logs.

*FlowMiner today.* Missing (R-021).

**L-33.** J. Lim, S.A. Fahrenkrog-Petersen, X. Lu, J. Mendling, M. Song. The Impact of Event Data Partitioning on Privacy-aware Process Discovery. arXiv:2507.06008, 8 July 2025.

Link: <URL https://arxiv.org/abs/2507.06008>

The pipeline splits a log into sub-logs using event abstraction, anonymizes each part, then runs discovery, to reduce utility loss on complex logs. It tests three real logs, two anonymization techniques and two discovery techniques (unnamed on the page). Partitioning improved discovery utility for directly-follows-based anonymization, and no quantitative result for other techniques appears on the page. I found no code. Effort M. FlowMiner could run it as a preprocessing option when anonymization is on, if it already has a hierarchy or abstraction step.

*FlowMiner today.* Missing.


### 6.10 LLMs, agents and process querying

**L-15.** A. Berti, H. Kourani, W.M.P. van der Aalst. PM-LLM-Benchmark: Evaluating Large Language Models on Process Mining Tasks. arXiv:2407.13244, 18 July 2024; LNBIP (Process Mining Workshops), 2025, 610-623.

Link: <URL https://arxiv.org/abs/2407.13244>

It is a benchmark of process mining prompts judged by another LLM, covering domain knowledge and implementation strategies. A search summary says bigger models score higher and models under about 8 GB of RAM struggle on complex tasks. I did not read the paper body. pm4py has an llm extra for LLM API querying (PyPI). The benchmark data are public per the abstract, though I did not find the repo URL. FlowMiner can reuse the prompts as a regression test for its chat and MCP server, and for the OpenRouter model choice. Effort S to M.

*FlowMiner today.* Not used. No benchmark prompts in the repo (R-018).

**L-65.** Rebmann, A., Schmidt, F. D., Glavas, G., van der Aa, H. "Evaluating the Ability of LLMs to Solve Semantics-Aware Process Mining Tasks." 2024 6th International Conference on Process Mining (ICPM), pp. 9-16, DOI 10.1109/ICPM63005.2024.10680677. Journal extension: "On the potential of large language models to solve semantics-aware process mining tasks." Process Science 2 (2025), DOI 10.1007/s44311-025-00019-3 (arXiv:2504.21074, 31 pages).

Link: <https://api.semanticscholar.org/graph/v1/paper/DOI:10.1109/icpm63005.2024.10680677 , https://arxiv.org/abs/2504.21074>

The paper tests LLMs on tasks that depend on what activity names mean, such as semantic anomaly detection and next-activity prediction, and releases benchmark datasets (three tasks in the ICPM paper, five in the extension). Findings are that LLMs fail hard tasks out of the box or with a few in-context examples, but fine-tuned LLMs perform strongly and consistently beat smaller encoder-based language models. Model names and numbers were not on the pages I read. No pm4py implementation known. Effort M. It supports a "semantic anomaly" check in the data-quality report that flags unlikely activity orderings, but fine-tuning is out of reach for most self-hosted users, so the realistic version is few-shot with a frontier model plus a threshold on cost.

*FlowMiner today.* Missing (R-018).

**L-66.** Kourani, H., Berti, A., Schuster, D., van der Aalst, W. M. P. "ProMoAI: Process Modeling with Generative AI." Proceedings of IJCAI 2024, pp. 8708-8712. DOI 10.24963/ijcai.2024/1014. arXiv:2403.04327.

Link: <https://arxiv.org/abs/2403.04327 , https://api.crossref.org/works/10.24963/ijcai.2024/1014>

An LLM is prompted to write Python code that calls a fixed set of POWL (Partially Ordered Workflow Language) construction functions, with error handling and a loop that lets users give feedback to refine the model. Models can be exported to BPMN or Petri nets. The paper is a tool demonstration, and the abstract carries no quantitative evaluation. A companion paper by the same group (search result, not opened) reports a benchmark on business process modeling. ProMoAI and POWL support exist in pm4py (the POWL object), but I did not verify the exact module path. Effort S to M, since FlowMiner already has text-to-BPMN. The useful idea is generating constrained code over a safe API rather than raw BPMN XML, which gives validity by construction, and a refine-by-feedback loop.

*FlowMiner today.* Partly done. `POST /ai/text-to-bpmn` exists. Whether it constrains the model through a safe construction API was not checked.

**L-67.** Berti, A., Schuster, D., van der Aalst, W. M. P. "Abstractions, Scenarios, and Prompt Definitions for Process Mining with LLMs: A Case Study." arXiv:2307.02194 (5 July 2023, revised 14 July 2023). Published venue not verified (arXiv page lists no journal reference).

Link: <https://arxiv.org/abs/2307.02194>

Because a log is too big for a prompt, the paper converts standard process mining artifacts into text abstractions (directly-follows graph, variants, and others) and defines prompt strategies for natural-language process querying. The evidence is a case study on public event logs in which the authors formulate prompts for several abstraction and question pairs and judge answer quality, with no metrics in the abstract. The abstractions are implemented in pm4py, and the pm4py/llm.py file I opened exposes abstract_dfg, abstract_variants, abstract_ocel, abstract_ocel_ocdfg, abstract_petri_net, abstract_declare, abstract_log_skeleton, nlp_to_log_query, nlp_to_log_filter and explain_visualization. Effort S. FlowMiner's chat tools likely already cover this ground, so the useful check is whether its prompts include a variants abstraction and a temporal profile abstraction, and whether generated SQL is validated read-only like pm4py's __validate_safe_select_query.

*FlowMiner today.* Partly done. Chat tools pass summaries to the model. Coverage of variant and temporal-profile abstractions was not checked (Track 4).

**L-68.** Berti, A., Maatallah, M., Jessen, U., Sroka, M., Ghannouchi, S. A. "Re-Thinking Process Mining in the AI-Based Agents Era." arXiv:2408.07720 (14 August 2024).

Link: <https://arxiv.org/abs/2408.07720>

The paper argues that an LLM should not interpret a text dump or write free-form code alone. It proposes AI-Based Agents Workflows (AgWf) that split a process mining task into smaller steps and mix deterministic tools with LLM judgment. The authors survey AgWf implementations and show process mining examples with the CrewAI framework. It is a position paper with no empirical evaluation reported in the abstract. No library implements AgWf for process mining that I could find. Effort M. FlowMiner's chat tools and MCP server are already deterministic tools called by an LLM, so this paper is mostly a design reference. A concrete step is a fixed multi-step "root cause" workflow (filter, discover, compare, explain) rather than one free-form agent loop.

*FlowMiner today.* Reference for R-008 and Track 4.

**L-69.** Antonov, A., Kourani, H., Berti, A., Park, G., van der Aalst, W. M. P. "PMAx: An Agentic Framework for AI-Driven Process Mining." arXiv:2603.15351 (16 March 2026). Submitted to EMMSAD 2026 (tool demonstration track), under review at the time of the arXiv page; a related DOI points to a Springer proceedings version I did not open.

Link: <https://arxiv.org/abs/2603.15351>

An Engineer agent reads only the event-log metadata and writes local scripts that call established process mining algorithms, so numbers come from code and not from the LLM. An Analyst agent then interprets the outputs and writes a report. The stated reasons are that LLMs hallucinate metrics and that sending raw logs to a hosted API raises privacy concerns, which matches the self-hosted pitch. The page shows no quantitative evaluation. Code availability is unknown to me. Effort M. FlowMiner already runs analyses on the server, so it can copy the split of metadata-only prompts, sandboxed script execution (the SQL sandbox is the same idea) and report assembly. It is a 2026 preprint, so treat the design as unproven.

*FlowMiner today.* Reference. The SQL sandbox (`POST /analytics/sql-sandbox`) follows the same idea (R-008).

**L-70.** Fournier, F., Limonad, L., David, Y. "Agentic AI Process Observability: Discovering Behavioral Variability." arXiv:2505.20127 (26 May 2025, revised 3 July 2025). PMAI 2025 workshop, CEUR Vol. 4087.

Link: <https://arxiv.org/abs/2505.20127>

This is the "process mining for AI agents" direction. It applies process discovery and causal discovery to the execution trajectories of LLM agents to show behavioral variability, and uses LLM-based static analysis to tell intended variability from unintended. The abstract describes the approach and argues for its value, with no benchmark or numbers reported. No library packages this. Effort M. FlowMiner could ingest agent traces (for example OpenTelemetry spans or LangGraph logs) as an event source, then reuse its DFG, variants and LiNGAM views on them. The product question is whether users want it, since it points FlowMiner at an AI-observability market.

*FlowMiner today.* Partly done. `GET /analytics/agent-mining/{id}` classifies bot versus human resources. No agent-trace ingestion (R-016).

**L-72.** Yamate, B. Y., Neubauer, T. R., Fantinato, M., Peres, S. M. "Text-to-SQL Oriented to the Process Mining Domain: A PT-EN Dataset for Query Translation." arXiv:2509.09684 (submitted 18 August 2025, 33 pages, no venue listed).

Link: <https://arxiv.org/abs/2509.09684>

The authors release text-2-SQL-4-PM, a bilingual (Portuguese and English) benchmark with 1,655 natural-language utterances (including human paraphrases), 205 SQL statements and ten qualifiers, curated by experts. They note that an event log loads into a single non-normalized table and that process mining vocabulary is specialized, which hurts general text-to-SQL models. A GPT-3.5 Turbo baseline is reported only as proof that the dataset is usable, with no metrics on the page. The pm4py llm module has nlp_to_log_query, which asks an LLM for SQL and runs it on DuckDB after a read-only SELECT check, so an open implementation of the task exists, though not of this dataset. Effort S. FlowMiner's SQL sandbox plus LLM chat can use this dataset (translating or filtering the English half) as a test set for its query generation, and the single-table schema hints are useful for the prompt.

*FlowMiner today.* Partly done. The SQL sandbox exists. Text-to-SQL accuracy is for Track 4 (R-018).

**L-73.** Casciani, A., Bernardi, M. L., Cimitile, M., Marrella, A. "Enabling natural language analysis for object-centric event logs." Process Science 3 (2026). DOI 10.1007/s44311-026-00037-9.

Link: <https://api.semanticscholar.org/graph/v1/paper/DOI:10.1007/s44311-026-00037-9>

The authors build a conversational framework for OCEL 2.0 logs that uses an LLM with retrieval-augmented generation, so users ask questions in natural language and skip SQL. They also release a benchmark dataset derived from a SAP Procure-to-Pay log. The abstract reports that the framework makes OCEL 2.0 analysis more accessible and gives accurate and faithful responses, with no numbers given and no full text read. Code availability is unknown to me. pm4py offers abstract_ocel for LLM prompts but not this RAG pipeline. Effort M. FlowMiner supports OCEL 2.0 mining and has LLM chat, so the missing part is retrieval over OCEL structure (object types, relations, attribute values) before generating a query, plus a faithfulness check that shows the generated query beside the answer.

*FlowMiner today.* Missing. None of the 7 chat tools touches OCEL (R-018).

**L-74.** Kusters, A., van der Aalst, W. M. P. "OCPQ: Object-Centric Process Querying and Constraints." Research Challenges in Information Science (RCIS 2025), Lecture Notes in Business Information Processing, pp. 383-400. DOI 10.1007/978-3-031-92474-3_23. Preprint arXiv:2506.11541 (13 June 2025).

Link: <https://arxiv.org/abs/2506.11541>

OCPQ is a nested, visual query approach for object-centric event data that also does constraint checking and filtering. Per the abstract, on one real-life dataset it handles queries earlier work cannot express and runs significantly faster than SQLite and Neo4j and comparably to DuckDB. Search results (not opened) say it is a Rust backend with a web editor, reads OCEL 2.0 in JSON, XML and SQLite, and the code is at github.com/aarkue/ocpq. Effort M to L. FlowMiner's SQL sandbox covers SQL over flat tables. An OCEL-aware query builder needs a visual or JSON query model, a translator to SQL on the OCEL tables (DuckDB would do) and result views. The existing filter DSL could be extended before building a new editor.

*FlowMiner today.* Missing (D-09).


### 6.11 Task mining

**L-78.** de Leoni, M., Khan, F. A., Agostinelli, S. "Accurate and Noise-Tolerant Extraction of Routine Logs in Robotic Process Automation (Extended Version)." arXiv:2510.08118 (submitted 9 October 2025, revised 11 October 2025, 16 pages).

Link: <https://arxiv.org/abs/2510.08118>

Robotic process mining finds routines that people perform through user interfaces so they can be automated. Earlier methods extract the set of actions but not logs suitable for routine-model discovery, and they were not tested with noise. This paper proposes a clustering-based extraction of routine logs from unsegmented UI logs. It is tested on nine UI logs from the literature with varying injected noise, against adapted existing techniques, and the authors report more accurate routine logs than the state of the art, especially with noise. No library implements it that I found, though the pm4py README lists a "windows" extra with desktop capture, and search results mention SmartRPA (SoftwareX 2025) as the group's tool, which I could not open (403). Effort L. A UI-log capture agent, a segmentation step and a routine-to-bot export are all outside FlowMiner's current scope. I would not build it unless task mining is a stated product goal.

*FlowMiner today.* Missing (D-04). `tools/capture_agent` is a window-title prototype.

## 7. Other sources: community, pm4py, reviews

### 7.1 pm4py issues and roadmap (GitHub API, 2026-12-15)

- The repository moved to `github.com/process-intelligence-solutions/pm4py` (1,101 stars, 355 forks, AGPL-3.0, last push 2026-12-14). GitHub Discussions are off. There is one open issue, filed 2026-12-14 (#580, Declare discovery from a DataFrame with a non-default timestamp column). No upvoted feature requests exist because reactions are zero everywhere.
- PyPI is at 2.7.23.17 (2026-12-14), with 17 patch builds since 2.7.23 on 2026-06-29. The CHANGELOG and the GitHub Releases pages stop at 2.7.22, so the last nine months of builds have no written notes. FlowMiner pins `pm4py==2.7.22.4` (`backend/requirements.txt:34`).
- No pm4py 3.0 plan or roadmap statement was found.
- Recent closed issues show the kind of defect to expect from the upstream. #570 `check_is_sound` returns True for an unsound WF-net. #573 and #443 Inductive Miner (IMf) results vary between runs. #578 `read_bpmn()` crashes on associations to data stores. #577 `convert_to_petri_net()` drops a parallel join after a catch event. #566 XES with nested list attributes fails to import.
- **#579 (CWE-95).** Code execution through `eval()` of data Petri net guards in PNML files, filed 2026-12-12 and closed 2026-12-14. The reporter lists 2.7.23.16 and earlier as affected. Whether 2.7.23.17 contains the fix is unverified. A search of `backend/app` finds no `read_pnml` call today, so FlowMiner is not exposed now. R-009 would add that exposure, so parse imports in a restricted way or upgrade first.
- What pm4py implements, from its CHANGELOG and directory listing. OCEL 2.0 import and export, object-centric Petri nets (2.7.20), object-centric conformance (2.7.20), POWL, log skeleton, temporal profile, Declare discovery, streaming conformance on DECLARE models (2.7.15), Monte Carlo simulation, decision mining, Bose concept drift, Polars support, an `llm` module (`abstract_dfg`, `abstract_variants`, `abstract_ocel`, `nlp_to_log_query`). Not found: DCR graphs, Simod-style simulation discovery, stochastic conformance beyond log-to-log earth mover's distance, prescriptive monitoring.
- Third party. A community `pm4py-mcp` 0.2.0 exists on PyPI (36 tools per a search snippet, page failed to load). RWTH's Ebi (MIT and GPL) provides exact stochastic process mining and has a pm4py integration.

### 7.2 Community and review themes

These come from the PeerSpot and AWS Marketplace reviews cited in the sources file, the IBM and SAP posts, and academic studies. No Reddit or LinkedIn voices.

1. **Event-log preparation is the cost.** The 2025 ACM Computing Surveys review (Pradhan, Jans, Martin, snippet) puts pre-analysis above 80% of project effort. A SAP Community post says 84% of respondents pull logs from several tables and 78% hit data-quality problems. IBM's 2.2.1 release answers this with auto field typing and join detection.
2. **Object-centric adoption is held back by the data model.** An ECIS 2026 interview study of 13 experts and the OC systematic review (arXiv 2311.08795, L-18) both name extraction from ERP and CRM systems. One Celonis reviewer in Dec 2026: "The ocpm can be hard to set up sometimes." FlowMiner's multi-table builder is aimed at this (done).
3. **Cost and price opacity** top the complaints for Celonis, Signavio and UiPath. IBM and Microsoft publish prices, and that is a point in their favour.
4. **Learning curve of the query layer.** Celonis PQL, UiPath dbt and SQL, QPR's expression language.
5. **Tools that stop at discovery** (Disco). Vendors answer with root cause, prediction, simulation and action triggers.
6. **AI arrives as an assistant plus an MCP endpoint**, not as a new mining method. pm4py's own authors flag hallucination and privacy risks in the `pm4py.llm` paper (arXiv 2404.06035).
7. **Self-host and residency.** Reviewers of Celonis ask for sovereignty over their data. Celonis answered with an unscheduled "Sovereign" option. IBM, UiPath, QPR and mpmX already self-host.
8. **Open-source ergonomics.** Single-threaded algorithms, in-memory loading, slow XES parsing (academic performance papers), and an AGPL licence that gates closed-source embedding.

## 8. Ranked opportunities

Scoring. **Impact**: critical, high, medium, low, judged by how much it changes evaluation outcomes or removes a risk. **Effort**: S under one week, M one to four weeks, L over a month, XL needs new infrastructure. **Sets us apart**: high means no competitor in the matrix offers it open and self-hosted. **Evidence**: strong means two or more independent sources or a reproduced check, moderate means one good source, weak means inference. Effort is directional. Nothing here has been prototyped.

| Id | Opportunity | Impact | Effort | Sets us apart | Evidence | Status |
|---|---|---|---|---|---|---|
| R-001 | Resolve the pm4py AGPL exposure | critical | M to XL | high | strong | missing |
| R-002 | Data-quality report in the first-run path, plus Suriadi-pattern checks | high | S to M | medium | strong | hidden |
| R-003 | Fix OPerA 501 and digital-twin 500, label degraded modes | medium | S | low | strong | broken |
| R-004 | MFA, password reset and teams UI | high | S to M | low | strong | hidden |
| R-005 | Close the cheap open items from June | medium | S | medium | strong | missing |
| R-006 | Surface analyses that have a backend and no page | high | M | medium | strong | hidden |
| R-007 | Goal-first chooser | high | M | high | moderate | missing |
| R-008 | Widen chat and MCP tools, add remote MCP | high | M | medium | strong | partial |
| R-009 | BPMN and PNML import for conformance | high | S to M | low | strong | missing |
| R-010 | Waiting-time cause attribution | high | M | high | moderate | partial |
| R-011 | Live Ops page on the existing stream | medium | M | medium | moderate | hidden |
| R-012 | OCEL completeness: export, OC conformance, OC variants, OC data quality | high | M to L | medium | strong | missing |
| R-013 | OPerA metrics without `ocpa` | medium | L | medium | moderate | broken |
| R-014 | Simulation upgrades (probabilistic calendars, Monte Carlo UI) | medium | M | medium | moderate | partial |
| R-015 | Prescriptive step: counterfactuals first, uplift later | medium | M then L | high | moderate | hidden |
| R-016 | Observe AI agents: agent-trace ingestion | medium | S then M | high | moderate | partial |
| R-017 | Event abstraction and case-repair assistants | medium | M | medium | weak | missing |
| R-018 | LLM regression suites and OCEL natural-language analysis | medium | S to M | medium | moderate | missing |
| R-019 | Business-calendar net time (after a legal check) | medium | M | low | moderate | missing |
| R-020 | Stochastic conformance and drift taxonomy upgrades | low | M | medium | moderate | partial |
| R-021 | Differentially private log release | low | M | high | weak | missing |

### R-001 Resolve the pm4py AGPL exposure

- **What and where.** PyPI lists pm4py 2.7.22.4 (the pinned version) as "AGPL 3.0" and 2.7.23.17 as `AGPL-3.0-or-later`. The pm4py repository `LICENSE` is the GNU Affero General Public License v3. FlowMiner imports pm4py in 29 backend files (58 import lines) and ships it in the Docker image. `LICENSE` in this repo is MIT. `docs/why-flowminer.md:44-60` and `README.md:4` sell "no AGPL trap" and say the pm4py dependency "remains under its own terms".
- **Why it matters.** The AGPL's network clause (section 13) covers modified versions of the program. Whether an MIT application that imports pm4py in-process and is offered as a service (managed hosting is a stated commercial offer in `SUPPORT.md`) counts as a work based on pm4py is the legal question, and the repo's own text describes exactly that risk for others. I am not a lawyer and this is not legal advice. The point is that the repo has no written analysis, and the sovereignty pitch depends on the answer.
- **Options.** (a) Ask counsel and record the answer in `docs/`. (b) Buy a pm4py commercial licence (offered by quote by Process Intelligence Solutions GmbH). (c) Relicense the combined work as AGPL-3.0 and drop the "no AGPL" copy. (d) Reduce the dependency. `rust_accel` already reimplements DFG (about 400x) and Inductive (about 95x, byte-identical to pm4py) per the June report. Much of the rest still comes from pm4py (I did not map which functions). (e) Run pm4py as a separate process behind a narrow interface, which counsel may or may not accept.
- **Effort.** M for (a) to (c). L to XL for (d), which is a long migration.
- **Evidence.** PyPI JSON for 2.7.22.4 and 2.7.23.17, the repository LICENSE file, `backend/requirements.txt:34`, `docs/why-flowminer.md:44-60`. The pm4py maintainers state community AGPL plus commercial licence on their site.

### R-002 Data-quality report in the first-run path

- **Gap.** `DataQualityCard` renders in ProcessView and Upload only. The standard CSV path lands on Mission Control. `GET /mining/quality/{id}` works (score 85 and several issues on sepsis).
- **Build.** A dismissible banner on Mission Control when severity is high, with a link to the timestamp repair tool (S). Then detectors for the Suriadi patterns the report lacks (L-02: 11 patterns, such as elusive cases, form-based events, polluted labels, inadvertent time travel). Today `data_quality.py` covers missing values, duplicates, timestamps and outliers (M).
- **Evidence.** 80% of project effort goes to log preparation and 78% of practitioners hit quality problems (SAP Community post, ACM Computing Surveys snippet). IBM's own complaint list starts with dependence on clean data. June audit G2 and Fable rank 4.

### R-003 Fix two broken endpoints and label degraded modes

- **OPerA.** Returns 501 on every default install. Options. Make R-013. Until then, hide the OC "performance" entry points in the UI, or show "needs ocpa, not installed" in the OCPM page instead of a failing call (S).
- **Digital twin.** One-line fix of the unbound `sorted_df` (S). This track owns only the two research files, so it adds no test. Track 1 or 7 should add one with the fix.
- **Degraded modes.** `causal.py:81-106` falls back to a Pearson graph when `lingam` is missing and the response still reads as a causal DAG. Return a `degraded: true` flag and label it in the UI (S). Fable audit rank 6.

### R-004 MFA, password reset and teams UI

- **Gap.** The API has MFA enrol, verify and disable, forgot and reset password, email verification and team CRUD. `frontend/src` has no caller for any of them. A self-hosted admin who forgets a password needs a database edit. A buyer who asks about MFA in a security review gets a "yes, via API".
- **Build.** Three small pages: Settings > Security (TOTP enrol with QR, disable), Login > "Forgot password" and `/reset-password`, Admin > Teams. The reset flow needs SMTP. The alert notifier already sends email (`services/infra/notifier.py`).
- **Evidence.** Reproduced by grep (0 hits for `mfa`, `forgot`, `totp`, `teams/`). Routes exist in `api/auth.py` and `api/teams.py`.

### R-005 Close the cheap open items from June

Each is under a week and was recommended in June and not done.

- Replace the three `<you>` clone URLs (`README.md:83`, `CONTRIBUTING.md:24`, `docs/why-flowminer.md:169`).
- Publish support tiers and price ranges in `SUPPORT.md`. IBM ($4,250 and $2,885 per month) and Microsoft ($5,000 per tenant per month) publish prices, and Celonis reviewers complain about opacity.
- Competitor migration importer: detect Disco and Apromore XES and CSV export shapes and pre-fill the mapping. Disco 5.0 (4 Dec 2026) and Apromore's archive keep this evergreen, though Fable asked to temper the urgency.
- Remove or implement the "@mentions supported" placeholder (`CommentThread.tsx:123`).
- Connector test with unsaved config (`POST /connectors/test-config`).
- Refresh the comparison in `docs/why-flowminer.md:27-38`. It lists Celonis as "No (cloud-only)" (Celonis announced Sovereign on 2 Dec 2026, no date), Apromore CE as "Yes" (archived 29 Aug 2025), Celonis connectors as "150+" (community and docs evidence says 60 to 100+), and leaves out IBM, UiPath, QPR and mpmX, which self-host today. "Simod-style" simulation is generous, since FlowMiner mines parameters but runs no simulation-based search. The true claim is "free, MIT-licensed, the whole product self-hosted". Also soften the "first open-source process-mining MCP server" line in `docs/roadmap/ai-phases.md:77,121`, since a community `pm4py-mcp` exists.

### R-006 Surface analyses that have a backend and no page

The list is in 5.2. Group them into Analysis Hub views, each a small page on an existing endpoint.

1. Predictions: next activity, suffix, remaining time, outcome (four endpoints, one "Predict" view next to Cases at Risk).
2. What-if: counterfactual and Monte Carlo (next to Simulation).
3. Properties: LTL check (next to DECLARE).
4. People: staff assignment (next to Org Roles).
5. Clustering: DBSCAN beside the existing clustering view.
6. Case tags and XES export as buttons on existing screens.

Impact is high because June showed that findability, not capability, loses evaluations. Effort M in total. Do not market any of these until someone reads the model code (June caveat).

### R-007 Goal-first chooser

- **Gap.** The analyses catalog is browse-first. Fable rank 8 added the verified finding that question formulation is the hardest step (89% of practitioners affected, lowest solvability at 54%). No code for a goal chooser exists.
- **Build.** After the first map load, show 4 to 6 goal cards ("Why are cases slow?", "Where is rework?", "Are we compliant?", "What will breach SLA?") that open a curated set of analyses with the metric to watch. Reuse `analysisHints` and the palette groups.
- **Why it sets us apart.** IBM sells "guided workflows" and a Process Advisor. Celonis sells Apollo. An open, self-hosted, no-LLM-needed version is rare.

### R-008 Widen chat and MCP tools, add remote MCP

- **Gap.** Chat has 7 tools. The MCP server has 12 (read-only: `list_event_logs`, `get_log_summary`, `get_kpis`, `get_bottlenecks`, `get_variants`, `get_rework`, `get_conformance`, `get_dfg`, `get_insights`, `list_dashboards`, `get_dashboard`, `ask_natural_language`). Neither exposes predictions, simulation, SNA, OCEL, slowest cases or SLA risk. The MCP server is stdio only.
- **Competitors.** Celonis (Process Intelligence MCP server), QPR (MCP prompts and resources, OAuth refresh tokens, 2026.5), Pega (MCP service), UiPath (coding-agent skill), IBM (Process Advisor in natural language).
- **Build.** Add `show_slowest_cases`, `predict_sla_risk`, `show_sna`, `simulate_what_if`, an OCEL summary tool, and the same tools on MCP. Add a streamable-HTTP transport with API-key auth (the API key table exists). Track 4 owns quality scoring of the existing tools. Effort M. L-68 and L-69 give design patterns (fixed multi-step workflows, metadata-only prompts, sandboxed scripts).
- **Caution.** Soften "first open-source process-mining MCP server".

### R-009 BPMN and PNML import for conformance

- **Gap.** Conformance takes a JSON reference model (`reference_model` query parameter on `GET /mining/conformance/{id}`). `SideBySideConformance.tsx` says there is no BPMN upload. UiPath added BPMN import fixes in 2026 (inclusive OR gateways), QPR ships a BPMN 2.0 editor with conformance to designed models, and Gartner's new scope includes modeling.
- **Build.** Upload a `.bpmn`, `.pnml` or `.ptml` file, convert with pm4py (`read_bpmn`, `read_pnml`), store it as the log's reference model, show it in the existing BPMN viewer. Effort S to M.
- **Risks.** pm4py issue #578 (`read_bpmn` crash on data-store associations) and #579 (`eval()` in PNML data guards, CWE-95). Parse inside a worker with a size limit, strip data guards, and upgrade pm4py past the fix after checking 2.7.23.17. Hand the security side to Track 6.

### R-010 Waiting-time cause attribution

- **Today.** `queue_mining.py` splits waiting into resource contention (M/M/c clamp), inter-batch wait (heuristic) and a residual called external dependency. The residual is the biggest bucket on most logs, and it is a guess.
- **Build.** Use the method in L-58 (Lashkevich et al., CAiSE 2023 and Information Systems 2024) to attribute each wait to batching, resource contention, prioritization, resource unavailability (calendars discovered from timestamps) and extraneous delays. Add an LLM step that proposes redesign options from a pattern catalog (L-71) and turns accepted options into tasks through the existing action-to-task loop. Effort M.
- **Why it sets us apart.** IBM 2.1 explains queues only inside simulation results. Others show bottlenecks without causes. L-71 reports that analysts rated prompts with redesign patterns more actionable (interviews and a survey, small sample).

### R-011 Live Ops page on the existing stream

`GET /streaming/live-kpis/{id}` returns zeros until events are posted to `POST /streaming/ingest/{id}` (probed: `total_events 0`). No page calls either. Build a "Live" tab that opens the stream, shows events per minute and active cases, and runs alert rules on ingest. L-29 gives a cheap adaptive window (species estimator). Effort M. IBM lists data streaming. Disco and Microsoft have none. June audit G10 and Fable rank 13.

### R-012 OCEL completeness

- **Missing.** OCEL 2.0 export (JSON, XML, SQLite). Object-centric conformance overlay and graph-based OC variants (items 2 and 3 in `docs/roadmap/ocel-tools.md`). Object-centric data-quality checks (L-60: eight patterns). pm4py implements OC conformance since 2.7.20 (CHANGELOG), so conformance is mostly plumbing. L-17 shows the known limit (identifiers and synchronization).
- **Why now.** Microsoft and Signavio went GA on object-centric mining in 2026. Parity is the minimum, and FlowMiner already has OC-DFG, OC Petri net and state-aware views. The June anti-list (`docs/roadmap/ocel-tools.md`, "anti-list") remains the right guardrail against marketing flattened analyses as OCPM.
- **Effort.** Export S. Conformance overlay M. Variants L.

### R-013 OPerA without `ocpa`

`ocpa` hard-pins an old pm4py, so it cannot share an environment with pm4py 2.7.x. Implement the four OPerA metrics (flow, synchronization, pooling, lagging time) on the OC Petri net FlowMiner already discovers. The OPerA paper's definitions are public. Celonis ships an OC Performance Spectrum and OC Performance app (Celosphere 2025). Effort L. Until then, R-003 hides the dead entry point.

### R-014 Simulation upgrades

`GET /simulate/des-params/{id}` mines arrival, duration, gateway and resource-pool parameters and an hourly arrival calendar. Add probabilistic availability calendars (L-55) and multitasking (L-56), or call Simod (Apache-2.0, Python 3.11 plus Java 1.8, Prosimos engine) from a worker (L-11). Expose Monte Carlo in the UI. UiPath simulation went GA in December 2026, Signavio's in mid-2026, and Celonis announced Process Simulation. Effort M.

### R-015 Prescriptive step

First surface the existing counterfactual search (R-006). Later, add treatment-effect estimation per case (L-22, four real-life datasets, Information Systems 2023) using EconML or CausalML, with an explicit confounding warning. IBM and Apromore claim prescriptive features, and no open tool offers them. L-23 (reinforcement learning) is not recommended (D-08).

### R-016 Observe AI agents

Gartner's guidance (via ARIS) and QPR's "AI Agent Mining" claim point at observing agent trajectories. L-70 applies discovery and causal discovery to LLM agent traces. Cheap test first. A log-builder recipe that maps OpenTelemetry GenAI spans or LangGraph logs to an event log (S), plus a sample. Then, if people use it, add an agent-variability view (M). Demand is unproven. Skip it if the recipe gets no use.

### R-017 Event abstraction and case-repair assistants

An LLM prompt that proposes high-level activity labels from raw event labels, with a preview and accept step (L-63, one IoT case study at 90% average accuracy). Rule-based recovery of missing case ids by time window and shared attributes (L-61 describes the hard version). Evidence is weak outside the one case study, so ship it behind a review step.

### R-018 LLM regression suites and OCEL natural-language analysis

Use PM-LLM-Benchmark (L-15), the semantic task set (L-65) and the text-to-SQL process-mining dataset (L-72, 1,655 utterances, 205 SQL statements) as regression tests for chat and MCP and for the OpenRouter model choice. Add retrieval over OCEL structure before query generation (L-73) so chat can answer object-centric questions. Effort S for the suites, M for OCEL chat. Coordinate with Track 4.

### R-019 Business-calendar net time

Disco has bank holidays (TimeWarp), and pm4py has a `calendars` extra. Celonis holds a patent on computing net throughput time between events that excludes nights and weekends (EP 3 139 274 B1) and won an injunction against a Signavio feature in Munich on 24 Sept 2026. Get a patent opinion before building, because an SLA or cycle-time calculation that skips off hours is the claimed method. If cleared, add a per-project working calendar and use it in SLA, bottleneck and queue views. Effort M.

### R-020 Stochastic conformance and drift upgrades

`conformance.py` has JSD and EMD. Add the subtrace-frequency measures (L-26, 20 real logs, with a memory guard because the authors report out-of-memory failures). Label drift as sudden, gradual, incremental or recurring (L-30, L-51 taxonomy) instead of running a new detector. Drift on object-centric logs has one supporting paper (L-50, with no head-to-head accuracy numbers). Effort M, low urgency, because FlowMiner is already ahead of most competitors here and no review mentions it.

### R-021 Differentially private log release

Release a DP event log (L-31, 14 real logs) or a DP Inductive Miner model (L-32, 14 real logs). It fits the sovereign segment, and FlowMiner already ships Laplace-noise DP in `POST /scorecards/dp-benchmark`. No review or competitor page mentions demand. Treat as an experiment for a design partner, not a roadmap commitment.

## 9. What not to build

| Id | Don't build | Reason and evidence |
|---|---|---|
| D-01 | A PQL clone | Celonis users cite PQL's learning curve and lock-in in reviews. `docs/roadmap/ai-phases.md` already lists it in the anti-roadmap. Add small graph builtins to `safe_expression.py` if power users ask (Fable rank 15). |
| D-02 | A full process modeling suite or BPMN editor | Signavio and ARIS own this, and QPR ships an editor. Import (R-009), viewing and text-to-BPMN cover the need. A modeling product is a separate company. |
| D-03 | A warehouse-native engine (push-down into Snowflake or Databricks) | Celonis Data Core, QPR's Snowflake Native App and mpmX do this. It is an architecture change for one segment. Keep reading from warehouses through connectors. |
| D-04 | Deeper task mining | Every major vendor has it and Gartner's scope lists it, but FlowMiner's prototype is a window-title poller. L-78 (routine extraction from UI logs) is effort L, needs a capture agent, segmentation and a bot export, and collides with works-council approval. Keep the cross-link endpoint. Revisit if an RPA-adjacent design partner appears. |
| D-05 | Neural predictive models (LSTM, transformers, graph networks) | Teinemaa et al. (L-08) found gradient boosting and random forests did best in their benchmark (from the paper summary, not re-read). L-16 (HOEG) and L-21 have thin evidence, and a counter-study cited in a search summary found boosting wins (unverified). A self-hosted product without GPUs gains little. |
| D-06 | Computer-vision drift detection (CV4CDD, L-51) | Needs a labelled synthetic training set and a GPU-trained model. Borrow the four-way drift taxonomy only. |
| D-07 | Federated or homomorphic-encryption process mining | The leads found (federated DFGs with homomorphic encryption, ICPM 2025) are unverified, and no buyer evidence exists. |
| D-08 | Reinforcement-learning treatment policies (L-23) | Needs a simulator or off-policy estimates, and acting on weak causal assumptions is risky. Do R-015 first. |
| D-09 | A visual object-centric query editor (OCPQ, L-74) | Effort M to L for a niche. Extend the filter DSL and the SQL sandbox (DuckDB is already a dependency). Look at OCPQ's Rust backend later if it carries a compatible licence (unverified). |
| D-10 | A 150-connector orchestration engine or agent marketplace | Celonis and UiPath compete here with years of work. `docs/roadmap/ai-phases.md` anti-roadmap agrees. Keep the four write-back connectors. |
| D-11 | A native mobile app | Fable's trap list. The gap is clipped canvases (Track 2), not a missing app. |
| D-12 | Deep SAP extraction beyond published interfaces | The April 2026 SAP API policy restricts non-published APIs and bulk extraction. Stay on OData and CDS and document the risk. |
| D-13 | A licensed external benchmark dataset | Claiming peer data FlowMiner lacks repeats Signavio's hardcoded-assumption problem. Use labelled reference targets (June report, G13). |
| D-14 | Optimization-based stochastic discovery and statistical process discovery (L-27, L-28) | Research code, no release found, no buyer request. |
| D-15 | Internationalisation now | QPR translates event data and dashboards (2026.5). No FlowMiner buyer asked for it in the sources read. Defer until a design partner asks. |
| D-16 | Marketing for features of unverified maturity | DMN export, sustainability and counterfactual (June caveat). Read the model code first. |
| D-17 | Building the roadmap against the Gartner checklist | The report is paywalled and the new scope is broad (modeling, task mining, agent governance). FlowMiner should win on openness and depth, so don't chase category scope. |

## 10. Findings for other tracks

| Finding | For | Detail |
|---|---|---|
| pm4py AGPL exposure | Track 6 and the owner | R-001. |
| `GET /mining/digital-twin/{id}` returns 500 | Track 1 | `UnboundLocalError` for `sorted_df`, `services/mining/advanced_discovery.py` (~line 313 and ~338). Reproduced on sepsis. |
| `GET /ocel/{id}/opera-performance` returns 501 on the default install | Track 1 and 2 | R-003, R-013. |
| 15 backend features with no UI | Track 2 | Section 5.2. |
| No password reset or MFA UI | Track 2 and 6 | R-004. |
| `GET /mining/drift/{id}` returned `windows: []` on sepsis (1,050 cases) | Track 1 | Not confirmed as a bug. A log that small may not fill the windows. Check the auto-window logic (`drift.py:195`). |
| pm4py #579 (`eval()` in PNML guards) | Track 6 | No `read_pnml` call in `backend/app` today. Becomes live if R-009 ships. |
| pm4py upstream has no release notes for 2.7.22.x and 2.7.23.x | Track 7 | Pin 2.7.22.4 predates 17 patch builds. Read the diff before upgrading. |
| MCP tools list in `docs/guides/mcp-claude-desktop.md` | Track 4 | Compare with the 12 tools above in R-008. |

## 11. Gaps in this research

- No Reddit, LinkedIn or Stack Overflow evidence. G2, Gartner Peer Insights, Capterra and TrustRadius were blocked, so review counts and ratings are from snippets.
- The 2026 Gartner placements of Microsoft, UiPath, IBM, Apromore and mpmX are unverified.
- mpmX, ABBYY, QPR and Disco prices are not public, and Everflow has no product pages.
- Several paper entries rest on abstracts only, and the paragraph says so. DBLP, ScienceDirect and ACM pages blocked automated access, so citations were checked through Crossref, Semantic Scholar, arXiv, Springer and open PDFs.
- Library claims for pm4py come from its CHANGELOG, `llm.py` and repository directory listings, not from reading the source. "Not found" is not "absent".
- Effort figures are directional. Nothing here was prototyped, and the live-stack checks were GET requests only.
