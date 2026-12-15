# Analytics scorecard (Track 1, 2026-12-15)

Track 1 of the improvement program (`docs/plans/2026-12-improvement-program.md`) asks whether
every number FlowMiner shows is correct, consistent everywhere it appears, honestly
labelled and fast enough. This file answers that for every analytic endpoint in the
`mining`, `competitive`, `analytics`, `ocel` and `compliance` routers, every dashboard
widget kind, `GET /overview/metrics` and the numbers returned by the 12 MCP tools.

Branch: `feat/dashboard-overhaul` at 1a3bf09. Generated from
`docs/audits/2026-12-15/scripts/analytics/scorecard.template.md` by
`fill_scorecard_perf.py`, which copies the timing cells from the raw timing files.

## Summary

I checked all 102 endpoints in the five routers (62 mining, 13 competitive, 6 analytics, 20 OCEL,
1 compliance), the 11 data kinds behind the 17 dashboard widget types, `GET /overview/metrics`, both
report renderers and the 9 MCP tools that return analytic numbers. The 338 tests in
`backend/tests/audit/` run against hand-checked answers, direct pm4py calls and planted logs.
220 pass and 118 are strict xfails, one or more per wrong result. The full backend suite passes
(exit 0).

**What holds up.** The core numbers are right and agree everywhere they appear: case and event
counts, case durations, variants, the DFG and performance DFG, EFG, rework, token-replay and
alignment fitness, timed DECLARE, batches on planted data, and OCEL flattening for all 11 object
types. REST, dashboard widgets, the Overview, the MCP tools and the dashboard report give the
same values for the same log (K).

**What doesn't.** 117 distinct findings: 21 high, 60 medium, 31 low and 5 polish, none critical. The ones a customer would notice first:

- Filters. Date filters are dropped silently because the UI sends them without a UTC offset
  (A-002). Only the map, dashboards and MCP get_dashboard filter at all, and "Focus this variant"
  does nothing (A-007).
- Wrong numbers on common screens. Four-eyes reports compliant cases as violations (A-301, A-204).
  Bottlenecks blame the activity before the wait (A-202). Drift finds nothing on most logs
  (A-201). DECLARE shows 600% supports and duplicate rules (A-116). Automation ROI prices queue time
  as labour (A-503). The AI assistant is told every variant has 0 cases (A-021).
- Predictions and simulation. Predictions ignore each case's latest event (A-318). The DES
  baseline is about 24 times slower than the real process (A-316).
- Production runs different code than the tests. The Rust accelerator and the Python fallback
  disagree on 48 of 252 function and log pairs, and CI only tests Python (A-009 to A-015). One
  Rust-only bug: the transition cache can serve another request's frame (A-501).
- OCEL. State-aware analysis rewrites the uploaded file on every click (A-408). Flatten returns 500
  after an OCPM-page upload (A-413). OCEL convert has no access check (A-415).
- Speed and stability. Most competitive, analytics and OCEL handlers block the single event loop
  (A-001). DBSCAN on BPIC2019 OOM-kills an 8 GiB backend (A-017). Conformance on any log under 50k
  events runs alignments with no limit, and on sepsis they don't finish (A-023).

**Honesty.** Most labels describe what is computed. The exceptions are listed per row. The
recurring one is "duration" or "dwell" meaning the gap to the next event, which is waiting time
plus work (A-202, A-503, A-508, A-509). The known carried-over items are confirmed. A
self-discovered model checks the log against itself, and the conformance page doesn't say so
(A-108). Period comparisons on historical extracts are noise: sepsis shows +1,816% (A-016).

## How this was checked

**Ground truth.** Every test drives the real REST code path through the ASGI test
client (`backend/tests/audit/`, fixture `audit` in `conftest.py`). Expected values
come from three places, never from FlowMiner's own code:

- the 6-case running example (`docs/examples/running-example.csv`), checked by hand or
  with the plain-pandas reference in `backend/tests/audit/ground_truth/reference.py`;
- direct pm4py 2.7.22.4 calls where pm4py has the algorithm;
- synthetic logs with planted answers in `backend/tests/audit/ground_truth/synthetic.py`
  (bottleneck, rework, drift, SLA, batching, four-eyes, handover, costs, single case,
  tied timestamps, mixed offsets, DST, non-ASCII names), plus area-specific
  generators in `ground_truth/performance.py`, `org.py` and `ocel/`.

**Wrong results** have a test marked `xfail(strict=True, reason="A-NNN: ...")`. Whoever
fixes the bug removes the marker. Tests without a marker verify behaviour that is
correct today and stay as regression tests.

**Consistency.** `test_analytics_consistency.py` measures one planted log through
REST, the dashboard widget API (which dashboards, shared links and the dashboard
report email all use), `GET /overview/metrics`, the MCP tools through a real MCP
client session, and the legacy scheduled-report renderer.

**Rust and Python.** The production image runs the Rust accelerator
(`flowminer_accel`); the test venv and any install without the wheel run the Python
fallbacks. `scripts/analytics/rust_parity.py` runs 18 engine functions on 14 logs
both ways inside the production image. Raw results: `scripts/analytics/rust_parity_results.json`.

**Performance.** Two measurements, because the shared stack was busy:

- *Isolated.* A private backend container (`t1-perf-backend`) from the same image as
  the shared stack (`flowminer-backend:dev-overhaul`, Rust loaded), reading the same
  database and upload volume, with an in-process result cache and no other traffic.
  This is the intrinsic cost of each endpoint. Calls ran one at a time. Cold is the
  first call for the endpoint after the container started (the event-log frame may
  already be in the in-process cache from an earlier endpoint; the first endpoint per
  log, `statistics`, carries the parse). Warm is p50 and p95 of 5 calls on sepsis and
  3 calls on BPIC2019 after the cold call. Timeout 120 s per call. After a timeout the
  script waits up to 180 s for the server's thread to finish, then takes one warm sample, which
  shows whether the result reached the cache. The container was restarted between groups of
  endpoints (after the DBSCAN OOM kill, and to stop threads left running by timeouts). A restart
  only empties the in-process caches. For BPIC2019 the frame was loaded before each group, except
  the group starting with causal-dag, whose first call timed out anyway; sepsis loads in 0.04 s. The two sepsis alignment rows were recorded by hand (marked `manual`)
  after the first attempt ran for more than 10 minutes.
- *Shared stack.* The same script against `http://localhost:3000` while other audit
  agents were using it. These numbers show what a user sees on a busy single-worker
  install (finding A-001), not the cost of the analytic.

Budgets from the plan: interactive views under 3 s warm and 15 s cold on BPIC2019.
Cells read "cold / warm p95" in seconds; "(over)" marks a budget miss.

Raw timing files: `scripts/analytics/timing_isolated_sepsis.jsonl`,
`timing_isolated_bpic2019.jsonl`, `timing_shared_stack_sepsis.jsonl`, and
`ocel_timing.jsonl` for the OCEL endpoints.

Evidence keys used in the table: D = `test_analytics_discovery.py`,
DC = `test_analytics_discovery_conformance.py`, P = `test_analytics_performance.py`,
PI = `test_analytics_performance_insights.py`, O = `test_analytics_org.py`,
PR = `test_analytics_predict.py`, C = `test_analytics_competitive.py`,
CA = `test_analytics_competitive_analytics.py`, K = `test_analytics_consistency.py`,
F = `test_analytics_filters.py`, E = `test_analytics_eventloop.py`,
OC = `test_analytics_ocel.py` and `test_analytics_ocel_samples.py`,
RP = `scripts/analytics/rust_parity_results.json`. All test files are in
`backend/tests/audit/`.

Column meanings:

- **Correct**: pass, wrong, or unverified, against the ground truth above.
- **Consistent**: the same quantity matches on other surfaces (REST, widget, Overview,
  MCP, report) and on the Rust and Python paths. "n/a" when the number appears once.
- **Filters**: whether the endpoint applies the user's ProcessFilter. Only three paths
  do (A-007). "none" means no filter parameter.
- **Labels**: whether field names, docstrings and the UI copy say what is computed.

## Scorecard

### Process map, variants and conformance (mining router)

| Analytic | Endpoint | Correct | Consistent | Filters | Labels | Sepsis cold / warm p95 | BPIC2019 cold / warm p95 | Evidence | Findings |
|---|---|---|---|---|---|---|---|---|---|
| DFG map | POST /mining/discover dfg | pass | yes: widget, MCP get_dfg (K) | yes; naive dates ignored (A-002); tied end filter wrong (A-004) | node ids collide (A-107) | 0.02 / 0.03 | 0.69 / 0.03 | D::test_dfg_matches_reference_and_pm4py_on_running_example, K::test_dfg_edges_agree | A-002, A-004, A-107 |
| DFG map, filtered | POST /mining/discover + filters | pass | yes: widget (F) | yes; zero cases gives an empty map | ok | 0.10 / 0.01 | 3.54 / 0.01 | F::test_filtered_map_matches_reference_dfg, F::test_process_map_filtered_to_zero_cases | A-002 |
| Alpha map | discover alpha | pass (net equals pm4py) | yes | yes | drops concurrent edges (A-106) | 0.05 / 0.01 | 2.00 / 0.01 | D::test_alpha_and_inductive_nets_match_pm4py | A-106 |
| Inductive map | discover inductive | wrong: invents edge counts | yes | yes | drops concurrent edges | 0.06 / 0.01 | 1.66 / 0.01 | D::test_inductive_map_does_not_invent_frequencies | A-105, A-106 |
| Heuristic map | discover heuristic | wrong: hidden 20% cutoff | no: Rust and Python nets differ (A-011) | yes | it is a Split-Miner approximation | 0.03 / 0.01 | 1.19 / 0.01 | D::test_heuristic_default_matches_noise_zero, RP | A-103, A-104, A-011 |
| Variants | GET /mining/variants | pass (reference, pm4py, ties, offsets, DST) | counts yes (K); tie order differs from the widget (A-006) | none | ok | 0.04 / 0.11 | 0.25 / 0.01 | D::test_variants_*, K::test_variant_counts_agree | A-006, A-007 |
| Filter options | GET /mining/filter-options | wrong on tied timestamps | n/a | n/a | ok | 0.15 / 0.01 | 19 / 0.01 (over) | D::test_filter_options_* | A-102, A-001, A-024 |
| Edge statistics | GET /mining/edges | pass | no: Python miscounts tied events (RP) | none | name matching conflates case (A-107) | 0.02 / 0.02 | 0.20 / 0.01 | D::test_edge_stats_*, RP | A-107, A-004 |
| Performance DFG | GET /mining/performance-dfg | pass (pm4py) | yes (RP) | none | ok | 0.02 / 0.01 | 0.20 / 0.01 | D::test_performance_dfg_matches_pm4py | A-007 |
| Eventually-follows | GET /mining/efg | pass (pm4py) | yes, order only (RP) | none | ok | 0.02 / 0.01 | 0.22 / 0.01 | D::test_efg_matches_pm4py | A-007 |
| Temporal profile | GET /mining/temporal-profile | wrong: stdev precision loss | no: deviations differ by path (RP) | none | ok | 0.03 / 0.01 | 0.51 / 0.01 | D::test_temporal_profile_constant_gap_has_zero_stdev | A-123 |
| BPMN export | GET /mining/export-bpmn | pass | n/a | none | ok | 0.38 / 0.01 | 0.90 / 0.01 | D::test_export_bpmn_contains_every_activity | A-001 |
| ILP miner | GET /mining/discover-ilp | pass (pm4py); no UI caller | n/a | none | silent 20k-case sample | timeout (over) | not run | D::test_discover_ilp_* | A-124, A-024 |
| Correlation miner | GET /mining/discover-correlation | pass (pm4py); no UI caller | n/a | none | silent sample | 1.37 / 0.05 | 8.62 / 0.01 | D::test_discover_correlation_matches_pm4py | A-124 |
| Conformance, auto | GET /mining/conformance | pass | page = widget (K); MCP uses token replay (A-003) | none (page shows a notice) | self-discovered model not disclosed (A-108); method dropped (A-109) | timeout (over) | 8.94 / 0.01 | DC::test_alignment_*, K::test_conformance_page_and_widget_agree | A-108, A-109, A-003, A-023 |
| Conformance, token replay | same, method=token_replay | pass | precision differs Rust vs Python (A-015) | none | as above | 0.18 / 0.05 | 8.51 / 0.01 | DC::test_token_replay_*, RP | A-015 |
| Conformance, decomposed | same, method=decomposed | wrong: never runs, falls back silently | n/a | none | fallback not reported | not timed | not timed | DC::test_decomposed_* | A-110 |
| Conformance, footprints | same, method=footprints | wrong: always 500 | n/a | none | n/a | HTTP 500 | HTTP 500 | DC::test_footprints_method_works | A-111 |
| Conformance, JSD | same, method=jsd | wrong: 500 with deviations | n/a | none | 1 minus JSD labelled fitness | not timed | not timed | DC::test_jsd_* | A-112 |
| Stochastic conformance | GET /mining/conformance/{id}/stochastic | perfect match passes; score depends on activity names | n/a | none | not a true EMD | 1.75 / 0.01 | 2.14 / 0.01 | DC::test_stochastic_* | A-113 |
| Conformance PDF | GET /mining/conformance/{id}/pdf | wrong with a reference model | no: PDF differs from page | none | prints requested method | timeout (over) | 8.52 / 0.03 | DC::test_conformance_pdf_* | A-125, A-110, A-023 |
| Log skeleton | GET /mining/log-skeleton | matches pm4py; wrong JSON shape | n/a | none | UI reverses direction | 0.14 / 0.01 | 2.85 / 0.01 | DC::test_log_skeleton_* | A-114, A-115 |
| DECLARE | GET /mining/declare | custom templates pass; merged pm4py rules wrong | n/a | none | supports shown as 600% | 2.68 / 0.01 | 0.64 / 0.01 | DC::test_declare_* | A-116, A-117 |
| DCR rules | GET /mining/dcr-rules | wrong; no UI caller | n/a | none | n/a | 0.10 / 0.01 | 8.08 / 0.01 | DC::test_dcr_* | A-118 |
| LTL check | POST /mining/ltl-check | wrong: only bare presence works; no UI caller | n/a | none | n/a | 0.08 / 0.07 | 5.65 / 5.73 (over) | DC::test_ltl_* | A-119, A-024 |
| Timed DECLARE (SLA) | POST /compliance/timed-declare | pass (boundaries, 4 templates, business days) | n/a | none | ok | 0.17 / 0.01 | 29 / 0.01 (over) | DC::test_timed_* | A-024 |

### Performance, time and cases (mining router)

| Analytic | Endpoint | Correct | Consistent | Filters | Labels | Sepsis cold / warm p95 | BPIC2019 cold / warm p95 | Evidence | Findings |
|---|---|---|---|---|---|---|---|---|---|
| Statistics | GET /mining/statistics | pass | yes: summary, widgets, Overview, MCP, report (K) | none | ok | 0.04 / 0.01 | 0.52 / 0.01 | P::test_statistics_*, K::test_counts_and_durations_agree_everywhere | A-007 |
| Summary | GET /mining/summary | pass | yes (K) | none | inherits A-202 | 0.03 / 0.01 | 1.42 / 0.01 | P::test_summary_is_consistent_with_statistics_and_bottlenecks | A-202 |
| Case list | GET /mining/cases | wrong for more than 16 tied events in a case | yes: case-list widget (K) | none | ok | 0.29 / 0.02 | 0.35 / 0.02 | P::test_cases_*, K::test_case_list_widget_matches_cases_endpoint | A-211 |
| Case detail | GET /mining/cases/{id}/{case} | wrong for more than 16 tied events | n/a | none | ok | 0.02 / 0.01 | 0.05 / 0.01 | P::test_case_detail_* | A-211 |
| Timeline (animation) | GET /mining/timeline | pass | n/a | none | silent 5,000-event cap | 0.08 / 0.03 | 0.45 / 0.02 | P::test_timeline_is_time_ordered_with_previous_activity | A-209 |
| Bottlenecks | GET /mining/bottlenecks | waiting times pass; activity attribution wrong | REST = widget = MCP (K); severity differs Rust vs Python (A-012) | none | "duration" is the gap to the next event | 0.03 / 0.02 | 0.25 / 0.01 | P::test_bottleneck_*, K::test_bottleneck_lists_agree, RP | A-202, A-012 |
| Queue mining | GET /mining/queue-mining | wrong: gaps counted twice | n/a | none | invented service time | 0.10 / 0.02 | 4.19 / 0.01 | P::test_queue_mining_* | A-203 |
| Rework | GET /mining/rework | pass | yes after unit change (K); percent vs ratio (A-020) | none | ok | 0.01 / 0.01 | 0.26 / 0.01 | P::test_rework_planted_and_running_example, K::test_rework_rate_agrees_after_unit_conversion | A-020 |
| Activity detail | GET /mining/activity-detail/{id}/{activity} | pass, except names with "/" | n/a | none | "duration" is the gap to the next event | 0.03 / 0.02 | 0.34 / 0.01 | P::test_activity_detail_* | A-210, A-202 |
| Data quality | GET /mining/quality | wrong: two checks can never fire | n/a | none | ok | 0.06 / 0.01 | 0.97 / 0.01 | P::test_quality_* | A-215 |
| Batches | GET /mining/batches | pass on the planted log | no: Rust 1,466 vs Python 53 batches on sepsis (A-013) | none | ok | 0.19 / 0.06 | 2.20 / 0.51 | P::test_batches_*, RP | A-013 |
| Case overlap | GET /mining/case-overlap | Python equals pm4py | no: Rust differs (A-014) | none | not concurrency over time | 0.02 / 0.01 | 0.23 / 0.03 | P::test_case_overlap_*, RP | A-208, A-014 |
| Performance spectrum | GET /mining/performance-spectrum | pass on content | n/a | none | silent 100-case cap | 0.12 / 0.03 | 0.25 / 0.01 | P::test_performance_spectrum_* | A-209 |
| Dotted chart | GET /mining/dotted-chart | pass | n/a | none | silent 10,000-event cap | 0.42 / 0.07 | 0.84 / 0.14 | P::test_dotted_chart_* | A-209 |
| Drift | GET /mining/drift | wrong for auto and month windows | n/a | none | ok | 0.02 / 0.01 | 0.16 / 0.01 | PI::test_drift_* | A-201 |
| Insights | GET /mining/insights | wrong in 5 blocks | MCP get_insights and report reuse it | none | several | 0.67 / 0.01 | 6.08 / 0.01 | PI::test_insights_*, PI::test_handoff_share_of_case_duration_is_at_most_100_percent | A-202, A-204, A-205, A-206, A-207, A-022 |
| HTML report | GET /mining/report | numbers pass; no escaping | n/a | none | inherits A-202 | 0.03 / 0.01 | 0.72 / 0.01 | PI::test_report_* | A-214 |
| CSV export | GET /mining/export/{id}/csv | variants path lost; features 500 | cases and statistics match REST | none | n/a | 0.02 / 0.03 | 0.28 / 0.38 | PI::test_csv_export_* | A-212, A-213 |
| Excel export | GET /mining/export/{id}/excel | statistics and insights rejected | n/a | none | n/a | 0.31 / 0.11 | 1.73 / 1.70 | PI probe | A-216, A-213 |

### Organisation, prediction and simulation (mining router)

| Analytic | Endpoint | Correct | Consistent | Filters | Labels | Sepsis cold / warm p95 | BPIC2019 cold / warm p95 | Evidence | Findings |
|---|---|---|---|---|---|---|---|---|---|
| Handover counts | GET /mining/social-network | pass | differs from /sna handover (A-310) | none | ok | 0.02 / 0.03 | 0.24 / 0.02 | O::test_social_network_* | A-310 |
| SNA handover | GET /mining/sna?network_type=handover | pass (pm4py) | yes (RP) | none | ok | 0.02 / 0.01 | 0.25 / 0.04 | O::test_sna_matches_pm4py_on_planted_log | A-310 |
| SNA working together | GET /mining/sna?network_type=working_together | Python passes (pm4py) | no: Rust returns case counts, Python fractions (A-010) | none | units unlabelled | 0.01 / 0.01 | 0.34 / 0.03 | O::test_sna_matches_pm4py_on_planted_log, RP | A-010 |
| SNA subcontracting | GET /mining/sna?network_type=subcontracting | pass (pm4py, hand check) | n/a | none | ok | not timed | not timed | O::test_sna_subcontracting_matches_pm4py_on_running_example | none |
| Org roles | GET /mining/org-roles | wrong: always empty | n/a | none | ok | 0.07 / 0.01 | 0.60 / 0.01 | O::test_org_roles_match_pm4py | A-302 |
| Four eyes | POST /mining/four-eyes | wrong: inverted | insights block has the same bug (A-204) | none | UI shows 70% next to "no violations" | 0.03 / 0.02 | 0.37 / 0.01 | O::test_four_eyes_* | A-301 |
| Staff assignment | GET /mining/staff-assignment | pass; no UI caller | n/a | none | ok | 0.05 / 0.04 | 0.60 / 0.10 | O::test_staff_assignment_* | none |
| Root cause | GET /mining/root-cause | pass | n/a | none | page claims resource and SLA analysis | 0.14 / 0.02 | 0.42 / 0.01 | O::test_root_cause_* | A-315 |
| Causal DAG | GET /mining/causal-dag | pass (planted edge recovered) | n/a | none | overclaims causation | 8.79 / 0.03 | timeout (over) | O::test_causal_dag_recovers_planted_edge | A-323, A-024 |
| Counterfactual | GET /mining/counterfactual | wrong: never edits; no UI caller | n/a | none | n/a | 0.29 / 0.59 | 18 / 19 (over) | O::test_counterfactual_* | A-311, A-024 |
| Compare | POST /mining/compare | pass for event attributes; wrong for case attributes | n/a | none | edge names mangled | 0.42 / 0.02 | 49 / 0.02 (over) | O::test_compare_* | A-303, A-305, A-024 |
| K-means clusters | POST /mining/cluster | pass | n/a | none | ok | 4.02 / 0.06 | 7.52 / 0.01 | O::test_kmeans_cluster_separates_planted_groups | none |
| DBSCAN clusters | POST /mining/cluster-dbscan | pass; no UI caller | n/a | none | ok | 0.14 / 0.04 | OOM-killed (over) | O::test_dbscan_cluster_separates_planted_groups | A-017 |
| Features | GET /mining/features | values equal pm4py; types wrong | n/a | none | cost:total is the last event's cost | 0.42 / 0.03 | 2.08 / 0.34 | O::test_features_* | A-313 |
| Decision rules, DMN | GET /mining/decision-rules, /dmn | pass if branches rejoin, else empty | n/a | none | ok | 0.74 / 0.03 | 6.07 / 0.09 | O::test_decision_rules_* | A-312 |
| Digital twin | GET /mining/digital-twin | Python passes; Rust path returns 500; no UI caller | no | none | ok | HTTP 500 | HTTP 500 | O::test_digital_twin_* | A-304 |
| What-if simulation | POST /mining/simulate | wrong when it samples | n/a | none | says "Petri net playout", samples real traces | 1.03 / 0.02 | 20 / 0.03 (over) | PR::test_simulate_* | A-306, A-307, A-321, A-024 |
| Monte Carlo | POST /mining/simulate/monte-carlo | wrong: all zeros; no UI caller | n/a | none | n/a | 3.80 / 5.33 (over) | timeout (over) | PR::test_monte_carlo_bands_are_populated | A-308, A-024 |
| DES parameters | GET /mining/simulate/des-params | pass | n/a | none | ok | 0.20 / 0.03 | 13 / 0.28 | PR::test_des_params_match_plant | none |
| DES run | POST /mining/simulate/des | wrong: baseline about 24x the observed cycle time | n/a | none | no observed value shown | 0.46 / 0.64 | 5.79 / 6.42 (over) | PR::test_des_* | A-316, A-317, A-024 |
| Remaining time | GET /mining/predict/remaining-time | pass held-out; misses the latest event; no UI caller | n/a | none | ok | 16 / 0.03 (over) | timeout (over) | PR::test_remaining_time_* | A-318, A-017, A-024 |
| Outcome | GET /mining/predict/outcome | pass (AUC honest on an unpredictable log); no UI caller | n/a | none | ok | 9.06 / 0.03 | timeout (over) | PR::test_outcome_* | A-017, A-024 |
| Next activity | GET /mining/predict/next-activity | pass (held-out accuracy 1.0 on a deterministic log); no UI caller | n/a | none | ok | 2.15 / 0.03 | not run | PR::test_next_activity_on_deterministic_log | none |
| Suffix | GET /mining/predict/suffix | pass; no UI caller | n/a | none | ok | timeout (over) | not run | PR::test_suffix_on_deterministic_log | A-324, A-024 |
| Cases at risk | GET /mining/predict/cases-at-risk | wrong: scores the prefix without the latest event | explain card disagrees (A-319) | none | hidden past cutoff | 16 / 0.02 (over) | timeout (over) | PR::test_cases_at_risk_* | A-318, A-322, A-017, A-024 |
| Explain (SHAP) | GET /mining/predict/explain/{id}/{case} | additive SHAP passes | no: explains a different probability | none | ok | 6.53 / 0.01 | timeout (over) | PR::test_explain_* | A-319, A-017, A-024 |
| Model health | GET /mining/predict/model-health | pass | UI reads the wrong keys | none | shows "no AUC" | 0.19 / 0.19 | 2.30 / 2.25 | PR::test_model_health_* | A-320 |

### Competitive and analytics routers

| Analytic | Endpoint | Correct | Consistent | Filters | Labels | Sepsis cold / warm p95 | BPIC2019 cold / warm p95 | Evidence | Findings |
|---|---|---|---|---|---|---|---|---|---|
| What-if bottleneck | POST /competitive/whatif-bottleneck | pass on Python; Rust path wrong | no (A-502) | none | ok | 0.06 / 0.06 | 0.64 / 0.65 | C::test_whatif_* | A-501, A-502, A-001 |
| Automation candidates | GET /competitive/automation-candidates | formula passes; readiness ignores rework | n/a | none | queue time sold as manual work | 0.12 / 0.13 | 1.33 / 1.33 | C::test_automation_candidates_formula, C::test_readiness_score_penalises_rework | A-503, A-504, A-515, A-501 |
| Variant evolution | GET /competitive/variant-evolution | pass | n/a | granularity only | ok (UTC buckets) | 0.05 / 0.14 | 2.74 / 2.82 | C::test_variant_evolution_* | A-001 |
| Attribute histogram | GET /competitive/attribute-histogram | pass | n/a | none | ok | 0.02 / 0.03 | 0.03 / 0.03 | C::test_attribute_histogram_* | none |
| Activity treemap | GET /competitive/activity-treemap | pass | n/a | none | ok | 0.04 / 0.09 | 0.47 / 0.49 | C::test_activity_treemap_split_by_resource | A-501 |
| Case Gantt | GET /competitive/case-gantt | pass | n/a | first N case ids | ok | 0.10 / 0.10 | 0.51 / 0.52 | C::test_case_gantt_* | none |
| Cohort significance | POST /competitive/cohort-significance | tests match scipy; unknown ids counted | n/a | its own cohorts | ok; no UI caller | 0.03 / 0.05 | 0.23 / 0.23 | C::test_cohort_significance_* | A-505 |
| Compliance matrix | GET /competitive/compliance-matrix | pass for categorical case attributes only | n/a | none | "self-loop" rule is "any repeat" | 0.03 / 0.03 | 0.72 / 0.73 | D::test_compliance_matrix_* | A-121, A-122 |
| BPMN-Q | POST /competitive/bpmn-q | pass for A -> B and A -> ?; wrong for end | n/a | none | UI advertises the end pattern | 0.03 / 0.03 | 0.59 / 0.59 | D::test_bpmn_q_* | A-120 |
| Inter-app graph | GET /competitive/inter-app-graph | counts pass; dwell wrong | n/a | none | dwell is the last gap | 0.03 / 0.03 | 1.06 / 1.19 | C::test_inter_app_graph_* | A-506 |
| App x team heatmap | GET /competitive/app-team-heatmap | pass | n/a | none | ok | 0.02 / 0.02 | 0.52 / 0.52 | C::test_app_team_heatmap_sums_dwell | A-501 |
| Filter expression | POST /competitive/filter-expression | pass, except contains | n/a | is a case filter | contains means equals | 0.02 / 0.02 | 0.54 / 0.57 | C::test_filter_expression_* | A-507 |
| Hierarchy | POST /competitive/hierarchy | pass | n/a | none | ok | 0.03 / 0.03 | 0.91 / 0.93 | C::test_hierarchy_buckets | A-501 |
| Sustainability | POST /analytics/sustainability | formula passes | n/a | none | methodology text contradicts the formula | 0.04 / 0.04 | 1.17 / 1.16 | CA::test_sustainability_* | A-508, A-501 |
| Agent mining | GET /analytics/agent-mining | wrong | n/a | none | handoffs without a change of hands | 0.37 / 0.39 | 35 / 35 (over) | CA::test_agent_mining_*, E::test_inline_handlers_block_the_event_loop | A-509, A-510, A-511, A-001, A-024 |
| Benchmark | POST /analytics/benchmark | pass | yes: statistics, variants, KPI widget (CA) | none | percentile tops out below 100 | 0.12 / 0.12 | 22 / 22 (over) | CA::test_benchmark_*, E::test_inline_handlers_block_the_event_loop | A-516, A-001, A-024 |
| SQL sandbox | POST /analytics/sql-sandbox | pass | n/a | the user's SQL | times follow the host time zone | 0.26 / 0.04 | 0.10 / 0.06 | CA::test_sql_sandbox_* | A-514 |
| Calendar heatmap | GET /analytics/calendar-heatmap | weekday and UTC hour pass | n/a | none | hours are UTC, unlabelled | 0.02 / 0.01 | 0.12 / 0.15 | CA::test_calendar_heatmap_* | A-512 |
| Text to widget | POST /analytics/text-to-widget | routing passes; data wrong | n/a | none | ok | not timed (would reach the LLM path) | not timed | CA::test_text_to_widget_* | A-513 |

### Dashboard widgets, Overview and MCP

Widgets have no endpoint of their own; they go through `POST /dashboard-data/widget`.
The hand-checked unit tests in `backend/tests/test_dashboard_metrics.py` already cover
every kind's arithmetic. This track compared each kind with the REST analytic that
shows the same number.

| Surface | Kind or tool | Correct | Consistent with | Filters | Labels | Evidence | Findings |
|---|---|---|---|---|---|---|---|
| Widget | kpi (all 11 metrics) | pass | statistics, Overview, MCP get_kpis and get_log_summary, report | yes; naive dates ignored | change badge compares periods, tooltip says so | K::test_counts_and_durations_agree_everywhere, F::* | A-002, A-016 |
| Widget | trend (events, cases_completed) | pass | totals equal the log | yes | ok | K::test_resource_workload_histogram_and_trend_widgets | none |
| Widget | activity_frequency (events, cases) | pass | statistics activity frequencies | yes | ok | K::test_activity_frequency_widget_matches_statistics | none |
| Widget | resource_workload | pass | reference counts | yes | ok | K::test_resource_workload_histogram_and_trend_widgets | none |
| Widget | case_duration_histogram | pass | reference durations | yes | ok | same | none |
| Widget | rework | pass | REST rework, Overview, MCP | yes | ratio here, percent in REST | K::test_rework_rate_agrees_after_unit_conversion | A-020 |
| Widget | bottlenecks | pass | REST, MCP, summary | yes | inherits A-202 | K::test_bottleneck_lists_agree | A-202 |
| Widget | variants | wrong on tied timestamps | counts equal REST; tie order differs | yes; variant index filter wrong on ties | ok | K::test_variant_widget_keeps_file_order_on_ties | A-004, A-006 |
| Widget | cases | pass | /mining/cases | yes | ok | K::test_case_list_widget_matches_cases_endpoint | none |
| Widget | conformance | pass | conformance page | yes | says the model is self-discovered | K::test_conformance_page_and_widget_agree | A-108 |
| Widget | process_map | pass | discover dfg, MCP get_dfg | yes | ok | K::test_dfg_edges_agree | none |
| Widget | every kind filtered to zero cases | pass: 200, empty data, rates null | n/a | n/a | ok | F::test_every_widget_kind_handles_zero_cases | none |
| Overview | GET /overview/metrics | pass | statistics, widgets, MCP get_kpis | n/a | period changes are noise on historical extracts | K::test_counts_and_durations_agree_everywhere, `backend/tests/test_overview_metrics.py` | A-016 |
| Report | legacy scheduled report email | pass | statistics | n/a | "this period" wording; skips privacy rules | K::test_legacy_scheduled_report_matches_statistics | A-019 |
| Report | dashboard report email | pass by construction (same compute_widget_data) | widgets | dashboard filters | ok | code: `app/services/dashboard_report.py` | none |
| MCP | get_log_summary, get_kpis | pass | statistics, Overview | none | ok | K::test_counts_and_durations_agree_everywhere | none |
| MCP | get_bottlenecks, get_variants, get_rework, get_dfg | pass | REST | none | get_rework percent vs get_kpis ratio | K::test_bottleneck_lists_agree, K::test_variant_counts_agree, K::test_rework_rate_agrees_after_unit_conversion, K::test_dfg_edges_agree | A-020 |
| MCP | get_conformance | differs from the page | page and widget use alignments | none | the description says token replay | K::test_mcp_conformance_matches_the_page | A-003 |
| MCP | get_insights | as insights | REST | none | inherits insights findings | code | A-202, A-204 to A-207, A-022 |
| AI chat | context block (also MCP ask_natural_language) and the show_variants chart | wrong: every variant has 0 cases | /mining/variants | none | n/a | K::test_ai_context_and_chat_chart_report_variant_case_counts | A-021 |
| MCP | get_dashboard | pass by construction (same widget code and saved filters) | widgets | saved filters | ok | code; `backend/tests/test_mcp_server.py` | A-002 |
| MCP | list_event_logs, list_dashboards, ask_natural_language | no analytic numbers | n/a | n/a | n/a | MCP track | none |

### OCEL (ocel router)

Checked on both OCEL 2.0 samples (container_logistics: 35,372 events, 13,882 objects; order
management: 190 events, 66 objects) and a planted fixture
(`backend/tests/audit/ground_truth/ocel/planted_orders.json`), against pm4py 2.7.22.4. OCEL
routes take no filters, and the OCPM page shows no filter UI, so the Filters column doesn't
apply. Timings are from the shared stack (`scripts/analytics/ocel_time_endpoints.py`,
`ocel_timing.jsonl`), as cold / warm p50 / warm p95 in seconds with 3 warm calls; "quiet" marks
a re-run when the stack was idle. T = `test_analytics_ocel.py`, S = `test_analytics_ocel_samples.py`.

| Analytic | Endpoint | Correct | Consistent | Labels | container_logistics | order management | Evidence | Findings |
|---|---|---|---|---|---|---|---|---|
| Upload | POST /ocel/upload | pass (counts equal pm4py) | n/a | objects shown as "cases" | 42.96 under load; 4.26 quiet | 0.04 | T::test_upload_and_summary_counts, S::test_summary_matches_pm4py | A-413, A-414, A-416, A-417 |
| Convert | POST /ocel/convert/{id} | counts pass; no access check | n/a | ok | not timed (creates data) | not timed | T::test_convert_counts, T::test_convert_requires_access_to_the_source_log | A-413, A-414, A-415 |
| Summary | GET /ocel/{id}/summary | pass | n/a | ok | 6.55 / 0.291 / 0.395 | 0.02 / 0.008 / 0.008 | T::test_upload_and_summary_counts | none |
| OC-DFG | GET /ocel/{id}/discover | pass against pm4py | edges disagree with the flattened map (A-418) | edge frequency is objects, nodes are events | timeout over 120 s under load; 5.29 / 0.009 / 0.012 quiet | 0.08 / 0.008 / 0.008 | T::test_ocdfg_matches_planted_and_pm4py, S::test_ocdfg_edges_match_flattened_map | A-416, A-418 |
| Object interactions | GET /ocel/{id}/object-interactions | wrong: each pair twice, same-type pairs | n/a | unit unstated | 2.12 / 0.011 / 1.2 | 0.03 / 0.012 / 0.014 | T::test_object_interactions_count_each_pair_once | A-403 |
| Object lifecycle | GET /ocel/{id}/object-lifecycle | pass (planted, pm4py) | n/a | ok | 2.83 / 0.006 / 0.008 | 0.05 / 0.011 / 0.012 | T::test_object_lifecycle_matches_planted | none |
| Activity x object type | GET /ocel/{id}/activity-object-types | wrong: rounded, skips missing types | n/a | footnote says "average" | 1.53 / 0.008 / 0.009 | 0.02 / 0.009 / 0.011 | T::test_activity_object_type_averages | A-404 |
| OC Petri net | GET /ocel/{id}/oc-petri-net | pass | n/a | ok | 2.42 / 0.008 / 0.011 | 0.13 / 0.015 / 0.02 | T::test_oc_petri_net_activities_per_type | none |
| Objects graph (5 types) | GET /ocel/{id}/objects-graph | counts pass; direction lost | n/a | ok | 0.72 to 2.29 cold, warm under 0.013 | about 0.02 cold | T::test_objects_graph_* | A-409 |
| Features | GET /ocel/{id}/features/{type} | pass | n/a | ok | 6.03 / 0.013 / 0.014 | 0.14 / 0.01 / 0.012 | T::test_features_one_row_per_object | none |
| Temporal summary | GET /ocel/{id}/temporal-summary | wrong: counts timestamps and links, not events | n/a | charts say "Events" | 1.91 / 0.012 / 0.018 | 0.07 / 0.011 / 0.011 | T::test_temporal_*, S::test_temporal_* | A-401, A-402 |
| Connected components | GET /ocel/{id}/connected-components | wrong: change records counted as nodes | n/a | ok | 4.59 / 0.007 / 0.008 | 0.03 / 0.011 / 0.011 | T::test_connected_components_sizes | A-410 |
| Flatten | POST /ocel/{id}/flatten/{type} | pass (11 types equal pm4py's flattening) | yes | ok | 0.22 / 0.246 / 0.332 | 0.04 / 0.028 / 0.029 | T::test_flatten_*, S::test_flatten_then_analyse_matches_pm4py | A-413 |
| Flatten, then statistics, variants, DFG | /mining/* on the flattened log | pass against pm4py | yes | ok | 0.19 / 0.02 / 0.03 cold | 0.10 / 0.02 / 0.02 cold | S::test_flatten_then_analyse_matches_pm4py | none |
| Flatten, then bottlenecks | GET /mining/bottlenecks | unverified (200 only) | n/a | inherits A-202 | 0.02 / 0.016 / 0.018 | 0.02 / 0.024 / 0.027 | timing only | A-202 |
| Insights | GET /ocel/{id}/insights | counts pass | inherits A-403 | "interact N times" | 5.11 / 0.005 / 0.007 | 0.08 / 0.021 / 0.031 | T::test_insights_and_improvement_report_counts | A-403 |
| Improvement report | GET /ocel/{id}/improvement-report | pass | matches flattened insights | ok | 7.17 / 0.012 / 0.012 (26.5 in the venv) | 0.17 / 0.017 / 0.029 | S::test_improvement_report_matches_flattened_insights | A-416 |
| HTML report | GET /ocel/{id}/report | renders | n/a | ok | 0.03 (cached) | 0.02 | T::test_html_report_renders | A-411 |
| State-aware | POST /ocel/{id}/state-aware | wrong | n/a | issue | 3.06 / 2.758 / 2.887 (persist=false, never cached) | 400 (no state column, expected) | T::test_state_aware_* | A-405, A-406, A-407, A-408 |
| OPerA | GET /ocel/{id}/opera-performance | unverified (501 in the shipped image) | n/a | advice breaks the install | 501 | 501 | T::test_opera_* | A-412 |
| Narrate, explain (LLM) | POST /ocel/{id}/improvement-report/narrate, /explain | fail cleanly without an LLM | n/a | caches the placeholder | not timed | not timed | T::test_narrate_* | A-411 |
| Reload after restart | OCEL store, project uploads | pass, also seen live after the 19:15 UTC backend restart | n/a | n/a | n/a | n/a | T::test_project_upload_reloads_from_disk_after_restart | A-414 |

## Performance

**The everyday views are fast with Rust.** On the isolated backend, BPIC2019 (251,734 cases,
1.6M events) gives these cold timings:

- statistics 0.52 s;
- the DFG map 0.69 s;
- variants 0.25 s;
- bottlenecks 0.25 s;
- rework 0.26 s;
- conformance 8.9 s (token replay at this size);
- insights 6.1 s.

Warm, each is under 0.05 s from the result cache. On sepsis almost every endpoint answers in
under 0.5 s cold. The plan's budget (3 s warm, 15 s cold) holds for the map, variants,
bottlenecks, conformance, statistics and dashboards.

**What misses the budget:**

- *Memory.* cluster-dbscan on BPIC2019 was OOM-killed at 8 GiB. Predict outcome,
  cases-at-risk and explain passed 4 GiB (explain reached 5.1 GiB) and were still running after
  120 s. The shared backend's limit is 3 GiB (A-017).
- *Unbounded work.* Alignments on sepsis didn't finish in more than 10 minutes of CPU (A-023).
  ILP and suffix prediction time out on sepsis. On BPIC2019, causal DAG, monte-carlo and all
  four model-training predict endpoints time out, so the Cases at Risk page can't load (A-024).
- *Slow and blocking.* `filter-options` takes 19.3 s on BPIC2019 and agent-mining 35 s on every
  call, both on the event loop (A-001).
- *No cache.* Every competitive and analytics endpoint recomputes on every call (A-018).
  Counterfactual, DES, LTL and monte-carlo do too (A-024).
- *Contention.* On the busy shared stack, cache hits that take 0.01 s in isolation took up to
  8 s (see the shared-stack table).

Not run on BPIC2019: discover-ilp (it times out on sepsis, which is 100 times smaller), and
predict next-activity and suffix. Those two have no UI caller, and the four other predict
endpoints that train a model each timed out after 120 s and ran on for minutes. Every row below comes from
`timing_isolated_sepsis.jsonl` and `timing_isolated_bpic2019.jsonl`. Rows marked "error" are
endpoints that failed for a reason in the findings, for example digital-twin's 500 (A-304) and
footprints' 500 (A-111).

### Every endpoint, isolated backend

| Endpoint | Sepsis cold s | Sepsis warm p50 / p95 s | BPIC2019 cold s | BPIC2019 warm p50 / p95 s | BPIC2019 backend memory after cold call (MiB) | Note |
|---|---|---|---|---|---|---|
| statistics | 0.04 | 0.01 / 0.01 | 0.52 | 0.01 / 0.01 | 677 |  |
| filter-options | 0.15 | 0.01 / 0.01 | 19 | 0.01 / 0.01 | 693 |  |
| summary | 0.03 | 0.01 / 0.01 | 1.42 | 0.01 / 0.01 | 736 |  |
| discover dfg | 0.02 | 0.01 / 0.03 | 0.69 | 0.01 / 0.03 | 735 |  |
| discover heuristic | 0.03 | 0.01 / 0.01 | 1.19 | 0.01 / 0.01 | 735 |  |
| discover inductive | 0.06 | 0.01 / 0.01 | 1.66 | 0.01 / 0.01 | 743 |  |
| discover alpha | 0.05 | 0.01 / 0.01 | 2.00 | 0.01 / 0.01 | 726 |  |
| discover dfg + filter | 0.10 | 0.01 / 0.01 | 3.54 | 0.01 / 0.01 | 698 |  |
| variants | 0.04 | 0.07 / 0.11 | 0.25 | 0.01 / 0.01 | 744 |  |
| bottlenecks | 0.03 | 0.01 / 0.02 | 0.25 | 0.01 / 0.01 | 744 |  |
| queue-mining | 0.10 | 0.01 / 0.02 | 4.19 | 0.01 / 0.01 | 805 |  |
| root-cause | 0.14 | 0.01 / 0.02 | 0.42 | 0.01 / 0.01 | 806 |  |
| cases | 0.29 | 0.01 / 0.02 | 0.35 | 0.01 / 0.02 | 806 |  |
| case detail | 0.02 | 0.01 / 0.01 | 0.05 | 0.01 / 0.01 | 806 |  |
| timeline | 0.08 | 0.02 / 0.03 | 0.45 | 0.02 / 0.02 | 806 |  |
| edges | 0.02 | 0.01 / 0.02 | 0.20 | 0.01 / 0.01 | 806 |  |
| dotted-chart | 0.42 | 0.06 / 0.07 | 0.84 | 0.04 / 0.14 | 812 |  |
| social-network | 0.02 | 0.02 / 0.03 | 0.24 | 0.02 / 0.02 | 816 |  |
| rework | 0.01 | 0.01 / 0.01 | 0.26 | 0.01 / 0.01 | 816 |  |
| activity-detail | 0.03 | 0.01 / 0.02 | 0.34 | 0.01 / 0.01 | 840 |  |
| quality | 0.06 | 0.01 / 0.01 | 0.97 | 0.01 / 0.01 | 836 |  |
| performance-dfg | 0.02 | 0.01 / 0.01 | 0.20 | 0.01 / 0.01 | 865 |  |
| efg | 0.02 | 0.01 / 0.01 | 0.22 | 0.01 / 0.01 | 865 |  |
| temporal-profile | 0.03 | 0.01 / 0.01 | 0.51 | 0.01 / 0.01 | 884 |  |
| batches | 0.19 | 0.04 / 0.06 | 2.20 | 0.40 / 0.51 | 1000 |  |
| case-overlap | 0.02 | 0.01 / 0.01 | 0.23 | 0.03 / 0.03 | 1000 |  |
| org-roles | 0.07 | 0.01 / 0.01 | 0.60 | 0.01 / 0.01 | 1005 |  |
| sna handover | 0.02 | 0.01 / 0.01 | 0.25 | 0.04 / 0.04 | 1005 |  |
| sna working_together | 0.01 | 0.01 / 0.01 | 0.34 | 0.03 / 0.03 | 1005 |  |
| four-eyes | 0.03 | 0.02 / 0.02 | 0.37 | 0.01 / 0.01 | 1009 |  |
| performance-spectrum | 0.12 | 0.02 / 0.03 | 0.25 | 0.01 / 0.01 | 1009 |  |
| features | 0.42 | 0.02 / 0.03 | 2.08 | 0.33 / 0.34 | 1009 |  |
| insights | 0.67 | 0.01 / 0.01 | 6.08 | 0.01 / 0.01 | 1030 |  |
| drift | 0.02 | 0.01 / 0.01 | 0.16 | 0.01 / 0.01 | 1041 |  |
| compare | 0.42 | 0.01 / 0.02 | 49 | 0.01 / 0.02 | 993 |  |
| export csv variants | 0.02 | 0.03 / 0.03 | 0.28 | 0.28 / 0.38 | 1009 |  |
| export excel variants | 0.31 | 0.10 / 0.11 | 1.73 | 1.54 / 1.70 | 1040 |  |
| export-bpmn | 0.38 | 0.01 / 0.01 | 0.90 | 0.01 / 0.01 | 1097 |  |
| log-skeleton | 0.14 | 0.01 / 0.01 | 2.85 | 0.01 / 0.01 | 1081 |  |
| declare | 2.68 | 0.01 / 0.01 | 0.64 | 0.01 / 0.01 | 1080 |  |
| dcr-rules | 0.10 | 0.01 / 0.01 | 8.08 | 0.01 / 0.01 | 1103 |  |
| ltl-check | 0.08 | 0.06 / 0.07 | 5.65 | 5.68 / 5.73 | 1103 |  |
| timed-declare | 0.17 | 0.01 / 0.01 | 29 | 0.01 / 0.01 | 1093 |  |
| conformance token_replay | 0.18 | 0.01 / 0.05 | 8.51 | 0.01 / 0.01 | 1101 |  |
| conformance footprints | 500 after 0.72 | n/a | 500 after 14 | n/a | 1224 | Conformance checking failed: PETRI_NET |
| conformance stochastic | 1.75 | 0.01 / 0.01 | 2.14 | 0.01 / 0.01 | 1219 |  |
| report | 0.03 | 0.01 / 0.01 | 0.72 | 0.01 / 0.01 | 1220 |  |
| discover-ilp | timeout after 120 | n/a | not run | n/a | n/a | >120.0s |
| discover-correlation | 1.37 | 0.03 / 0.05 | 8.62 | 0.01 / 0.01 | 1215 |  |
| cluster kmeans | 4.02 | 0.02 / 0.06 | 7.52 | 0.01 / 0.01 | 1264 |  |
| cluster-dbscan | 0.14 | 0.02 / 0.04 | oom-killed after 13 | n/a | 0 | backend container OOM-killed at its 8 GiB limit during the call (docker inspect: OOMKilled |
| causal-dag | 8.79 | 0.02 / 0.03 | timeout after 120 | 0.01 / 0.01 | 781 | >120.0s |
| counterfactual | 0.29 | 0.34 / 0.59 | 18 | 19 / 19 | 913 |  |
| simulate petri | 1.03 | 0.02 / 0.02 | 20 | 0.01 / 0.03 | 939 |  |
| simulate monte-carlo | 3.80 | 3.59 / 5.33 | timeout after 120 | n/a | 944 | >120.0s |
| des-params | 0.20 | 0.03 / 0.03 | 13 | 0.28 / 0.28 | 1226 |  |
| des run | 0.46 | 0.46 / 0.64 | 5.79 | 6.38 / 6.42 | 1287 |  |
| digital-twin | 500 after 0.12 | n/a | 500 after 2.39 | n/a | 1365 | UnboundLocalError: cannot access local variable 'sorted_df' where it is not associated wit |
| decision-rules | 0.74 | 0.02 / 0.03 | 6.07 | 0.08 / 0.09 | 1365 |  |
| decision-rules dmn | 0.14 | 0.07 / 0.07 | 0.58 | 0.13 / 0.13 | 1263 |  |
| staff-assignment | 0.05 | 0.03 / 0.04 | 0.60 | 0.09 / 0.10 | 1306 |  |
| predict remaining-time | 16 | 0.02 / 0.03 | timeout after 120 | n/a | 2654 | >120.0s |
| predict outcome | 9.06 | 0.03 / 0.03 | timeout after 120 | n/a | 2629 | >120.0s |
| predict next-activity | 2.15 | 0.03 / 0.03 | not run | n/a | n/a |  |
| predict suffix | timeout after 120 | 0.09 / 0.09 | not run | n/a | n/a | >120.0s |
| whatif-bottleneck | 0.06 | 0.05 / 0.06 | 0.64 | 0.62 / 0.65 | 730 |  |
| automation-candidates | 0.12 | 0.05 / 0.13 | 1.33 | 1.31 / 1.33 | 914 |  |
| variant-evolution | 0.05 | 0.07 / 0.14 | 2.74 | 2.78 / 2.82 | 988 |  |
| attribute-histogram | 0.02 | 0.03 / 0.03 | 0.03 | 0.02 / 0.03 | 988 |  |
| activity-treemap | 0.04 | 0.08 / 0.09 | 0.47 | 0.48 / 0.49 | 988 |  |
| case-gantt | 0.10 | 0.09 / 0.10 | 0.51 | 0.51 / 0.52 | 993 |  |
| predict cases-at-risk | 16 | 0.01 / 0.02 | timeout after 120 | n/a | 1841 | >120.0s |
| predict explain | 6.53 | 0.01 / 0.01 | timeout after 120 | n/a | 5066 | >120.0s |
| predict model-health | 0.19 | 0.18 / 0.19 | 2.30 | 2.22 / 2.25 | 6669 |  |
| cohort-significance | 0.03 | 0.02 / 0.05 | 0.23 | 0.23 / 0.23 | 952 |  |
| compliance-matrix | 0.03 | 0.03 / 0.03 | 0.72 | 0.72 / 0.73 | 964 |  |
| inter-app-graph | 0.03 | 0.03 / 0.03 | 1.06 | 1.06 / 1.19 | 961 |  |
| app-team-heatmap | 0.02 | 0.02 / 0.02 | 0.52 | 0.52 / 0.52 | 946 |  |
| filter-expression | 0.02 | 0.02 / 0.02 | 0.54 | 0.56 / 0.57 | 930 |  |
| bpmn-q | 0.03 | 0.03 / 0.03 | 0.59 | 0.59 / 0.59 | 957 |  |
| hierarchy | 0.03 | 0.02 / 0.03 | 0.91 | 0.92 / 0.93 | 994 |  |
| sustainability | 0.04 | 0.04 / 0.04 | 1.17 | 1.15 / 1.16 | 1122 |  |
| agent-mining | 0.37 | 0.37 / 0.39 | 35 | 35 / 35 | 949 |  |
| benchmark | 0.12 | 0.11 / 0.12 | 22 | 22 / 22 | 976 |  |
| sql-sandbox | 0.26 | 0.04 / 0.04 | 0.10 | 0.05 / 0.06 | 1007 |  |
| calendar-heatmap | 0.02 | 0.01 / 0.01 | 0.12 | 0.14 / 0.15 | 1087 |  |
| conformance auto | timeout after 120 | n/a | 8.94 | 0.01 / 0.01 | 1100 | client timeout at 120 s; the first alignment thread then used more than 10 min of CPU with |
| conformance pdf | timeout after 120 | n/a | 8.52 | 0.02 / 0.03 | 1207 | client timeout at 120 s; the first alignment thread then used more than 10 min of CPU with |

### Shared stack under load

Measured on `http://localhost:3000` while other audit agents were using it, one call at a time.
The backend's CPU was above 100% before every call: its single worker was busy with other
requests, mostly inline competitive handlers (A-001). The same endpoints on the isolated copy
of the image are shown for comparison. I stopped this run after 11 endpoints because each one
took minutes.

| Endpoint (sepsis) | Shared stack cold s | Shared warm p50 / p95 s | Backend CPU before the call | Isolated cold s | Isolated warm p95 s |
|---|---|---|---|---|---|
| statistics | 69.82 | 0.856 / 4.117 | 122% | 0.04 | 0.011 |
| filter-options | 11.67 | 1.989 / 5.934 | 106% | 0.15 | 0.01 |
| summary | 18.80 | 2.831 / 8.179 | 106% | 0.03 | 0.009 |
| discover dfg | 4.65 | 4.503 / 5.277 | 105% | 0.02 | 0.031 |
| discover heuristic | 3.25 | 1.098 / 5.147 | 105% | 0.03 | 0.009 |
| discover inductive | 9.27 | 0.15 / 5.555 | 106% | 0.06 | 0.01 |
| discover alpha | 9.80 | 0.854 / 1.863 | 109% | 0.05 | 0.009 |
| discover dfg + filter | 1.27 | 1.313 / 2.528 | 122% | 0.10 | 0.012 |
| variants | 1.12 | 0.589 / 1.035 | 109% | 0.04 | 0.113 |
| bottlenecks | 1.34 | 1.802 / 2.102 | 106% | 0.03 | 0.016 |
| queue-mining | 5.24 | 0.43 / 1.228 | 106% | 0.10 | 0.017 |

Warm calls on the shared stack are cache hits that take 0.01 s in isolation. Their 1 to 8 s p95
is time spent queued behind other users' work.

## Rust and Python parity

`rust_parity.py` ran 18 engine functions on 14 logs (the running example, sepsis and 12 planted
logs) inside the production image, once with the Rust accelerator and once with the Python
fallback. 169 of 252 pairs are identical. 35 differ only in the order of tied items or in keys
present on one side. 48 differ in substance.

| Function | Equal | Tie order or extra keys only | Differ | Logs that differ | Sepsis Rust s | Sepsis Python s |
|---|---|---|---|---|---|---|
| discover dfg | 11 | 0 | 3 | running_example, sepsis, handover | 0.013 | 0.508 |
| discover heuristic | 9 | 0 | 5 | running_example, sepsis, rework, handover, drift | 0.020 | 0.700 |
| discover inductive | 13 | 1 | 0 | none | 0.029 | 0.806 |
| variants | 12 | 0 | 2 | running_example, sepsis | 0.010 | 0.175 |
| statistics | 6 | 8 | 0 | none | 0.007 | 0.048 |
| bottlenecks | 0 | 10 | 4 | running_example, sepsis, bottleneck, duplicate_timestamps | 0.005 | 0.506 |
| performance dfg | 14 | 0 | 0 | none | 0.005 | 0.025 |
| efg | 5 | 9 | 0 | none | 0.005 | 0.059 |
| temporal profile | 6 | 5 | 3 | running_example, sepsis, rework | 0.017 | 0.283 |
| rework | 13 | 0 | 1 | sepsis | 0.007 | 0.199 |
| edge stats | 8 | 0 | 6 | running_example, sepsis, batching, duplicate_timestamps, mixed_timezones, sla | 0.017 | 0.124 |
| case overlap | 12 | 0 | 2 | sla, drift | 0.004 | 0.439 |
| batches | 12 | 0 | 2 | running_example, sepsis | 0.025 | 0.071 |
| sna handover | 14 | 0 | 0 | none | 0.005 | 0.083 |
| sna working_together | 5 | 0 | 9 | all logs with two or more resources per case | 0.006 | 0.035 |
| social network | 12 | 2 | 0 | none | 0.006 | 0.176 |
| conformance token replay | 9 | 0 | 5 | running_example, sepsis, rework, handover, non_ascii | 0.208 | 27.881 |
| insights | 8 | 0 | 6 | running_example, sepsis, bottleneck, rework, four_eyes, duplicate_timestamps | 0.548 | 31.638 |

What the differences are:

- *Different numbers, same question:* SNA working together (counts against fractions, A-010),
  the heuristic net (A-011), bottleneck severity and flags (A-012), batches (A-013), case
  overlap (A-014), and token-replay precision and generalization (A-015).
- *Python is wrong on ties:* edge statistics on sepsis (Leucocytes to CRP: 1,778 on Rust,
  1,618 in Python) and rework self-loops (7 activities against 5), from the per-case unstable
  re-sort (A-211). On the tied-timestamp log Rust counts 6 of 6 cases and Python 5.
- *Cosmetic:* the order of end activities and tied variants, percentages rounded to 2 places in
  Python and not on Rust, and edge-stat histogram bin edges (Rust rounds the bin width).
- *Insights* differ because their inputs (batches, bottleneck severity) do.

Python is 10 to 130 times slower. Token replay on sepsis takes 27.9 s in Python and 0.21 s on
Rust; the full insights run takes 31.6 s against 0.55 s.

## Findings

Severity counts, distinct findings only (duplicates merged as listed):

| Area | Critical | High | Medium | Low | Polish | Total |
|---|---|---|---|---|---|---|
| Cross-cutting (A-0xx) | 0 | 7 | 12 | 4 | 0 | 23 |
| Discovery, conformance, declarative (A-1xx) | 0 | 3 | 17 | 4 | 0 | 24 |
| Performance, time, cases (A-2xx) | 0 | 2 | 8 | 4 | 1 | 15 |
| Organisation, prediction, simulation (A-3xx) | 0 | 3 | 9 | 8 | 2 | 22 |
| OCEL (A-4xx) | 0 | 4 | 9 | 4 | 0 | 17 |
| Competitive and analytics routers (A-5xx) | 0 | 2 | 5 | 7 | 2 | 16 |
| **All** | 0 | 21 | 60 | 31 | 5 | 117 |

Not counted separately: A-101 (= A-002), A-126 (part of A-007), A-204 (= A-301) and A-416 (part of A-001). A-005 was merged into A-109 before it was written up.

### Cross-cutting (A-0xx)

**A-001 (high). Analytics handlers compute on the event loop, so one request stalls every user.**
- Where: all 13 handlers in `backend/app/api/process_analytics.py`, all 6 in `app/api/analytics.py`
  (whose `_load_df` also parses the file inline, line 53), 12 OCEL handlers in `app/api/ocel.py`
  (upload, convert, summary, discover, object-interactions, object-lifecycle,
  activity-object-types, oc-petri-net, objects-graph, features, temporal-summary, flatten),
  `GET /ocel/{id}/improvement-report`, and `GET /mining/filter-options` and
  `GET /mining/export-bpmn` in `app/api/mining.py`. The backend runs one uvicorn worker
  (`docker-compose.yml`, `--workers 1`).
- What happens: these `async def` handlers run pandas or pm4py directly instead of through
  `_run_in_thread`, so the event loop can't serve anything else until they finish. In the test
  venv on a 125k-event log, agent-mining blocks the loop for 2.9 s and benchmark for 2.2 s. The
  competitive handlers block it for 0.05 to 0.26 s, and that grows with the log. The threaded
  control (`/mining/rework`) blocks it for 0.016 s. On the shared stack during this audit, another
  agent's calls to `/competitive/automation-candidates` held the main thread at 99.9% CPU (`top -H`).
  Meanwhile a 2 MB upload took 49.7 s, a 129 MB upload hit nginx's 300 s gateway timeout, and
  cold `/mining/statistics` on sepsis took 69.8 s, against 0.04 s on the isolated copy. On
  BPIC2019 (isolated, with Rust) the inline handlers take 35 s (agent-mining), 22 s (benchmark),
  19 s (filter-options, which the process map calls) and 0.5 to 2.8 s for each competitive view,
  on every call. All of that time blocks every other user.
- What should happen: heavy work runs in the thread pool, and other requests keep flowing.
- Evidence: E::test_inline_handlers_block_the_event_loop (strict xfail, agent-mining and
  benchmark); E::test_threaded_mining_endpoint_keeps_loop_responsive (control);
  `scripts/analytics/timing_shared_stack_sepsis.jsonl`.
- Fix: wrap each handler's work in `_run_in_thread`, add a test that fails when a route handler
  calls pandas inline, and consider more than one worker. These routers also have no result
  cache, so every refresh recomputes (A-018). Size M.

**A-002 (high). Date filters sent by the UI are silently ignored.**
- Where: `backend/app/api/_mining_deps.py:236-249` (`_apply_filters`). Fed by the dashboard
  Dates popover (`frontend/src/components/Dashboard/FilterBar.tsx:238` sends
  `${from}T00:00:00` and `${to}T23:59:59`) and the map's Timeframe inputs
  (`components/ProcessMap/FilterPanel.tsx:154-166`, `datetime-local`, no offset).
- What happens: the event log's timestamps are UTC-aware. A timestamp string without an offset
  becomes a naive `pd.Timestamp`, the comparison raises `TypeError`, and `except Exception: pass`
  drops the filter. The map, every dashboard widget, shared dashboards, the dashboard report
  email and MCP get_dashboard then show the whole log while the filter chip shows a date range.
  On the shared stack, a December 2014 filter on sepsis returns 1,050 of 1,050 cases as the UI
  sends it, and 85 of 1,050 with a `Z` suffix.
- What should happen: the filter applies, or the request fails with 400.
- Evidence: F::test_date_filter_as_the_ui_sends_it (strict xfail);
  F::test_date_filter_with_utc_offset_keeps_events_in_range (passes); fork A's duplicate
  D::test_discover_time_filter_without_offset_is_applied (A-101).
- Fix: parse naive values as UTC (or as the project's time zone), reject unparseable values with
  400, and remove the bare `except`. Size S.

**A-003 (medium). MCP get_conformance and the conformance page give different fitness for the same log.**
- Where: `backend/app/mcp/server.py:380` (`method="token_replay"`), against `GET /mining/conformance`
  and the conformance widget (`method="auto"`, which is alignment below 50k events).
- What happens: on the planted consistency log with a stored reference model, the page and widget
  report 0.8339 and MCP reports 0.8353. The tool description says token replay, so it is
  documented. But an assistant that quotes "fitness" will contradict the page, and the gap grows
  with the deviations.
- What should happen: one number for one log and model, with the method named.
- Evidence: K::test_mcp_conformance_matches_the_page (strict xfail).
- Fix: use `method="auto"` in the tool and return the method (needs A-109). Size S.

**A-004 (medium). Tied timestamps are reordered by an unstable sort in the variant widget and three filters.**
- Where: `app/services/dashboard_metrics.py:271` (`_ordered_case_blocks`, used by the variants
  widget, `ProcessFilter.variants` and `case_variant_strings`) and `app/api/_mining_deps.py:279,286`
  (start and end activity filters). These are the same root cause as A-102 (filter-options) and
  A-211 (case list, case detail, rework fallback, spectrum).
- What happens: `df.sort_values(TIMESTAMP_COL)` uses quicksort, which is not stable, so events that
  share a timestamp lose their file order. On a planted log of 400 cases where B and C share a
  timestamp, the variant widget shows a phantom variant A, C, B for 131 cases. An "ends with C"
  filter keeps 269 of 400 cases although every case ends with C, and the variant filter (index 0)
  keeps 269. `/mining/variants`, the DFG endpoints and MCP keep the file order. Real logs have
  ties: sepsis records lab results (Leucocytes, CRP, LacticAcid) at the same second.
- What should happen: ties keep the loader's order, which is a stable sort by case and timestamp.
- Evidence: K::test_variant_widget_keeps_file_order_on_ties and
  K::test_filters_keep_file_order_on_ties (strict xfail);
  K::test_tied_timestamps_keep_file_order_in_rest_mcp_and_maps (passes).
- Fix: `kind="stable"` on every timestamp sort, or don't re-sort the loader's frame. Size S.

**A-006 (low). The variants page and the variant widget rank tied variants differently.**
- Where: `app/services/variant_analysis.py` (and the Rust `analyze_variants`) against
  `dashboard_metrics._variants` (`value_counts`).
- What happens: two variants with 2 cases each appear in opposite order. A dashboard variant
  filter selects by the widget's index, so "variant 3" means different paths on the two screens.
- Evidence: K::test_tied_variants_are_listed_in_the_same_order (strict xfail).
- Fix: one ranking function with an explicit tie-break (frequency, then first occurrence). Size S.

**A-007 (high). Filters reach three surfaces; everything else shows the full log.**
- Where: backend: only `POST /mining/discover`, `POST /dashboard-data/widget` and MCP
  `get_dashboard` accept a ProcessFilter. The other 61 mining endpoints and every competitive,
  analytics, compliance and OCEL endpoint have no filter parameter (OpenAPI). Frontend:
  `store/filterStore.ts:248-251` (`toProcessFilter`) drops `variant`, `case`, `resource` and
  `attribute_range` chips, and `toQuery()` (line 142) has no caller. Only `ProcessViewPage`
  sends filters.
- What happens:
  - "Focus this variant" (`pages/VariantsPage.tsx:37-49`) adds a variant chip and opens the map.
    In the browser (shared stack, running example, focus on a 1-case variant) the map's
    `POST /mining/discover` body is `{"event_log_id": ..., "algorithm": "dfg"}` with no filter,
    the header shows 6 of 6 cases, and the chip bar reads "No filters": the chip doesn't survive
    the navigation, and `toProcessFilter` would drop it anyway. The onboarding tour
    (`components/Onboarding/tours.config.ts:76`) says Focus "re-scopes every downstream analysis
    (bottlenecks, conformance, temporal profile)".
  - Filter-expression chips (`case`) and histogram chips (`attribute_range`) change nothing
    anywhere.
  - `FilterScopeNotice` warns on 6 pages (bottlenecks, social network, rework, dotted chart,
    conformance, root cause). The Variants page and the Analysis Hub views (DECLARE, log skeleton,
    temporal profile, EFG, performance DFG, and others on the same page as the filter panel) show
    no warning (A-126).
- What should happen: a chip either filters the view or the view says that it doesn't.
- Evidence: `scripts/analytics/evidence_focus_variant_map.png` (viewport screenshot after Focus),
  the request body above, the code references, and F::* for what the three filtering paths do.
- Fix: now, translate variant chips into `required_edges` or `variants`, and show the notice
  everywhere filters are ignored (S). Later, accept ProcessFilter on every analytic endpoint
  through `_apply_filters` (L).

**A-008 (low). The date filter trims events, and nothing says so.**
- Where: `_apply_filters` time window; UI labels "Dates" and "Timeframe".
- What happens: a case that straddles the range keeps only its in-range events. A 6-day case
  whose Open falls inside the range shows as 1 event and 0 s. Start activities, durations and
  variants all change. Disco and Celonis offer "contained", "started", "intersecting" and "trim"
  modes.
- Evidence: F::test_date_filter_trims_events_not_cases (passes, documents the behaviour).
- Fix: add a mode (default "cases intersecting the range"), or label it "events between". Size M.

**A-009 (high). The Rust accelerator and the Python fallback disagree, and CI only tests Python.**
- Where: `backend/app/services/rust_accel.py` and every caller. CI and the test venv have no
  `flowminer_accel`; the production image has it.
- What happens: 48 of 252 function and log pairs differ in substance (A-010 to A-015, A-304,
  A-502). Another 35 differ only in tie order or extra keys. The test suite, including every
  test in this audit, checks numbers users never see, and Rust-only bugs reach production unseen.
  Two examples: digital-twin returns 500 on the stack and passes in the venv (A-304), and
  what-if dwell differs (A-502).
- Evidence: `scripts/analytics/rust_parity.py` and `rust_parity_results.json`.
- Fix: build the wheel in CI (maturin), run the suite once with and once without it, and keep a
  parity test over the planted logs. Size M.

**A-010 (medium). SNA "working together" returns case counts on Rust and fractions on Python.**
- Where: `GET /mining/sna?network_type=working_together`; `rust_accel.compute_sna` against
  `pm4py.discover_working_together_network`.
- What happens: on the running example, Ellen and Mike's cell is 5.0 on Rust and 0.119 in Python.
  `SNAView.tsx` prints the raw value with no unit, so production shows counts and source installs
  show fractions.
- Evidence: RP, every log with resources.
- Fix: pick one unit and label it. Size S.

**A-011 (medium). The heuristic map differs between Rust and Python.**
- Where: POST /mining/discover heuristic; `rust_accel.discover_petri_net_heuristics` against the
  Python path.
- What happens: on sepsis, Rust returns 9 edges and Python 13. Their frequencies also differ: the
  second edge is 285 on Rust and 905 in Python. On the running example the nets have 8 and 15
  transitions.
- Evidence: RP.
- Fix: decide which is right against pm4py's heuristics miner, then make the other match it, with a
  parity test. Size M.

**A-012 (medium). Bottleneck severity and flags depend on the code path.**
- Where: GET /mining/bottlenecks (`app/services/bottleneck.py` against `rust_accel.compute_bottlenecks`).
- What happens: on the planted bottleneck log, Rust marks B `low` and not a bottleneck, and Python
  marks it `critical`. Only Rust returns `p95_duration`, which the MCP get_bottlenecks description
  promises.
- Evidence: RP.
- Fix: one classification rule, shared. Size S.

**A-013 (high). Batch detection finds 1,466 batches on Rust and 53 in Python.**
- Where: GET /mining/batches and insights.
- What happens: on sepsis, Rust reports 1,466 batches, mostly "Simultaneous". Python reports 53,
  mostly "Concurrent batching". On the running example Rust finds 0 and Python 1. Both find the
  batch planted in the batching log. I did not establish which is right on sepsis.
- Evidence: RP.
- Fix: test both against `pm4py.discover_batches` with the same merge distance and minimum batch
  size, then align them. Size M.

**A-014 (medium). Case overlap on Rust differs from pm4py.**
- Where: GET /mining/case-overlap.
- What happens: on the drift log, the Python path (which equals pm4py, per fork B) gives an average
  of 2.98 and a maximum of 5. Rust gives 1.99 and 3. The SLA log differs the same way. Rust seems
  to exclude boundary-touching cases or the case itself. A-208 also applies: neither number is
  concurrency over time.
- Evidence: RP.
- Fix: align on one definition. Size S.

**A-015 (low). Token-replay precision and generalization differ by path.**
- Where: `rust_accel.compute_precision_etc` and `compute_generalization` against pm4py.
- What happens: on sepsis, precision is 0.240 on Rust and 0.258 in Python. On a single-variant log
  whose activity names contain a comma, Python gives 0.667 and Rust 1.0. pm4py splits variant keys
  on commas, so Rust is the one that's right there.
- Evidence: RP.
- Fix: a parity test, and document the definition used. Size S.

**A-016 (medium). Period-over-period changes on historical extracts are noise.**
- Where: `dashboard_metrics.compute_log_summary` and `_kpi` (Overview tiles, the KPI widget
  change badge, the health score and MCP get_kpis).
- What happens: the latest period ends at the log's last event. On a finished extract it holds
  the tail: sepsis has 23 cases in the last 90 days against 148 before. It shows cycle time
  +1,816% (128.9 days against 6.7) and throughput -84.5%, and the health score of 39.1 carries
  that trend. The running example shows throughput -66.7% from 1 case against 3. TPC-H shows
  -46.7%. Nothing guards small samples. The labels are honest ("Latest period X, vs Y the period
  before", tooltips with dates), but the numbers are still noise.
- Evidence: `scripts/analytics/period_noise.py` and `period_noise_output.jsonl`, which run the
  Overview's own `compute_log_summary` on the sample logs. The arithmetic itself is right
  (`backend/tests/test_overview_metrics.py`).
- Fix: hide the change below a minimum case count per period (for example 30). When the last
  event is old, flag the log as a closed extract and compare cases by start date, or drop the
  trend from the health score. Show both case counts next to the change. Size M.

**A-018 (medium). The competitive and analytics routers recompute on every call.**
- Where: `app/api/process_analytics.py`, `app/api/analytics.py` (no `_get_cached` or `_set_cached`).
- What happens: warm calls cost the same as cold ones. See the warm column for these endpoints
  in the timing table. Combined with A-001, every dashboard refresh or page revisit blocks the
  event loop again.
- Evidence: the timing table (warm p95 close to cold for these rows).
- Fix: cache through the shared result cache keyed by params, as the mining router does. Size S.

**A-019 (medium). The legacy scheduled-report email bypasses the project's privacy rules.**
- Where: `app/workers/tasks.py:668-680` loads the frame with `mining_engine.load_event_log` and
  renders insights, which name resources. The dashboard report (`app/services/dashboard_report.py`)
  applies `redact_for_public`, and the mining endpoints apply `anonymize_df` for non-admins
  (`_mining_deps.py:197-222`).
- What happens: verified in code only; no SMTP run. Recipients of a log-based scheduled report
  can get the real resource names a project's privacy config hides. The email also says
  "No notable insights for this period" although it covers the whole log.
- Evidence: code paths above. K::test_legacy_scheduled_report_matches_statistics checks its numbers.
- Fix: run the same privacy step as the dashboard report, and drop "for this period". Size S.

**A-020 (low). "Rework rate" is a percent in some places and a ratio in others.**
- Where: `/mining/rework` and MCP get_rework return `overall_rework_rate` 0 to 100. Widgets,
  `/overview/metrics` and MCP get_kpis return `rework_rate` 0 to 1.
- What happens: the same log gives 25.0 and 0.25. Each MCP tool description states its unit,
  but an assistant combining the two tools can mix them up.
- Evidence: K::test_rework_rate_agrees_after_unit_conversion.
- Fix: one unit everywhere, or a `_pct` suffix on the percent fields. Size S.

**A-021 (medium). The AI assistant is told every variant has 0 cases.**
- Where: `backend/app/api/ai.py:256` (the chat context block, also used by MCP ask_natural_language)
  and `app/services/ai/chat_tools.py:401` (the chat's variant chart) read `case_count`; variant
  results carry `frequency`. Reported by the UX track (U-004) and reproduced here.
- What happens: on the consistency log the context lists "Receive → Check → Approve → Pay
  (0 cases)" for a variant with 4 cases, and every chart bar is 0. A-513 is the same mistake in
  text-to-widget.
- Evidence: K::test_ai_context_and_chat_chart_report_variant_case_counts (strict xfail).
- Fix: read `frequency` in all three places, and add a test that the context matches
  /mining/variants. Size S.

**A-022 (medium). The handoff insight reports waits above 100% of case duration.**
- Where: `app/services/mining/insights.py:126-139`. It divides the slowest edge's mean wait by the
  mean duration of all cases.
- What happens: an edge that only occurs in slow cases exceeds 100%. On a planted log (nine
  1-hour cases and one 10.5-day case whose X to C wait is 10 days) it says "920% of total case
  duration". The UX track saw 396% on sepsis. The same text feeds MCP get_insights and the report.
- Evidence: PI::test_handoff_share_of_case_duration_is_at_most_100_percent (strict xfail).
- Fix: divide by the mean duration of the cases that contain the edge, or report the edge's share
  of total waiting time. Size S.

**A-017 (high). One analytics request can exhaust the backend's memory.**
- Where: POST /mining/cluster-dbscan; GET /mining/predict/remaining-time, /outcome,
  /cases-at-risk and /explain. The backend container's
  memory limit is 3 GiB on the shared stack (`docker inspect flowminer-backend-1`).
- What happens: on BPIC2019, cluster-dbscan was OOM-killed in my private copy of the backend at
  its 8 GiB limit (`OOMKilled=true`, exit 137). The container held 1.26 GiB before the call.
  The predictive endpoints grew it to 4.4 GiB (outcome), 4.9 GiB (cases-at-risk) and 5.1 GiB
  (explain), each still running after 120 s, and to 6.7 GiB with two of them running at once.
  The Cases at Risk page calls cases-at-risk and explain. On the shared stack either call would kill the API for every user. Nothing limits
  input size, and the client's timeout doesn't stop the thread.
- What should happen: refuse or sample above a size limit, or run as a background job with its
  own memory limit.
- Evidence: `timing_isolated_bpic2019.jsonl` (cluster-dbscan record and memory column).
- Fix: sample cases above a threshold (DBSCAN on per-case features doesn't need 251k cases),
  run ML training in the Celery worker, and cap memory per job. Size M.

**A-023 (high). Conformance on any log under 50k events runs alignments with no limit.**
- Where: `app/services/mining_engine.py:240-250` (`method="auto"` picks alignment below 50k
  events); the conformance page sends no method (`frontend/src/api/mining.ts:97-106`); the PDF
  defaults to `method=alignment`.
- What happens: on sepsis (15,214 events, 1,050 cases, 846 variants) the alignment thread used
  more than 10 minutes of CPU without finishing. The page never loads, and every retry starts
  another thread, because the result is only cached at the end. While it runs, a trivial request
  to the same backend takes 1 to 2 s through GIL contention. Small and medium logs are hit;
  BPIC2019 takes the token-replay path and finishes in 8.9 s.
- What should happen: a bounded answer in seconds, or a job with progress.
- Evidence: `timing_isolated_sepsis.jsonl` (conformance auto and pdf recorded as timeouts); the
  probe of `/api/v1/system/version` during the run.
- Fix: choose by variant count, not event count. Use pm4py's alignment timeouts, fall back to
  token replay with the method reported (A-109), and run long checks as jobs. Size M.

**A-024 (medium). Several analytics miss the budget on BPIC2019 or recompute on every call.**
- Where and what: cold calls over 15 s on BPIC2019 (all with Rust, isolated):
  - `filter-options` 19.3 s, which runs on the event loop (A-001), so opening the process map
    blocks every user for 19 s;
  - `compare` 49.0 s, `timed-declare` 28.8 s, `simulate` 20.4 s and `counterfactual` 18.4 s;
  - timeouts after 120 s: causal-dag, monte-carlo, and predict remaining-time, outcome,
    cases-at-risk and explain. The Cases at Risk page can't load BPIC2019. ILP was not run,
    because it already times out on sepsis.

  Calls that never cache and cost the same every time:
  - `agent-mining` 35 s and `benchmark` 22 s, both on the event loop;
  - `counterfactual` 18.5 s, `des run` 6.4 s and `ltl-check` 5.7 s;
  - every competitive endpoint (A-018), with variant-evolution at 2.8 s.

  On sepsis, `predict suffix` and ILP time out. `predict remaining-time` (15.9 s) and
  `predict cases-at-risk` (16.1 s) are over the cold budget on a 1,050-case log.
- What should happen: interactive views under 3 s warm and 15 s cold.
- Evidence: the timing table above and the raw files.
- Fix: cache these through the result cache. Run compare, timed DECLARE, causal DAG,
  simulations and model training as jobs with progress. Cache filter-options and move it off the
  event loop. Size M.

Merged duplicates: A-005 (conformance response drops the method) is A-109. A-101 (naive date filter)
is A-002. A-126 (Analysis Hub views show no filter notice) is part of A-007. A-204 (insights four-eyes
count) has the same root cause and fix as A-301 and is counted once.

### Discovery, conformance and declarative (A-1xx)

Evidence keys: D = `test_analytics_discovery.py`, DC = `test_analytics_discovery_conformance.py`.

**A-101 (high, duplicate of A-002).** The naive date filter is ignored on the map too.
Evidence: D::test_discover_time_filter_without_offset_is_applied. Fix and size: see A-002.

**A-102 (medium). Start and end filters and filter-options scramble tied timestamps.**
- Where: `app/api/_mining_deps.py:279,286` and `app/api/mining.py:121`.
- What happens: on tied timestamps, an "ends with C" filter keeps 27 of 50 cases. Filter-options
  lists end activities ["B", "C"] while the variants page says every case ends with C.
- What should happen: a stable order, so all 50 cases match.
- Evidence: D::test_discover_end_activity_filter_with_tied_timestamps,
  D::test_filter_options_end_activities_with_tied_timestamps.
- Fix: a stable sort, or the loader's frame order (same family as A-004 and A-211). Size S.

**A-103 (medium). The heuristic map hides edges below 20% at a noise setting of 0.**
- Where: `app/services/discovery.py:367,536`; `frontend/src/pages/ProcessViewPage.tsx:164`.
- What happens: with the noise slider at 0% the UI sends no threshold, and the backend defaults
  to 0.2. That drops every edge below 20% of the busiest one: "examine thoroughly" (3 of 6 cases)
  disappears from the running example's "Heuristic Miner" map.
- What should happen: 0% means no cutoff.
- Evidence: D::test_heuristic_default_matches_noise_zero.
- Fix: default to 0, and say in the help text that this is a Split-Miner approximation. Size S.

**A-104 (low). Heuristic map statistics don't describe the returned graph.**
- Where: `discovery.py:503-530`.
- What happens: `statistics.total_edges` is 12 and `total_activities` is 8; the response holds
  7 edges and 7 nodes.
- Evidence: D::test_heuristic_statistics_match_returned_graph.
- Fix: count after the cutoff. Size S.

**A-105 (medium). Model-based maps invent edge frequencies.**
- Where: `discovery.py:621`.
- What happens: edges the model allows but the log never contains get a frequency of 1. With
  traces ABCD, ACD and ABD, the inductive map shows A to D at 1, which never happens.
- Evidence: D::test_inductive_map_does_not_invent_frequencies.
- Fix: frequency 0 with `structural: true`, or drop the edge. Size S.

**A-106 (medium). Alpha and inductive maps drop transitions between concurrent activities.**
- Where: `discovery.py:576` (breadth-first walk through places).
- What happens: "examine casually to check ticket" (4 times, the second most frequent
  transition in the running example) is missing, with no indication.
- Evidence: D::test_inductive_map_keeps_or_marks_concurrent_transitions.
- Fix: annotate concurrent pairs or draw parallel gateways. Size M.

**A-107 (low). Activity ids collide after sanitising.**
- Where: `discovery.py:41` (`_sanitize_id`), also used by `/mining/edges` and compare (A-305).
- What happens: "Approve" and "approve" both become `approve`, and a real Approve to approve
  transition renders as a self-loop.
- Evidence: D::test_dfg_node_ids_are_unique.
- Fix: an injective id (index or hash). Size S.

**A-108 (high, carried-over item). Conformance without a reference model checks the log against itself and says it used "the reference model".**
- Where: `frontend/src/pages/ConformancePage.tsx:238`; `app/services/conformance.py`
  (`_discover_reference_model`).
- What happens: the model is an Inductive Miner model mined from the same log. Six differently
  shuffled traces score fitness 1.0, 6 of 6 cases conformant. The page says "against the
  reference model". Neither the response nor the page says the model came from the log. The
  dashboard widget and MCP tool do say it.
- Evidence: DC::test_conformance_without_reference_discloses_self_discovered_model.
- Fix: return `model_source`, show a banner, and offer a reference-model picker. Size M.

**A-109 (medium). The conformance response drops the method it used.**
- Where: `app/schemas/conformance.py:39` (`ConformanceResponse`). It also drops `jsd` and each
  deviation's `cost`.
- What happens: `auto` becomes alignment, decomposed or token replay depending on log size, and
  the caller can't tell which ran. The widget reports `method`, the page can't.
- Evidence: DC::test_conformance_response_reports_method,
  K::test_conformance_page_says_which_method_and_model.
- Fix: add `method` and `model` to the schema. Size S.

**A-110 (medium). "Decomposed" alignment never runs.**
- Where: `conformance.py:431`. `pm4py.algo.conformance.decomp_alignments` does not exist in
  2.7.22.4.
- What happens: every decomposed request falls back to token replay. That covers `auto` between
  50k and 150k events, and `alignment` on more than 5,000 cases or 1,000 variants. The PDF still
  prints the requested method.
- Evidence: DC::test_decomposed_method_runs_decomposed_alignment.
- Fix: implement it or remove it, and report the fallback. Size S.

**A-111 (medium). `method=footprints` always returns 500.**
- Where: `conformance.py:713` uses `Variants.PETRI_NET`, which doesn't exist. Its
  `conformant_cases` also subtracts a count of pairs from a count of cases.
- Evidence: DC::test_footprints_method_works.
- Fix: `PETRI_REACH_GRAPH`, and fix the count. Size S.

**A-112 (medium). `method=jsd` returns 500 and mislabels its metric.**
- Where: `conformance.py:684`.
- What happens: deviations carry `case_id: None`, which the response schema rejects, whenever a
  log variant is missing from the model sample. 1 minus JSD is labelled "fitness" (0.246 on the
  running example, where 6 of 6 cases conform).
- Evidence: DC::test_jsd_method_with_unsupported_variants.
- Fix: allow a null case id and rename the metric. Size S.

**A-113 (medium). Stochastic conformance depends on activity names.**
- Where: `conformance.py:1016`.
- What happens: the "EMD" is a one-dimensional Wasserstein distance over alphabetically ranked
  variants. Renaming activity D to "0" changes the score from 0.375 to 0.25. The cited method
  (Polyvyanyy 2021) uses an edit-distance ground cost.
- Evidence: DC::test_stochastic_emd_does_not_depend_on_activity_names.
- Fix: a Levenshtein ground cost over the top variants, or a different name. Size M.

**A-114 (medium). Log-skeleton pairs come back as Python tuple strings.**
- Where: `app/services/mining/formal_methods.py:331`.
- What happens: pairs arrive as "('a', 'b')". The UI prints `"('a', 'b')" always after "undefined"`.
- Evidence: DC::test_log_skeleton_pairs_are_json_arrays.
- Fix: emit `[a, b]`. Size S.

**A-115 (medium). The log-skeleton UI reverses the direction of always-before and always-after.**
- Where: `frontend/src/components/AnalysisHub/LogSkeleton.tsx:11-12`.
- What happens: pm4py's always_after (A, B) means B follows A, but the UI prints "A always after B".
- Evidence: DC::test_log_skeleton_direction_semantics, plus the code.
- Fix: swap the wording. Size S.

**A-116 (high). DECLARE shows duplicate rules with supports of 600%.**
- Where: `formal_methods.py:398,605`.
- What happens: rules merged from pm4py carry case counts as support and confidence (6.0, shown
  as 600%), bypass `support_threshold`, and duplicate the custom rules under lowercase template
  names with other numbers. The running example returns 152 rules, 12 of them duplicates.
- Evidence: DC::test_declare_supports_are_ratios, DC::test_declare_has_one_rule_per_template_and_pair.
- Fix: divide by the case count, filter, dedupe. Size S.

**A-117 (medium). DECLARE checks Precedence and Succession in one direction only.**
- Where: `formal_methods.py:547,571` (only pairs with a less than b alphabetically).
- What happens: Precedence(Request, Approve) is never produced.
- Evidence: DC::test_declare_precedence_in_both_directions.
- Fix: loop over ordered pairs. Size S.

**A-118 (medium). DCR rules compare event counts with trace counts.**
- Where: `formal_methods.py:49`.
- What happens: traces AAB and B yield "B requires A", which is false. On the running example,
  "decide requires register request" is missing.
- Evidence: DC::test_dcr_condition_false_positive, DC::test_dcr_condition_missing_when_activities_repeat.
- Fix: count once per trace. Size S.

**A-119 (high, exists but broken, no UI caller). The LTL checker swallows its operators.**
- Where: `formal_methods.py:118` (`_compile_ltl`).
- What happens: the activity-name pattern `[A-Za-z_][\w\-\s]*` absorbs the operators that follow,
  so BEFORE, AT_LEAST_ONCE and OR all score 0%. With IGNORECASE, a name that starts with "or",
  "and" or "not" is split: "Order" scores 0%.
- Evidence: DC::test_ltl_operators, DC::test_ltl_activity_starting_with_operator_word.
- Fix: quoted activity names and whole-word operators. Size M.

**A-120 (medium). BPMN-Q's end pattern matches the wrong cases.**
- Where: `app/api/process_analytics.py:1048`; advertised at `ProcessViewPage.tsx:889`.
- What happens: `A -> <end>` returns A to X wherever X ends some other case. The code comment
  also advertises an `A -> B -> A` loop pattern that returns 400.
- Evidence: D::test_bpmn_q_end_pattern.
- Fix: check per case that A is last, and drop the loop claim. Size S.

**A-121 (medium). The compliance matrix loses segments.**
- Where: `process_analytics.py:756-760`.
- What happens: a numeric segment column gives no cells (type mismatch). Segments come from event
  values, but cases are assigned by their first event, so some listed segments have no cells.
- Evidence: D::test_compliance_matrix_numeric_segment, D::test_compliance_matrix_every_listed_segment_has_cells.
- Fix: cast to str and build segments from case-level values. Size S.

**A-122 (low). "No self-loop rework" fails any repeat.**
- Where: `process_analytics.py:786`.
- What happens: A, B, A fails the rule although it has no self-loop.
- Evidence: D::test_compliance_matrix_self_loop_rule_label.
- Fix: rename it "No repeated activity". Size S.

**A-123 (medium, Python path). The temporal profile loses precision.**
- Where: `app/services/mining/performance.py:122`.
- What happens: the variance sums squared epoch seconds. Gaps of exactly 30 s report a standard
  deviation of 7.77 s. The parity run shows the Rust path picks different deviations on sepsis.
- Evidence: D::test_temporal_profile_constant_gap_has_zero_stdev; RP.
- Fix: subtract the case start before squaring, or use Welford's method. Size S.

**A-124 (low). ILP, correlation and feature extraction sample silently.**
- Where: `app/services/mining/advanced_discovery.py:33` (first 20,000 cases).
- Evidence: D::test_discover_ilp_says_when_it_sampled.
- Fix: return `sampled` and `cases_used`. Size S.

**A-125 (medium). The conformance PDF ignores the log's reference model.**
- Where: `app/api/mining_reports.py:101` passes `reference_model=None`.
- What happens: the page shows fitness 0.943 (4 of 6 cases conformant); the PDF says 1.000.
- Evidence: DC::test_conformance_pdf_uses_same_model_as_page.
- Fix: read the sidecar, as the JSON endpoint does. Size S.

**A-126 (medium, merged into A-007).** The Variants page and the Analysis Hub views (DECLARE,
log skeleton, temporal profile, EFG, performance DFG) ignore filter chips and show no notice.

Polish, no id: `frontend/src/api/mining.ts:101` sends `template_id` to the conformance endpoint,
which ignores it.

### Performance, time and cases (A-2xx)

Evidence keys: P = `test_analytics_performance.py`, PI = `test_analytics_performance_insights.py`.
Generators: `ground_truth/performance.py`.

**A-201 (high). Drift finds nothing with the month window, which `auto` picks for most logs.**
- Where: `app/services/drift.py:233` (`"month": "ME"`).
- What happens: `Series.dt.to_period("ME")` raises on pandas 2.3.3, and `_build_windows` swallows
  the error and returns the empty result. `auto` chooses months for logs that span 31 to 55 days
  or more than 210 days. Sepsis (575 days), BPIC2019 and the planted 240-day drift log all show
  0 windows and 0 drifts. With `day`, `week` or `50cases`, the same planted log detects the change
  at 2024-04-30.
- Evidence: PI::test_drift_month_and_auto_windows, PI::test_drift_auto_on_sepsis_has_windows.
- Fix: use `"M"` for periods, and stop turning the exception into an empty result. Size S.

**A-202 (high). Bottlenecks blame the activity before the wait.**
- Where: `app/services/bottleneck.py:29` and the Rust path, `case_explorer.get_activity_detail`,
  insights block 2, the report table, and the "Activity Duration (Top 10)" and "Avg Duration"
  labels on `frontend/src/pages/BottlenecksPage.tsx:205,230`.
- What happens: an activity's "duration" is the gap from that event to the next one. On the
  planted log the 5-day wait sits between B and C. `waiting_times` ranks B to C first, but
  `bottlenecks` flags B as critical and insights says '"B" is your biggest bottleneck', while the
  waiting-time insight in the same response says to check capacity at C. End activities drop out
  of the list: the running example shows 6 of 8 activities. On the running example "decide"
  averages 244,933 s, which is the mean gap to its successor.
- What should happen: with completion timestamps only, the gap belongs to the next activity, or
  the label says "time until the next activity".
- Evidence: P::test_bottleneck_activity_is_the_one_that_waits, P::test_bottleneck_duration_is_gap_to_next_event.
- Fix: charge the gap to the target activity, or rename the field and the labels. Size M.

**A-203 (medium). Queue mining counts each gap twice and invents service time.**
- Where: `app/services/queue_mining.py:210,255,303`.
- What happens: the B to C gap is both B's `processing_s` (5 days) and C's wait (5 days). Wait
  plus processing comes to 878,460 s for a 439,200 s case. B, which only bob does and which never
  queues, is "saturated" at utilization 0.999. End activities get a made-up 60 s of processing.
- Evidence: P::test_queue_mining_does_not_double_count_gaps.
- Fix: use start timestamps when the log has them, and otherwise say the split is unavailable.
  Size M.

**A-204 (high, same root cause as A-301).** The four-eyes insight reports compliant cases as
violations: "Four-eyes violations: 7 cases" on a log with 3, and "24 of 24 cases (100.0%)",
critical, on a log with none (`app/services/mining/insights.py:679`, through `org_mining.py:281`).
Evidence: PI::test_insights_four_eyes_counts_violations,
PI::test_insights_no_four_eyes_claim_without_violations. Fix: see A-301.

**A-205 (medium). The variant-spread insight calls the most frequent variant the fastest.**
- Where: `insights.py:176` (`fast = variants[0]`).
- What happens: "fastest takes 10.0d, a 4.0x difference". The real fastest variant takes 1 hour,
  a 960x difference.
- Evidence: PI::test_insights_duration_spread_uses_fastest_variant.
- Fix: use the minimum `avg_duration`. Size S.

**A-206 (medium). The split-half drift insight reads unfinished cases as a speed-up.**
- Where: `insights.py:710`.
- What happens: on a stationary process (every complete case takes 30 days) cut off before the
  last cases finish, it says "Process is getting faster over time ... 16.8d vs 30.0d, a 44%
  shift". On sepsis the same computation gives -37%.
- Evidence: PI::test_insights_no_drift_claim_from_incomplete_trailing_cases.
- Fix: exclude cases still open at the end of the extract, or say the shift may be an artefact.
  Size M.

**A-207 (low). An empty log raises a critical conformance alarm.**
- Where: `insights.py:273`.
- What happens: "Low process conformance (0%)", critical, "0% of cases deviate".
- Evidence: PI::test_insights_empty_log_has_no_conformance_alarm.
- Fix: skip the block at 0 cases. Size S.

**A-208 (medium). Case overlap is labelled as concurrency over time.**
- Where: `app/services/mining/performance.py:281`; `frontend/src/components/AnalysisHub/CaseOverlap.tsx:27-43`;
  `insights.py:365`.
- What happens: the numbers are pm4py's per-case counts of overlapping cases, the case included.
  The UI says "Max/Avg Concurrent Cases ... over time", but the x-axis is the case index. On the
  planted log the true peak concurrency is 6 and the API says 11. Insights says "typically
  handles 10 cases simultaneously" when the true average is about 4.5. A-014 adds that Rust
  computes something else again.
- Evidence: P::test_case_overlap_peak_is_true_concurrency, P::test_case_overlap_matches_pm4py_per_case_count.
- Fix: compute work in progress over time, or relabel. Size M.

**A-209 (medium). Three endpoints truncate without saying so.**
- Where: the dotted chart caps at 10,000 events (`app/services/mining/case_explorer.py:177`), and
  `DottedChartPage.tsx:213` shows "Events: 10,000" next to the full case count. The performance
  spectrum (`app/api/mining.py:1706`, `limit=100`) keeps the first 100 case ids in string order.
  The timeline caps at 5,000 events, and `AnimationController` ignores `total_events`.
- Evidence: P::test_dotted_chart_discloses_truncation, P::test_performance_spectrum_discloses_truncation.
- Fix: return totals and `truncated`, show "N of M", and sample by time. Size S.

**A-210 (low). Activity names containing "/" can't be opened in activity detail.**
- Where: GET /mining/activity-detail/{id}/{activity} (`mining.py:1207`). The encoded `%2F` is
  decoded before routing, so the route returns 404.
- Evidence: P::test_activity_detail_name_with_slash.
- Fix: `{activity_name:path}` or a query parameter. Size S.

**A-211 (medium). Case list, case detail and two fallbacks scramble tied events.**
- Where: `case_explorer.py:45,83`; `app/services/mining/discovery_views.py:320` (rework
  fallback) and `:388` (spectrum).
- What happens: these re-sort each case with an unstable sort. With more than 16 tied rows
  (date-only ERP extracts), "Item 15" shows before "Item 05". The parity run shows the same
  effect in the rework and edge-statistics fallbacks on sepsis.
- Evidence: P::test_cases_keep_file_order_for_many_tied_events,
  P::test_case_detail_keeps_file_order_for_many_tied_events; RP.
- Fix: drop the re-sort or pass `kind="stable"` (A-004 family). Size S.

**A-212 (medium). The CSV export of variants loses the path.**
- Where: `mining.py:1868,1895`. The `activities` list is skipped when rows are written. This is
  the Variants page's export button. Excel keeps the path.
- Evidence: PI::test_csv_export_variants_includes_the_path.
- Fix: join the list with " → ". Size S.

**A-213 (low). Export with `analysis=features` returns 500.**
- Where: `mining.py:1880,1926` call `mining_engine.extract_features`, which doesn't exist.
  API only; no UI caller.
- Evidence: PI::test_export_features.
- Fix: call `get_features`. Size S.

**A-214 (medium). The HTML report doesn't escape names.**
- Where: `app/api/mining_reports.py:474,503,520`.
- What happens: an activity named `<b>Pay</b>` renders as markup.
- Evidence: PI::test_report_escapes_activity_names.
- Fix: `html.escape` every value. Size S. For the security track: `ProcessViewPage.tsx:315` opens
  the report from a blob URL, which shares the app's origin; unverified in a browser.

**A-215 (low). Data quality only sees the cleaned frame.**
- Where: `app/services/data_quality.py`; the loader drops blank case ids
  (`app/services/ingestion.py:329`) and sorts first.
- What happens: 3 of 10 rows with blank case ids score 100 with `total_events` 7. Events out of
  order in the file are never reported. Insights block 23 has the same blind spot.
- Evidence: P::test_quality_reports_rows_dropped_by_the_loader, P::test_quality_reports_events_out_of_file_order.
- Fix: record dropped and reordered rows at load time. Size M.

**A-216 (polish).** The Excel export rejects `analysis=statistics` and `analysis=insights`
(HTTP 400), which the CSV export accepts (`mining.py:1906`). Evidence: a manual probe. Fix: one
list for both. Size S.

### Organisation, prediction and simulation (A-3xx)

Evidence keys: O = `test_analytics_org.py`, PR = `test_analytics_predict.py`. Generators:
`ground_truth/org.py`. "No UI caller" means grep finds no caller in `frontend/src`, the AI tools
or MCP (exists but hidden).

**A-301 (high). Four-eyes reports the compliant cases as violations.**
- Where: POST /mining/four-eyes; `app/services/mining/org_mining.py:278-285` calls
  `pm4py.filter_four_eyes_principle` with the default `keep_violations=False`, which keeps the
  cases that satisfy the rule. Insights uses the same call (A-204).
- What happens: on the planted log (3 of 10 cases violate) it returns `violating_cases: 7` and an
  empty `violations` list. On the stack's running example it returns 6 of 6; the hand-checked
  answer is 0. `FourEyes.tsx:118-162` shows "Violation Rate 70%" in red next to "No violations
  found. The four-eyes constraint is satisfied."
- What should happen: 3 cases (c000 and c001 by eve, c002 by mallory).
- Evidence: O::test_four_eyes_finds_planted_violations, O::test_four_eyes_running_example_has_no_violations.
- Fix: `keep_violations=True`, or intersect each case's resources for the two activities. Size S.

**A-302 (medium). Org roles is always empty.**
- Where: `org_mining.py:197-205`. pm4py 2.7.22.4 returns `Role` objects; the parser accepts only
  2-tuples and drops them all.
- What happens: the stack returns `{"roles": []}` on the running example; the UI shows "No roles
  detected". pm4py finds {A, D}: alice, {B}: bob and {C}: carol on the handover log.
- Evidence: O::test_org_roles_match_pm4py.
- Fix: read the Role attributes. Size S.

**A-303 (medium). Compare splits events, not cases.**
- Where: `app/services/mining/discovery_views.py:422-423`.
- What happens: an attribute stored only on a case's first event (like sepsis "diagnose") leaves
  one event per case in each group: 0 edges and `avg_duration: null`.
- Evidence: O::test_compare_by_case_attribute_on_first_event.
- Fix: pick case ids first, then keep all their events. Size S.

**A-304 (medium). Digital-twin returns 500 whenever Rust is loaded, which is production.**
- Where: `app/services/mining/advanced_discovery.py:303-338`. `sorted_df` is only assigned in the
  Python branch.
- What happens: the stack returns 500 `UnboundLocalError ... 'sorted_df'`. The venv passes.
- Evidence: O::test_digital_twin_with_rust_transitions; the stack response.
- Fix: always build `sorted_df`. Size S.

**A-305 (low). Compare edges use sanitised ids that match no node.**
- Where: compare edges come from `discovery.py:41` (`_sanitize_id`), nodes keep raw names.
- Evidence: O::test_compare_edges_reference_node_ids.
- Fix: map edges back to labels. Size S.

**A-306 (medium). /simulate reports a change when nothing changed.**
- Where: `app/services/mining/simulation.py:47-61`.
- What happens: "original" comes from the full log and "simulated" from a `num_traces` sample.
  With no modifications the test log shows -6.83%, and `case_count_change` reports the sample
  size. The docstring, the request schema and `SimulationPage.tsx:173` say "Petri net playout";
  the code samples real traces.
- Evidence: PR::test_simulate_without_changes_is_zero_when_sampling.
- Fix: compute the baseline on the same sample, and fix the copy. Size S.

**A-307 (low). Two simulation modifications use opposite definitions of an activity's duration.**
- Where: `simulation.py`, `_apply_remove_activity` (gap before) against `_apply_duration_scale`
  (gap after).
- What happens: removing C on the bottleneck log saves 5 days instead of C's 1 hour.
- Evidence: PR::test_simulate_remove_uses_same_duration_as_scale.
- Fix: one convention. Size S.

**A-308 (medium, no UI caller). Monte-carlo bands are always 0.**
- Where: `app/api/mining.py:1104-1108` reads keys that `run_simulation` doesn't return, and
  jitters with an unseeded `random.gauss`.
- Evidence: PR::test_monte_carlo_bands_are_populated.
- Fix: read the real keys and seed the generator. Size S.

**A-310 (low). The two handover views use different definitions.**
- Where: `/mining/sna?network_type=handover` counts alice to alice and returns fractions of all
  consecutive pairs (pm4py). `/mining/social-network` skips self-handovers and returns counts.
- Evidence: O::test_handover_definition_is_consistent_between_views.
- Fix: one definition, or label both. Size S.

**A-311 (medium, no UI caller). Counterfactual never suggests an edit.**
- Where: `app/services/counterfactual.py:236-244`. The reference model is mined from the same log,
  so every trace already fits.
- What happens: all 6 running-example cases, and a planted case that skips B, come back "already
  conformant".
- Evidence: O::test_counterfactual_repairs_rare_deviation.
- Fix: accept a reference model, or use a noise-filtered one. Size M.

**A-312 (low). Decision rules miss splits that never rejoin.**
- Where: `advanced_discovery.py:234-285`. An XOR split on amount > 1000 with no rejoin gives no rule.
- Evidence: O::test_decision_rules_find_split_without_rejoin.
- Fix: label the branch taken at split points. Size M.

**A-313 (low). Feature export types and naming.**
- Where: `advanced_discovery.py:450-460`. Numbers come back as strings ("5.0"), and `cost:total`
  is the last event's cost, not the case total.
- Evidence: O::test_features_are_numbers, O::test_features_cost_total_is_case_total.
- Fix: cast numpy scalars, and aggregate or rename the cost column. Size S.

**A-315 (low). The root-cause page claims more than it computes.**
- Where: `RootCausePage.tsx:81,309-310`. The page mentions resources, SLA breaches and
  significance testing; the code excludes the resource column (`root_cause.py`, STANDARD_COLS),
  analyses duration only and tests nothing on categorical factors.
- Evidence: O::test_root_cause_considers_resource.
- Fix: change the copy, or add the analysis. Size S.

**A-316 (high). The DES baseline is about 24 times slower than the real log.**
- Where: `app/services/simulation_des.py:140-218`.
- What happens: the gap to the next event (waiting plus work) is used as service time on one
  capacity-1 resource per activity. On the bottleneck log the baseline averages 10.6M s per case
  against 439,200 s observed, and throughput is 0.2 cases a day against 1. `DESPanel.tsx` only
  shows "vs baseline", never the observed value.
- Evidence: PR::test_des_baseline_reproduces_observed_cycle_time.
- Fix: separate work from waiting, calibrate the baseline against the log, and show observed next
  to simulated. Size L.

**A-317 (medium). An empty DES scenario reports a change.**
- Where: `simulation_des.py:285-295`. The scenario uses seeds i and the baseline i+1000.
- What happens: an empty scenario shows -6.3%.
- Evidence: PR::test_des_empty_scenario_has_no_delta.
- Fix: common random numbers, and show the spread. Size S.

**A-318 (high). Predictions never use a case's latest event.**
- Where: `app/services/predictive.py:73-91` (prefixes run 1 to n-1; single-event cases are
  dropped) and `:1032-1040`.
- What happens: cases-at-risk scores an open [A, Slow] case as [A]. Certain breaches score 0.40 to
  0.59, none reaches the default 0.7, `elapsed_seconds` reads 0 after 4 hours, and cases with one
  event so far are never scored. Remaining time, outcome and next activity share the off-by-one.
- What should happen: score [A, Slow] and flag every such case at 0.9 or more.
- Evidence: PR::test_cases_at_risk_flags_certain_breaches, PR::test_remaining_time_scores_current_state.
- Fix: score the full observed prefix (training can keep n-1) and measure elapsed time at
  `as_of`. Size M.

**A-319 (medium). The SHAP card explains a different number than the list shows.**
- Where: `predictive.py:1124-1250` (`explain_case`). It uses the full-data model's in-sample
  probability and the full log's latest prefix, ignoring `as_of`; the list uses out-of-fold
  scores on the truncated prefix.
- What happens: for case n002 the list says 0.307 and the card 0.440.
- Evidence: PR::test_explain_matches_listed_risk, PR::test_explain_matches_cases_at_risk_prefix.
- Fix: the same prefix, `as_of` and probability in both. Size M.

**A-320 (low). Model health always shows "no AUC".**
- Where: `CasesAtRiskPage.tsx:41-47` reads `metrics.auc`, `mae` and `accuracy`; the API returns
  `validation_auc` and `validation_mae_seconds`.
- Evidence: PR::test_model_health_metric_keys_match_ui.
- Fix: map the keys. Size S.

**A-321 (low). The UI allows 10,000 simulated traces and the API accepts 5,000.**
- Where: `SimulationPage.tsx:167-173` against `app/schemas/simulation.py` (`le=5000`). 10,000
  returns 422.
- Evidence: PR::test_simulate_accepts_the_ui_maximum.
- Fix: one limit. Size S.

**A-322 (medium). Cases-at-risk uses a hidden past cutoff.**
- Where: `predictive.py:891-917` defaults `as_of` to the 0.6 quantile of case end times;
  `CasesAtRiskResponse` (`mining.py:2146-2152`) has no `as_of`.
- What happens: on a historical log the page says "live SLA-breach prediction" and "open cases",
  but they are open at a past date the user never sees.
- Evidence: PR::test_cases_at_risk_reports_the_cutoff_it_used.
- Fix: return the cutoff and show it. Size S.

**A-323 (polish).** The causal map copy ("What actually causes slowdowns", `CausalMapPage.tsx:252`,
and "true cause-effect" in the docstring) doesn't mention DirectLiNGAM's assumptions (linear,
non-Gaussian, no hidden confounders). The page does carry a "treat it as a hypothesis" card.
Fix: soften the copy. Size S.

**A-324 (polish).** Suffix prediction adds 1 to `unique_activities_so_far` on every step, even
when the activity repeats (`predictive.py`, suffix unroll). Fix: track the prefix's set. Size S.

Also noted, out of scope: the running example's empty first CSV header becomes an `Unnamed: 0`
column that reaches the analytics as an attribute (an ingestion issue).

### OCEL (A-4xx)

Evidence keys: T = `test_analytics_ocel.py`, S = `test_analytics_ocel_samples.py`. Helpers:
`analytics_ocel_support.py`, which includes a file-backed sync database so the disk-reload and
write-back paths run as in production.

**A-401 (medium). Temporal summary counts distinct timestamps, not events.**
- Where: `app/api/ocel.py:1395` (`pm4py.ocel_temporal_summary`).
- What happens: "Events by hour" and "Events by day" show 28,391 of 35,372 events on
  container_logistics (19.7% missing) and 172 of 190 on order management.
- Evidence: T::test_temporal_summary_counts_every_event, S::test_temporal_summary_totals_equal_event_count.
- Fix: count `ocel.events["ocel:timestamp"]` directly. Size S.

**A-402 (medium). The temporal activity timeline counts event-object links.**
- Where: the activity-timeline loop after `ocel.py:1395`.
- What happens: it sums to 74,272 against 35,372 events on container_logistics, and to 363
  against 190 on order management. The planted "Create Order" shows 5 instead of 2.
- Evidence: T::test_temporal_activity_timeline_counts_events, S::test_temporal_activity_counts_match_events.
- Fix: group `ocel.events` by activity. Size S.

**A-403 (medium). Object interactions count each type pair twice and include same-type pairs.**
- Where: `ocel.py:764`; `ObjectInteractionsPanel.tsx:30` then doubles one triangle of the grid.
- What happens: the planted log has 6 cross-type pairs; the endpoint reports (order, item) 5,
  (item, order) 5, and a total of 16. Container_logistics reports 175,636, and the top insight
  reads "Container ↔ Container 40,412".
- Evidence: T::test_object_interactions_count_each_pair_once.
- Fix: one orientation per pair, same-type pairs halved or dropped, and a stated unit. Size S.

**A-404 (medium). Activity x object type averages are rounded and skip events without the type.**
- Where: `ocel.py:1020`.
- What happens: Create Order shows 2 items per event (truth 1.5); Ship shows 2 (truth 1.0, as
  one Ship event has no item). The footnote promises the average per event execution.
- Evidence: T::test_activity_object_type_averages.
- Fix: average over every event of the activity, with 0 for missing types, as floats. Size S.

**A-405 (high). State-aware ignores OCEL 2.0 object attribute changes.**
- Where: `app/services/ocel_state_aware.py:124` reads only `ocel.objects`; pm4py keeps attribute
  changes in `ocel.object_changes`.
- What happens: only initial states come out. The planted change new to invoiced is missed;
  on container_logistics 5,136 Status changes are ignored.
- Evidence: T::test_state_aware_sees_object_attribute_changes.
- Fix: build the state history from `object_changes`. Size M.

**A-406 (low). State-aware "annotated events" counts event-object links.**
- Where: `ocel_state_aware.py:297`. The planted log reports 13 for 8 events.
- Evidence: T::test_state_aware_annotated_events_counts_events.
- Fix: count distinct event ids. Size S.

**A-407 (medium). A state-aware persist leaves cached OCEL results stale.**
- Where: `ocel.py`, `_persist_enriched_ocel_sync` (no cache clear).
- What happens: afterwards the summary lists the old activities while the OC-DFG shows the new
  synthetic state nodes.
- Evidence: T::test_state_aware_persist_refreshes_cached_results.
- Fix: `cache_clear_event_log(ocel_id)` after the write. Size S.

**A-408 (high). State-aware rewrites the uploaded file on every click.**
- Where: `ocel.py:2319` (`persist` defaults to true); `frontend/src/api/ocel.ts:140` never sends it.
- What happens: each run adds the synthetic events again. The planted log grows from 9 to 14
  to 19 events on disk.
- Evidence: T::test_state_aware_persist_is_idempotent.
- Fix: default to false, write to a derived log, and skip events that are already synthetic.
  Size M.

**A-409 (low). The objects graph loses direction for descendant and inheritance graphs.**
- Where: `ocel.py:1267` sorts each type pair. o1 (order) to inv1 (invoice) comes back reversed.
- Evidence: T::test_objects_graph_keeps_direction.
- Fix: don't sort pairs for directed graph types. Size S.

**A-410 (low). Connected components count attribute-change records as nodes.**
- Where: `ocel.py:1524` (`convert_ocel_to_networkx` adds `@@change` nodes). The planted largest
  component is 11 instead of 10; container_logistics gains 5,136 change nodes.
- Evidence: T::test_connected_components_sizes.
- Fix: build the graph from relations only. Size S.

**A-411 (medium). Narrate caches the no-LLM placeholder for 12 hours.**
- Where: `app/api/ocel_improvements.py:784`; GET /report triggers it too.
- What happens: after an admin configures an LLM, the narrative keeps returning the placeholder,
  which also dumps the raw prompt JSON.
- Evidence: T::test_narrate_not_cached_while_llm_missing.
- Fix: cache only when `llm_configured` is true. Size S.

**A-412 (medium). OPerA tells users to `pip install ocpa`, which breaks OCEL 2.0 reading.**
- Where: `ocel.py:2705` and `OPeraPerformancePanel.tsx:76`; the conflict is noted in
  `backend/requirements.txt:107`.
- What happens: ocpa pins pm4py 2.2.32, which can't read OCEL 2.0, so following the advice
  breaks the whole OCPM page.
- Evidence: T::test_opera_501_does_not_recommend_breaking_install.
- Fix: say it isn't available in this build. Size S.

**A-413 (high). Flatten returns 500 for OCELs uploaded from the OCPM page and for conversions.**
- Where: `frontend/src/api/ocel.ts:33` sends no `project_id`; `ocel.py:1697` then creates an
  event log with `project_id = None`, which violates NOT NULL.
- Evidence: T::test_flatten_after_ocpm_page_upload.
- Fix: send the project, attach conversions to the source log's project, and return a clean 400
  otherwise. Size M.

**A-414 (medium). OCPM-page uploads and conversions live only in process memory.**
- Where: `ocel.py:213,317` (`_ocel_owners`) and the 50-entry `_ocel_store`.
- What happens: 404 after a restart, an eviction, or on a second worker.
- Evidence: T::test_ocpm_page_upload_survives_restart.
- Fix: persist them as event logs with a file on disk. Size M.

**A-415 (high, security; for the security track). POST /ocel/convert has no project access check.**
- Where: `ocel.py:243`.
- What happens: any signed-in user can convert another tenant's log and read its activities and
  counts. The test's outsider gets 200.
- Evidence: T::test_convert_requires_access_to_the_source_log.
- Fix: load the log through `_load_event_log_and_df` with the user. Size S.

**A-416 (high, same root cause as A-001, counted there).** Every OCEL route except
connected-components runs pm4py inline. The event loop stalls 3.42 s during the container OC-DFG
in the venv; the improvement report takes 26.5 s there. On the stack the cold OC-DFG takes 5.3 s
when quiet and timed out after 120 s under load. Evidence: S::test_ocdfg_does_not_block_the_event_loop,
`ocel_timing.jsonl`. Fix: see A-001, plus a background job for the improvement report.

**A-417 (low). OCEL objects are stored and shown as "cases".**
- Where: `ocel.py:204`, `app/api/event_logs.py:238`, `ProjectDetailPage.tsx:275,544`,
  `CommandPalette.tsx:360`.
- What happens: the project page shows "13,882 cases" for container_logistics, and the project's
  total cases adds objects to real cases.
- Fix: label them objects and leave them out of case totals. Size S.

**A-418 (medium). OC-DFG edge frequency counts distinct objects, while nodes count events.**
- Where: `ocel.py:619` (`unique_objects`).
- What happens: order "Pick Items to Pack Items" is 20 on the OC-DFG and 32 on the flattened
  map. Every Truck edge on container_logistics shows 6, where the flattened Truck map has 8,559
  "Load Truck to Load Truck" transitions.
- Evidence: S::test_ocdfg_edges_match_flattened_map.
- Fix: count per-object traversals, or label the edges as objects. Size S.

Fork notes: the shared backend restarted at 19:15:01 UTC during this run (RestartCount 2, not an
OOM kill, cause unknown). OCEL uploads made for this audit are in my project
fabadc89-24bf-4043-8001-6d3cd4153c09 and are safe to delete with it.

### Competitive and analytics routers (A-5xx)

Evidence keys: C = `test_analytics_competitive.py`, CA = `test_analytics_competitive_analytics.py`.
`analytics_competitive_fake_accel.py` is a numpy copy of the Rust `compute_transitions`
contract, so the accelerated path can be tested in the venv.

**A-501 (high). The transition cache can return another frame's data.**
- Where: `app/services/transition_cache.py:70` (`key = id(df)`, with no check that the entry belongs
  to the frame). Affects whatif, automation-candidates, treemap, app-team-heatmap, bpmn-q,
  hierarchy, sustainability, agent-mining, `get_activity_detail` and `digital_twin_parameters`,
  on the Rust path only, which is what production runs.
- What happens: CPython reuses the addresses of freed objects, so a later frame can get a dead
  frame's durations and labels. With equal lengths the numbers are silently wrong, possibly with
  another log's activity labels; with unequal lengths it's a 500. In a loop replaying the request
  pattern (shallow copy of a cached frame, use, drop), 184 of 300 lookups returned stale data.
  Not reproduced through the ASGI client in 16 alternating calls.
- Evidence: C::test_transition_cache_survives_address_reuse (deterministic, `id` pinned).
- Fix: key on a weakref and check `ref() is df`, or cache per request. Size S.

**A-502 (low). Accelerated what-if averages case-ending events as 0 s of dwell.**
- Where: `app/api/process_analytics.py:108-113`.
- What happens: on the Rust path the last events get dwell 0 instead of NaN, so
  `activity_avg_dwell_seconds` is 1 hour instead of 2 in the planted log.
- Evidence: C::test_whatif_dwell_ignores_last_events_accelerated_path.
- Fix: NaN on `_t.is_last`, as `_add_dwell` does. Size S.

**A-503 (high). Automation ROI prices queue time as manual work.**
- Where: GET /competitive/automation-candidates; `AutomationRoiPage` ("≈ N hours of manual work",
  "money recoverable") and the What-if and automation view ("Hours saved", "Cost saved").
- What happens: "dwell" is the wall-clock gap to the next event. B's 5-day queue becomes 120
  hours of work per case: 2,520 hours and $126k on 30 cases.
- What should happen: processing time from start and complete events, or a label that says
  elapsed waiting time and doesn't price it as labour.
- Evidence: C::test_automation_candidates_formula.
- Fix: relabel now; use lifecycle or working-time data later. Size M.

**A-504 (medium). The readiness score ignores rework.**
- Where: `process_analytics.py:196` looks up `rework_rates.get(str(all_freqs.name))`, which is the
  string "frequency".
- What happens: rework never lowers the score behind the "Highest readiness" card; 100% rework
  should cost 25 points.
- Evidence: C::test_readiness_score_penalises_rework.
- Fix: look up by activity. Size S.

**A-505 (low, no UI caller). Cohort rework rate counts unknown case ids.**
- Where: `process_analytics.py:654`. 5 rework cases plus 5 unknown ids report 0.5 instead of 1.0.
- Evidence: C::test_cohort_significance_ignores_unknown_case_ids.
- Fix: intersect the cohorts with the log's case ids. Size S.

**A-506 (low). Inter-app "avg dwell" is only the last gap.**
- Where: `process_analytics.py:850-857`. It measures the last source event to the first target
  event (1 hour); the docstring and tooltip say time on the source app (3 hours).
- Evidence: C::test_inter_app_graph_dwell_is_time_on_source_app.
- Fix: measure from segment start, or relabel. Size S.

**A-507 (medium). `activity contains` behaves as equality.**
- Where: `app/services/filter_engine.py:229`. `activity contains "examine"` matches 0 cases
  instead of 6, with no warning.
- Evidence: C::test_filter_expression_activity_contains.
- Fix: `str.contains`. Size S.

**A-508 (medium). The sustainability methodology text contradicts the calculation.**
- Where: `app/services/sustainability.py:46-49`. The text says "work-in-progress time, not
  wall-clock"; the code bills the full wall-clock gap. In the planted log B gets 98.4% of all CO2
  from a 5-day queue.
- Evidence: CA::test_sustainability_basis_matches_calculation.
- Fix: change the text, or cap and use working time. Size S.

**A-509 (medium). People who do a case's last step are classed as bots.**
- Where: `app/services/ai/agent_mining.py:48-71`. Last events get 0 s, so someone who only does the
  final step (5 or more events) trips the speed rule and becomes "likely_bot", which also raises
  the automation ratio.
- Evidence: CA::test_agent_mining_closing_step_is_not_a_bot.
- Fix: exclude last events from the median. Size S.

**A-510 (low). Name patterns flag human teams as bots.**
- Where: `agent_mining.py:17` (`\bservice\b`, `automation`, `scheduler`). "Customer Service" becomes a bot.
- Evidence: CA::test_agent_mining_service_team_is_not_a_bot.
- Fix: narrower patterns, and require behaviour evidence too. Size S.

**A-511 (low). Agent-mining handoffs count steps that stay with one resource.**
- Where: `agent_mining.py:103-118`. One resource doing every step reports 46 handoffs.
- Evidence: CA::test_agent_mining_handoffs_need_a_change_of_hands.
- Fix: require `resource != next_resource`. Size S.

**A-512 (medium). The calendar heatmap buckets by UTC and doesn't say so.**
- Where: `app/api/analytics.py:470-471`; `CalendarHeatmap.tsx`.
- What happens: an office working 09:00 to 17:30 at +02:00 shows at 07 and 15. Off-hours share
  and peak hour shift for every non-UTC log, and with DST by season.
- Evidence: CA::test_calendar_heatmap_uses_local_time.
- Fix: keep the source offset or add a project time zone, and label the axis. Size M.

**A-513 (low). Text-to-widget reads keys that don't exist.**
- Where: `analytics.py:588-600` reads `case_count` and `rework_activities`. Variants come back as
  zeros and rework as empty. The UI only uses `kind`, but API callers get the data, and the
  conformance and bottleneck work behind it is wasted.
- Evidence: CA::test_text_to_widget_variants_counts, CA::test_text_to_widget_rework_counts.
- Fix: use the real keys, or stop computing data. Size S.

**A-514 (low). SQL sandbox times follow the server's time zone.**
- Where: `analytics.py:422`. DuckDB renders TIMESTAMPTZ and evaluates `hour()` in the host zone.
  The stack container runs in UTC, so it's right there; on a host with TZ set it is wrong.
- Evidence: CA::test_sql_sandbox_limit_and_timestamps (compares instants because of this).
- Fix: `SET TimeZone='UTC'` on the connection. Size S.

**A-515 (polish).** Automation-candidate fields don't match their names. `frequency` leaves out
occurrences that end a case (D, always last, is dropped), "variant breadth" is case coverage, and
the docstring's score formula includes a rate and a cost the code doesn't apply.
Evidence: C::test_automation_candidates_formula. Fix: rename or fix the docstring. Size S.

**A-516 (polish).** The benchmark `duration_percentile` is below/n, so with two logs the slowest
shows 50 and the fastest 0. Evidence: a probe on [966890, 439200]. Fix: n-1, or call it a rank.
Size S.

Inline work for A-001: all 11 competitive handlers in this scope and all 6 analytics handlers.
text-to-widget also runs conformance, bottlenecks and variants inline and discards them.

## What I could not do

- **Shared-stack timing of every endpoint.** Other agents kept the shared backend's single worker
  busy, so each endpoint took minutes. I stopped after 11 sepsis endpoints and measured the rest
  on the isolated copy of the same image. I didn't run BPIC2019 against the shared stack: its
  backend has a 3 GB memory limit, and the isolated run shows which endpoints would approach it.
- **A fresh BPIC2019 upload.** The 129 MB upload to my own project returned 504 after nginx's
  300 s timeout, under load (A-001). The BPIC2019 numbers use the existing log, which had no
  cached results when I started (checked with a Redis SCAN). The sepsis numbers use a fresh copy.
- **Conformance alignments on sepsis.** `method=auto` (alignments below 50k events) and the
  alignment PDF didn't finish. The first alignment thread used more than 10 minutes of CPU, so
  both are recorded as timeouts rather than timed.
- **Which batch detector is right on sepsis** (A-013): unverified.
- **The AI chat's tool answers.** The plan lists them; this track's brief scoped them out (MCP and AI
  tracks).
- **Email delivery.** Both report renderers were checked in-process; no SMTP send.
- **The client-path test** (fresh clone, `make up`, upgrade with data) was not part of this track's
  brief.

## Notes for other tracks

- **Stability (S-).** A-001 is also a stability problem: one heavy competitive, analytics or OCEL
  request stalls every user, uploads included (a 2 MB upload took 49.7 s, a 129 MB upload hit the
  300 s gateway timeout). One alignment thread makes a trivial request take 1 to 2 s through GIL
  contention. Conformance `auto` on a 15k-event log runs alignments for more than 10 minutes,
  and nothing cancels the thread after the client gives up. The isolated timing file records the
  backend's memory after each BPIC2019 call against the 3 GB limit.
- **Security (X-).** A-019: the legacy scheduled-report email skips the project's privacy config.
  A-214: the HTML report doesn't escape names, and it is opened from a same-origin blob URL. A-501:
  the transition cache keyed by `id(df)` can hand one request another frame's data, possibly
  another log's activity names.
- **MCP (M-).** Use the planted logs in `backend/tests/audit/ground_truth/synthetic.py` as graded
  ground truth; their expected answers are in each generator's `expected` dict. Known wrong
  tool answers: get_conformance differs from the page (A-003); get_insights inherits A-202,
  A-204 to A-207; get_rework and get_kpis use different units (A-020); get_bottlenecks promises
  `p95_duration`, which only the Rust path returns (A-012); get_dashboard and every widget ignore
  naive date filters (A-002).
- **UX (U-).** "Focus this variant" and other chips do nothing (A-007, screenshot in
  `scripts/analytics/`). The four-eyes card shows "Violation Rate 70%" next to "No violations
  found" (A-301). The log-skeleton wording is reversed (A-115). Model health always says "no AUC"
  (A-320). The dotted chart and performance spectrum truncate without saying so (A-209). The
  conformance page doesn't say the model came from the log (A-108).
- **Track 7.** Shared root causes worth one fix each: unstable timestamp sorts (A-004, A-102,
  A-211); four-eyes `keep_violations` (A-204, A-301); "duration means the gap to the next event"
  (A-202, A-307, A-503, A-508, A-509); self-discovered reference models (A-108, A-311,
  text-to-widget). Build the Rust wheel in CI before fixing anything that has a Rust path (A-009),
  or the fix will be tested on code production doesn't run.
