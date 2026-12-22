# Rust core optimization: report

Branch `feat/rust-core-opt`. This file is regenerated after every round by
`python backend/scripts/bench_opt.py --render` from `report.src.md` (the prose) and
`runs.jsonl` (every measurement, one JSON object per run).

## Where it ended

Nine rounds, 50 numbered changes, finished on 2026-12-22. "Before" is commit `bfc8a6a`,
"now" the tip of the branch. Every result the app returns is the same as before, apart
from the five bugs listed further down, whose results changed on purpose.

On the 9.6M-event log (BPIC 2019 six times over), the requests a user waits for:

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.ilp | bpic2019x6 | 8.87 s | 1.23 s | 7.2x | 8.87 s | 16.40 s | 2088 MB | 955 MB | 646 MB |
| conformance.footprints | bpic2019x6 | 5.83 s | 0.68 s | 8.5x | 5.83 s | 2.33 s | 2602 MB | 1217 MB | 629 MB |
| conformance.token_replay | bpic2019x6 | 12.10 s | 1.04 s | 11.7x | 12.10 s | 5.76 s | 2864 MB | 1253 MB | 627 MB |
| discovery.dfg | bpic2019x6 | 8.17 s | 0.75 s | 10.9x | 8.17 s | 2.49 s | 2214 MB | 1218 MB | 630 MB |
| discovery.inductive | bpic2019x6 | 11.60 s | 1.00 s | 11.6x | 11.59 s | 2.70 s | 2562 MB | 1286 MB | 617 MB |
| discovery.inductive_imf | bpic2019x6 | 11.58 s | 0.99 s | 11.7x | 11.58 s | 2.69 s | 2590 MB | 1287 MB | 628 MB |
| mining.bottlenecks | bpic2019x6 | 10.22 s | 2.25 s | 4.5x | 10.22 s | 3.88 s | 3638 MB | 2234 MB | 691 MB |
| mining.decision_rules | bpic2019x6 | 35.23 s | 2.59 s | 13.6x | 35.23 s | 4.71 s | 4534 MB | 1824 MB | 688 MB |
| mining.des_parameters | bpic2019x6 | 19.07 s | 7.54 s | 2.5x | 19.07 s | 10.32 s | 4513 MB | 3996 MB | 686 MB |
| mining.drift | bpic2019x6 | 168 s | 1.27 s | 131.5x | 168 s | 2.88 s | 3569 MB | 2063 MB | 691 MB |
| mining.insights | bpic2019x6 | 83.86 s | 8.58 s | 9.8x | 84.98 s | 11.36 s | 4933 MB | 2721 MB | 695 MB |
| mining.log_skeleton | bpic2019x6 | 14.80 s | 0.44 s | 33.5x | 14.80 s | 2.39 s | 2519 MB | 1212 MB | 648 MB |
| mining.ltl | bpic2019x6 | 35.41 s | 3.16 s | 11.2x | 35.40 s | 3.16 s | 3113 MB | 1100 MB | 641 MB |
| mining.root_cause | bpic2019x6 | 18.45 s | 1.86 s | 9.9x | 19.61 s | 4.44 s | 2770 MB | 1481 MB | 692 MB |
| mining.timed_declare | bpic2019x6 | gave up >180s | 1.16 s |  | gave up >180s | 2.77 s | gave up >180s | 2004 MB | 695 MB |

Files, and the two request families that round 9 timed for the first time:

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| mining.timed_declare | bpic2018 | 12.99 s | 0.18 s | 70.9x | 12.98 s | 0.28 s | 809 MB | 566 MB | 278 MB |
| mining.timed_declare | bpic2019 | 36.26 s | 0.20 s | 180.7x | 36.25 s | 0.42 s | 1370 MB | 527 MB | 309 MB |
| ocel.read | aoe2 | 17.13 s | 2.22 s | 7.7x | 16.74 s | 10.13 s | 4260 MB | 1219 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.10 s | 3.5x | 3.84 s | 3.51 s | 1142 MB | 570 MB | 104 MB |
| predict.next_activity | bpic2018 | gave up >180s | 136 s |  | gave up >180s | 953 s | gave up >180s | 4001 MB | 233 MB |
| predict.next_activity | bpic2019 | 33.25 s | 8.05 s | 4.1x | 34.32 s | 40.22 s | 1374 MB | 1049 MB | 262 MB |
| predict.open_cases | bpic2018 | 2.82 s | 2.86 s | 1.0x | 3.90 s | 3.92 s | 1609 MB | 1442 MB | 229 MB |
| predict.open_cases | bpic2019 | 52.59 s | 15.90 s | 3.3x | 67.09 s | 89.08 s | 1133 MB | 1090 MB | 264 MB |
| predict.outcome | bpic2018 | gave up >180s | 136 s |  | gave up >180s | 1030 s | gave up >180s | 2185 MB | 228 MB |
| predict.outcome | bpic2019 | 29.19 s | 7.66 s | 3.8x | 30.35 s | 37.61 s | 920 MB | 799 MB | 257 MB |
| xes.read | bpic2017 | 5.75 s | 0.66 s | 8.7x | 5.75 s | 3.77 s | 1426 MB | 422 MB | 105 MB |
| xes.read | bpic2018 | 21.83 s | 2.22 s | 9.8x | 21.83 s | 11.67 s | 5156 MB | 1321 MB | 105 MB |
| xes.write | bpic2017 | 5.40 s | 0.45 s | 11.9x | 4.99 s | 1.77 s | 2398 MB | 641 MB | 585 MB |
| xes.write | bpic2018 | 13.96 s | 1.20 s | 11.6x | 13.95 s | 5.53 s | 9254 MB | 2205 MB | 2031 MB |

In short:

- Discovery, token replay and footprints on 9.6M events went from 6 to 12 s each to about
  one second. Findings went from 84 s to under 9 s, drift detection from 168 s to 1.3 s,
  decision rules from 35 s to 2.6 s.
- A loaded log takes less than half the memory it did (1.9 GB to 0.8 GB at 9.6M events),
  and the peaks of most requests halved with it. Reading the BPIC 2018 XES file peaked at
  5.2 GB and peaks at 1.3 GB; writing it peaked at 9.3 GB and peaks at 2.2 GB.
- XES and OCEL files read and write 3 to 12 times faster.
- Timed Declare with four constraints on BPIC 2019 went from 36 s to 0.2 s. The
  predictive service trains its forests on several cores: 29 to 33 s down to 8 s on BPIC
  2019. On BPIC 2018, with its long traces, the same two calls ran past the 180 s limit
  before and take 136 s now, which is still the slowest thing measured here.
- Full alignment of the big logs runs into its time budget before and now. That is by
  design: the budget is what bounds it, and what improved is how many variants get
  aligned inside it.

Bugs fixed on the way (details under "Bugs fixed"): native functions panicked on a
missing case id or activity; DBSCAN clustering raised on a missing activity; the dotted
chart and the timeline raised on missing timestamps and on pandas string or categorical
columns; stochastic conformance gave a different fitness on every call; drift detection
listed different edges depending on the hash seed of the worker.

Not done (details under "Left undone"): the predictive service on logs with long traces,
the counterfactual route (17 s on BPIC 2019), the simulation-parameter miners (7.5 s and
5.3 s on 9.6M events), dotted chart, timeline and case list, and the parts that are
another library's time (scikit-learn's KMeans and trees, the LP solver of the aligner
and the ILP miner, gunzip). Round 9 was planned to cover more of these. It spent its time
on what a sweep of the untimed routes turned up instead, which was five to fifty times
slower than anything on the plan, and the work was stopped after that round.

## How the numbers are measured

Each number is one task on one log in a fresh Python process, one process at a time
(`backend/scripts/bench_opt.py`). Wall and CPU time cover the task only, not loading the
log or importing modules. CPU is user plus system time of the process, so CPU above wall
means several cores were busy. Peak RSS is the whole process, loaded log included; "RSS at
start" is what the process held right before the task, for scale.

A flat task gets its log the way the app does, from the parquet file `MiningEngine` keeps
next to an upload. Before this work that was `pd.read_parquet`; from section 26 on it is
the row-group reader. So "RSS at start" and every peak of a flat task dropped with that
section, by 0.1 GB on BPIC 2019 and 1.3 GB on the 9.6M-event log, whatever the task does.
The `load.sidecar` rows measure the load on its own.

"before" is commit `bfc8a6a`: `feat/rust-core` after the misc track merged, plus the fix
for the missing-activity panic. "now" is the tip of this branch at the last round. The
tasks are the ones of `bench_switch.py` (the calls the app makes), on sepsis (15k events),
BPIC 2019 (1.6M), BPIC 2018 (2.5M, long traces), BPIC 2019 x4 (6.4M) and x6 (9.6M), plus
XES and OCEL file reads and writes, the load of a log's parquet file, from round 7 on
eight request paths of `app/services/mining` (section 33) and from round 8 on eight more
engine methods (section 43).

A run is killed after 180 s and shown as "gave up". `conformance.alignment` gives the
aligner a 600 s budget, so on the big logs it runs into that limit by design, before and
now; `conformance.alignment_inline` is the same call with the 5 s budget a request gets,
so its wall time is the budget, and what changes is how many variants get aligned in it.

## End-to-end task times, before and now

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.cluster | bpic2018 | 6.74 s | 2.82 s | 2.4x | 25.41 s | 21.53 s | 795 MB | 633 MB | 227 MB |
| advanced.cluster | bpic2019 | 5.38 s | 1.51 s | 3.6x | 19.64 s | 15.28 s | 807 MB | 593 MB | 258 MB |
| advanced.cluster | bpic2019x4 | 5.67 s | 1.72 s | 3.3x | 20.24 s | 16.33 s | 1545 MB | 922 MB | 496 MB |
| advanced.cluster | bpic2019x6 | 6.60 s | 1.80 s | 3.7x | 19.90 s | 17.84 s | 2251 MB | 1146 MB | 630 MB |
| advanced.cluster | sepsis | 0.70 s | 0.48 s | 1.5x | 2.00 s | 1.75 s | 283 MB | 286 MB | 200 MB |
| advanced.correlation | bpic2018 | 0.44 s | 0.24 s | 1.8x | 0.44 s | 0.28 s | 519 MB | 352 MB | 233 MB |
| advanced.correlation | bpic2019 | 0.21 s | 0.06 s | 3.2x | 0.21 s | 0.19 s | 503 MB | 331 MB | 258 MB |
| advanced.correlation | bpic2019x4 | 0.76 s | 0.18 s | 4.2x | 0.76 s | 0.86 s | 1350 MB | 695 MB | 488 MB |
| advanced.correlation | bpic2019x6 | 1.29 s | 0.21 s | 6.0x | 1.29 s | 1.23 s | 2094 MB | 953 MB | 645 MB |
| advanced.correlation | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 197 MB | 201 MB | 201 MB |
| advanced.features | bpic2018 | 0.70 s | 0.26 s | 2.6x | 0.70 s | 0.30 s | 519 MB | 334 MB | 234 MB |
| advanced.features | bpic2019 | 0.54 s | 0.15 s | 3.5x | 0.54 s | 0.29 s | 537 MB | 354 MB | 259 MB |
| advanced.features | bpic2019x4 | 1.09 s | 0.25 s | 4.3x | 1.09 s | 0.94 s | 1361 MB | 701 MB | 495 MB |
| advanced.features | bpic2019x6 | 1.56 s | 0.29 s | 5.4x | 1.56 s | 1.32 s | 2073 MB | 948 MB | 640 MB |
| advanced.features | sepsis | 0.04 s | 0.03 s | 1.6x | 0.04 s | 0.03 s | 198 MB | 200 MB | 196 MB |
| advanced.ilp | bpic2018 | 20.03 s | 2.69 s | 7.5x | 20.03 s | 31.25 s | 648 MB | 549 MB | 231 MB |
| advanced.ilp | bpic2019 | 7.92 s | 1.21 s | 6.5x | 7.92 s | 15.36 s | 516 MB | 404 MB | 254 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | 1.19 s | 6.2x | 7.38 s | 14.17 s | 1364 MB | 705 MB | 499 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | 1.23 s | 7.2x | 8.87 s | 16.40 s | 2088 MB | 955 MB | 646 MB |
| advanced.ilp | sepsis | 0.60 s | 0.10 s | 6.0x | 0.60 s | 1.30 s | 204 MB | 250 MB | 200 MB |
| conformance.alignment | bpic2018 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | bpic2019 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | bpic2019x4 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | bpic2019x6 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | sepsis | 14.43 s | 4.94 s | 2.9x | 115 s | 39.11 s | 254 MB | 260 MB | 181 MB |
| conformance.alignment_inline | bpic2018 | 5.99 s | 5.20 s | 1.2x | 40.99 s | 40.31 s | 677 MB | 488 MB | 212 MB |
| conformance.alignment_inline | bpic2019 | 5.70 s | 5.21 s | 1.1x | 40.46 s | 40.20 s | 726 MB | 538 MB | 243 MB |
| conformance.alignment_inline | bpic2019x4 | 7.67 s | 5.59 s | 1.4x | 42.45 s | 41.36 s | 1605 MB | 1092 MB | 484 MB |
| conformance.alignment_inline | bpic2019x6 | 9.58 s | 6.02 s | 1.6x | 44.38 s | 42.52 s | 2544 MB | 1454 MB | 620 MB |
| conformance.alignment_inline | sepsis | 5.01 s | 4.82 s | 1.0x | 39.87 s | 38.14 s | 249 MB | 254 MB | 182 MB |
| conformance.footprints | bpic2018 | 1.15 s | 0.26 s | 4.4x | 1.15 s | 0.39 s | 589 MB | 375 MB | 208 MB |
| conformance.footprints | bpic2019 | 0.87 s | 0.16 s | 5.3x | 0.87 s | 0.35 s | 644 MB | 364 MB | 240 MB |
| conformance.footprints | bpic2019x4 | 3.69 s | 0.37 s | 9.8x | 3.69 s | 1.29 s | 1675 MB | 855 MB | 472 MB |
| conformance.footprints | bpic2019x6 | 5.83 s | 0.68 s | 8.5x | 5.83 s | 2.33 s | 2602 MB | 1217 MB | 629 MB |
| conformance.footprints | sepsis | 0.02 s | 0.01 s | 1.9x | 0.02 s | 0.02 s | 181 MB | 181 MB | 178 MB |
| conformance.token_replay | bpic2018 | 6.52 s | 0.61 s | 10.6x | 6.52 s | 3.28 s | 1175 MB | 655 MB | 209 MB |
| conformance.token_replay | bpic2019 | 4.55 s | 0.44 s | 10.3x | 4.55 s | 3.81 s | 670 MB | 485 MB | 240 MB |
| conformance.token_replay | bpic2019x4 | 8.43 s | 0.72 s | 11.7x | 8.42 s | 4.76 s | 1974 MB | 905 MB | 482 MB |
| conformance.token_replay | bpic2019x6 | 12.10 s | 1.04 s | 11.7x | 12.10 s | 5.76 s | 2864 MB | 1253 MB | 627 MB |
| conformance.token_replay | sepsis | 0.12 s | 0.02 s | 6.6x | 0.12 s | 0.14 s | 185 MB | 198 MB | 178 MB |
| discovery.alpha | bpic2018 | 1.49 s | 0.14 s | 10.8x | 1.49 s | 0.27 s | 554 MB | 343 MB | 221 MB |
| discovery.alpha | bpic2019 | 1.42 s | 0.13 s | 11.1x | 1.42 s | 0.32 s | 587 MB | 358 MB | 246 MB |
| discovery.alpha | bpic2019x4 | 5.63 s | 0.49 s | 11.4x | 5.63 s | 1.42 s | 1653 MB | 899 MB | 481 MB |
| discovery.alpha | bpic2019x6 | 11.70 s | 0.99 s | 11.8x | 11.70 s | 2.67 s | 2532 MB | 1286 MB | 625 MB |
| discovery.alpha | sepsis | 0.07 s | 0.01 s | 10.5x | 0.07 s | 0.01 s | 182 MB | 181 MB | 180 MB |
| discovery.dfg | bpic2018 | 0.85 s | 0.10 s | 8.8x | 0.85 s | 0.22 s | 506 MB | 313 MB | 211 MB |
| discovery.dfg | bpic2019 | 0.74 s | 0.11 s | 6.7x | 0.74 s | 0.33 s | 566 MB | 335 MB | 243 MB |
| discovery.dfg | bpic2019x4 | 3.30 s | 0.37 s | 8.9x | 3.30 s | 1.32 s | 1465 MB | 844 MB | 478 MB |
| discovery.dfg | bpic2019x6 | 8.17 s | 0.75 s | 10.9x | 8.17 s | 2.49 s | 2214 MB | 1218 MB | 630 MB |
| discovery.dfg | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.01 s | 182 MB | 180 MB | 179 MB |
| discovery.heuristic | bpic2018 | 1.48 s | 0.16 s | 9.2x | 1.48 s | 0.28 s | 558 MB | 332 MB | 210 MB |
| discovery.heuristic | bpic2019 | 1.36 s | 0.14 s | 9.7x | 1.36 s | 0.32 s | 577 MB | 351 MB | 239 MB |
| discovery.heuristic | bpic2019x4 | 5.43 s | 0.53 s | 10.3x | 5.43 s | 1.48 s | 1651 MB | 906 MB | 485 MB |
| discovery.heuristic | bpic2019x6 | 11.63 s | 1.10 s | 10.6x | 11.63 s | 2.78 s | 2542 MB | 1292 MB | 632 MB |
| discovery.heuristic | sepsis | 0.08 s | 0.01 s | 15.5x | 0.08 s | 0.01 s | 185 MB | 182 MB | 179 MB |
| discovery.inductive | bpic2018 | 1.63 s | 0.26 s | 6.3x | 1.63 s | 0.40 s | 558 MB | 361 MB | 209 MB |
| discovery.inductive | bpic2019 | 1.39 s | 0.19 s | 7.2x | 1.39 s | 0.43 s | 585 MB | 363 MB | 244 MB |
| discovery.inductive | bpic2019x4 | 5.49 s | 0.51 s | 10.7x | 5.49 s | 1.42 s | 1655 MB | 901 MB | 474 MB |
| discovery.inductive | bpic2019x6 | 11.60 s | 1.00 s | 11.6x | 11.59 s | 2.70 s | 2562 MB | 1286 MB | 617 MB |
| discovery.inductive | sepsis | 0.03 s | 0.01 s | 2.2x | 0.03 s | 0.03 s | 180 MB | 179 MB | 176 MB |
| discovery.inductive_imf | bpic2018 | 1.58 s | 0.28 s | 5.6x | 1.58 s | 0.41 s | 550 MB | 357 MB | 212 MB |
| discovery.inductive_imf | bpic2019 | 1.32 s | 0.20 s | 6.7x | 1.32 s | 0.39 s | 567 MB | 372 MB | 243 MB |
| discovery.inductive_imf | bpic2019x4 | 5.64 s | 0.55 s | 10.3x | 5.64 s | 1.58 s | 1705 MB | 911 MB | 479 MB |
| discovery.inductive_imf | bpic2019x6 | 11.58 s | 0.99 s | 11.7x | 11.58 s | 2.69 s | 2590 MB | 1287 MB | 628 MB |
| discovery.inductive_imf | sepsis | 0.02 s | 0.01 s | 2.3x | 0.02 s | 0.02 s | 186 MB | 185 MB | 183 MB |
| load.sidecar | bpic2018 | 0.11 s | 0.14 s | 0.8x | 0.21 s | 0.20 s | 387 MB | 278 MB | 107 MB |
| load.sidecar | bpic2019 | 0.13 s | 0.15 s | 0.8x | 0.33 s | 0.25 s | 463 MB | 335 MB | 107 MB |
| load.sidecar | bpic2019x4 | 0.46 s | 0.60 s | 0.8x | 1.08 s | 0.97 s | 1251 MB | 590 MB | 107 MB |
| load.sidecar | bpic2019x6 | 0.74 s | 0.91 s | 0.8x | 1.58 s | 1.49 s | 1917 MB | 780 MB | 107 MB |
| load.sidecar | sepsis | 0.03 s | 0.02 s | 1.3x | 0.08 s | 0.08 s | 176 MB | 179 MB | 107 MB |
| mining.batches | bpic2018 | 0.00 s | 0.00 s |  | 0.00 s | 0.00 s | 408 MB | 265 MB | 228 MB |
| mining.batches | bpic2019 | 1.71 s | 0.33 s | 5.1x | 1.71 s | 0.59 s | 723 MB | 463 MB | 259 MB |
| mining.batches | bpic2019x4 | 6.87 s | 1.31 s | 5.2x | 6.87 s | 2.35 s | 2134 MB | 1219 MB | 494 MB |
| mining.batches | bpic2019x6 | 8.03 s | 1.13 s | 7.1x | 8.03 s | 2.95 s | 2809 MB | 1319 MB | 634 MB |
| mining.batches | sepsis | 0.02 s | 0.01 s | 2.6x | 0.02 s | 0.01 s | 204 MB | 204 MB | 201 MB |
| mining.bottlenecks | bpic2018 | 2.16 s | 0.53 s | 4.0x | 2.16 s | 0.64 s | 954 MB | 653 MB | 277 MB |
| mining.bottlenecks | bpic2019 | 1.31 s | 0.37 s | 3.6x | 1.31 s | 0.55 s | 834 MB | 565 MB | 308 MB |
| mining.bottlenecks | bpic2019x4 | 5.47 s | 1.32 s | 4.1x | 5.46 s | 2.23 s | 2397 MB | 1560 MB | 540 MB |
| mining.bottlenecks | bpic2019x6 | 10.22 s | 2.25 s | 4.5x | 10.22 s | 3.88 s | 3638 MB | 2234 MB | 691 MB |
| mining.bottlenecks | sepsis | 0.02 s | 0.01 s | 1.4x | 0.02 s | 0.02 s | 250 MB | 254 MB | 249 MB |
| mining.case_overlap | bpic2018 | 0.34 s | 0.06 s | 5.2x | 0.34 s | 0.18 s | 539 MB | 370 MB | 280 MB |
| mining.case_overlap | bpic2019 | 0.38 s | 0.14 s | 2.7x | 0.38 s | 0.32 s | 623 MB | 435 MB | 310 MB |
| mining.case_overlap | bpic2019x4 | 1.50 s | 0.59 s | 2.5x | 1.50 s | 1.50 s | 1488 MB | 1028 MB | 543 MB |
| mining.case_overlap | bpic2019x6 | 3.12 s | 1.02 s | 3.1x | 3.12 s | 2.65 s | 2298 MB | 1449 MB | 703 MB |
| mining.case_overlap | sepsis | 0.01 s | 0.01 s | 0.8x | 0.01 s | 0.01 s | 254 MB | 254 MB | 253 MB |
| mining.dbscan | bpic2018 | 1.96 s | 1.69 s | 1.2x | 3.13 s | 2.70 s | 1900 MB | 1748 MB | 279 MB |
| mining.dbscan | bpic2019 | 3.26 s | 0.99 s | 3.3x | 3.90 s | 1.79 s | 1009 MB | 781 MB | 310 MB |
| mining.dbscan | bpic2019x4 | 12.52 s | 1.62 s | 7.7x | 13.15 s | 3.11 s | 3097 MB | 1921 MB | 544 MB |
| mining.dbscan | bpic2019x6 | 19.69 s | 2.10 s | 9.4x | 20.32 s | 3.99 s | 4038 MB | 2746 MB | 696 MB |
| mining.dbscan | sepsis | 0.14 s | 0.14 s | 1.0x | 0.14 s | 0.14 s | 281 MB | 282 MB | 251 MB |
| mining.dcr | bpic2018 | 2.09 s | 0.71 s | 2.9x | 2.09 s | 0.96 s | 618 MB | 443 MB | 229 MB |
| mining.dcr | bpic2019 | 0.45 s | 0.20 s | 2.3x | 0.45 s | 0.39 s | 579 MB | 370 MB | 262 MB |
| mining.dcr | bpic2019x4 | 1.18 s | 0.34 s | 3.4x | 1.18 s | 1.25 s | 1516 MB | 814 MB | 494 MB |
| mining.dcr | bpic2019x6 | 2.65 s | 0.58 s | 4.5x | 2.65 s | 2.23 s | 2226 MB | 1134 MB | 643 MB |
| mining.dcr | sepsis | 0.02 s | 0.01 s | 2.9x | 0.02 s | 0.01 s | 204 MB | 206 MB | 204 MB |
| mining.decision_rules | bpic2018 | 1.07 s | 0.02 s | 54.3x | 1.07 s | 0.12 s | 683 MB | 325 MB | 277 MB |
| mining.decision_rules | bpic2019 | 5.49 s | 0.71 s | 7.8x | 5.49 s | 0.97 s | 1012 MB | 513 MB | 306 MB |
| mining.decision_rules | bpic2019x4 | 23.01 s | 1.83 s | 12.6x | 23.00 s | 3.00 s | 2936 MB | 1288 MB | 541 MB |
| mining.decision_rules | bpic2019x6 | 35.23 s | 2.59 s | 13.6x | 35.23 s | 4.71 s | 4534 MB | 1824 MB | 688 MB |
| mining.decision_rules | sepsis | 0.54 s | 0.25 s | 2.1x | 0.54 s | 0.26 s | 288 MB | 278 MB | 249 MB |
| mining.declare | bpic2018 | 8.21 s | 0.79 s | 10.4x | 8.20 s | 1.04 s | 618 MB | 449 MB | 235 MB |
| mining.declare | bpic2019 | 1.06 s | 0.19 s | 5.5x | 1.06 s | 0.39 s | 598 MB | 372 MB | 264 MB |
| mining.declare | bpic2019x4 | 1.75 s | 0.36 s | 4.8x | 1.75 s | 1.30 s | 1502 MB | 823 MB | 504 MB |
| mining.declare | bpic2019x6 | 3.24 s | 0.61 s | 5.3x | 3.24 s | 2.25 s | 2216 MB | 1135 MB | 643 MB |
| mining.declare | sepsis | 0.10 s | 0.01 s | 9.6x | 0.10 s | 0.02 s | 204 MB | 200 MB | 197 MB |
| mining.des_parameters | bpic2018 | 4.66 s | 1.32 s | 3.5x | 4.65 s | 1.46 s | 968 MB | 816 MB | 280 MB |
| mining.des_parameters | bpic2019 | 2.91 s | 1.21 s | 2.4x | 2.91 s | 1.53 s | 995 MB | 880 MB | 311 MB |
| mining.des_parameters | bpic2019x4 | 12.13 s | 5.02 s | 2.4x | 12.13 s | 6.77 s | 2988 MB | 2736 MB | 549 MB |
| mining.des_parameters | bpic2019x6 | 19.07 s | 7.54 s | 2.5x | 19.07 s | 10.32 s | 4513 MB | 3996 MB | 686 MB |
| mining.des_parameters | sepsis | 0.05 s | 0.04 s | 1.3x | 0.05 s | 0.05 s | 258 MB | 267 MB | 251 MB |
| mining.drift | bpic2018 | 6.95 s | 0.23 s | 29.7x | 6.95 s | 0.34 s | 710 MB | 535 MB | 285 MB |
| mining.drift | bpic2019 | 28.13 s | 0.20 s | 140.9x | 28.12 s | 0.36 s | 807 MB | 538 MB | 310 MB |
| mining.drift | bpic2019x4 | 114 s | 0.84 s | 135.8x | 114 s | 1.71 s | 2296 MB | 1436 MB | 541 MB |
| mining.drift | bpic2019x6 | 168 s | 1.27 s | 131.5x | 168 s | 2.88 s | 3569 MB | 2063 MB | 691 MB |
| mining.drift | sepsis | 0.17 s | 0.01 s | 15.3x | 0.17 s | 0.01 s | 259 MB | 258 MB | 252 MB |
| mining.insights | bpic2018 | 15.77 s | 1.78 s | 8.8x | 15.76 s | 1.88 s | 1422 MB | 830 MB | 283 MB |
| mining.insights | bpic2019 | 10.80 s | 1.61 s | 6.7x | 11.87 s | 2.86 s | 1142 MB | 678 MB | 310 MB |
| mining.insights | bpic2019x4 | 46.63 s | 6.01 s | 7.8x | 47.77 s | 8.02 s | 3549 MB | 1903 MB | 537 MB |
| mining.insights | bpic2019x6 | 83.86 s | 8.58 s | 9.8x | 84.98 s | 11.36 s | 4933 MB | 2721 MB | 695 MB |
| mining.insights | sepsis | 0.34 s | 0.14 s | 2.5x | 0.34 s | 0.24 s | 262 MB | 284 MB | 254 MB |
| mining.log_skeleton | bpic2018 | 5.22 s | 0.04 s | 122.9x | 5.22 s | 0.22 s | 537 MB | 312 MB | 226 MB |
| mining.log_skeleton | bpic2019 | 2.88 s | 0.09 s | 32.6x | 2.88 s | 0.40 s | 622 MB | 350 MB | 263 MB |
| mining.log_skeleton | bpic2019x4 | 9.74 s | 0.21 s | 46.7x | 9.74 s | 1.35 s | 1681 MB | 841 MB | 492 MB |
| mining.log_skeleton | bpic2019x6 | 14.80 s | 0.44 s | 33.5x | 14.80 s | 2.39 s | 2519 MB | 1212 MB | 648 MB |
| mining.log_skeleton | sepsis | 0.06 s | 0.00 s |  | 0.06 s | 0.01 s | 196 MB | 199 MB | 198 MB |
| mining.ltl | bpic2018 | 1.39 s | 0.68 s | 2.1x | 1.39 s | 0.68 s | 671 MB | 373 MB | 228 MB |
| mining.ltl | bpic2019 | 5.72 s | 0.43 s | 13.4x | 5.72 s | 0.43 s | 697 MB | 342 MB | 259 MB |
| mining.ltl | bpic2019x4 | 23.43 s | 2.23 s | 10.5x | 23.43 s | 2.23 s | 2054 MB | 803 MB | 498 MB |
| mining.ltl | bpic2019x6 | 35.41 s | 3.16 s | 11.2x | 35.40 s | 3.16 s | 3113 MB | 1100 MB | 641 MB |
| mining.ltl | sepsis | 0.03 s | 0.00 s |  | 0.03 s | 0.00 s | 209 MB | 200 MB | 200 MB |
| mining.rework | bpic2018 | 6.09 s | 0.40 s | 15.2x | 6.08 s | 0.51 s | 1119 MB | 497 MB | 235 MB |
| mining.rework | bpic2019 | 1.02 s | 0.13 s | 7.7x | 1.02 s | 0.30 s | 671 MB | 427 MB | 253 MB |
| mining.rework | bpic2019x4 | 4.60 s | 0.50 s | 9.2x | 4.60 s | 1.39 s | 2006 MB | 1192 MB | 488 MB |
| mining.rework | bpic2019x6 | 8.66 s | 0.87 s | 10.0x | 8.66 s | 2.53 s | 3132 MB | 1722 MB | 639 MB |
| mining.rework | sepsis | 0.03 s | 0.01 s | 4.7x | 0.03 s | 0.01 s | 205 MB | 203 MB | 201 MB |
| mining.root_cause | bpic2018 | 0.12 s | 0.03 s | 3.4x | 0.12 s | 0.08 s | 521 MB | 325 MB | 278 MB |
| mining.root_cause | bpic2019 | 2.06 s | 0.33 s | 6.2x | 3.14 s | 1.62 s | 692 MB | 442 MB | 312 MB |
| mining.root_cause | bpic2019x4 | 9.04 s | 1.15 s | 7.9x | 10.21 s | 3.02 s | 1770 MB | 1067 MB | 553 MB |
| mining.root_cause | bpic2019x6 | 18.45 s | 1.86 s | 9.9x | 19.61 s | 4.44 s | 2770 MB | 1481 MB | 692 MB |
| mining.root_cause | sepsis | 0.12 s | 0.07 s | 1.6x | 0.12 s | 0.08 s | 249 MB | 255 MB | 251 MB |
| mining.temporal_profile | bpic2018 | 2.90 s | 0.46 s | 6.2x | 2.90 s | 0.60 s | 1002 MB | 392 MB | 232 MB |
| mining.temporal_profile | bpic2019 | 0.69 s | 0.31 s | 2.2x | 0.69 s | 0.59 s | 649 MB | 418 MB | 260 MB |
| mining.temporal_profile | bpic2019x4 | 2.79 s | 1.33 s | 2.1x | 2.79 s | 2.91 s | 1808 MB | 1017 MB | 495 MB |
| mining.temporal_profile | bpic2019x6 | 6.06 s | 2.83 s | 2.1x | 6.05 s | 5.58 s | 2762 MB | 1468 MB | 654 MB |
| mining.temporal_profile | sepsis | 0.01 s | 0.01 s | 1.3x | 0.01 s | 0.01 s | 203 MB | 195 MB | 193 MB |
| mining.timed_declare | bpic2018 | 12.99 s | 0.18 s | 70.9x | 12.98 s | 0.28 s | 809 MB | 566 MB | 278 MB |
| mining.timed_declare | bpic2019 | 36.26 s | 0.20 s | 180.7x | 36.25 s | 0.42 s | 1370 MB | 527 MB | 309 MB |
| mining.timed_declare | bpic2019x4 | 142 s | 0.69 s | 206.8x | 142 s | 1.60 s | 4500 MB | 1396 MB | 543 MB |
| mining.timed_declare | bpic2019x6 | gave up >180s | 1.16 s |  | gave up >180s | 2.77 s | gave up >180s | 2004 MB | 695 MB |
| mining.timed_declare | sepsis | 0.16 s | 0.00 s |  | 0.16 s | 0.01 s | 261 MB | 251 MB | 250 MB |
| mining.twin_parameters | bpic2018 | 2.80 s | 0.90 s | 3.1x | 2.80 s | 1.04 s | 1118 MB | 786 MB | 277 MB |
| mining.twin_parameters | bpic2019 | 1.96 s | 0.84 s | 2.3x | 1.96 s | 1.21 s | 1047 MB | 726 MB | 311 MB |
| mining.twin_parameters | bpic2019x4 | 7.41 s | 3.08 s | 2.4x | 7.41 s | 4.66 s | 3339 MB | 2088 MB | 543 MB |
| mining.twin_parameters | bpic2019x6 | 12.11 s | 5.29 s | 2.3x | 12.11 s | 8.09 s | 4992 MB | 2972 MB | 690 MB |
| mining.twin_parameters | sepsis | 0.06 s | 0.04 s | 1.6x | 0.06 s | 0.05 s | 272 MB | 260 MB | 251 MB |
| ocel.read | aoe2 | 17.13 s | 2.22 s | 7.7x | 16.74 s | 10.13 s | 4260 MB | 1219 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.10 s | 3.5x | 3.84 s | 3.51 s | 1142 MB | 570 MB | 104 MB |
| ocel.read | container-logistics | 0.17 s | 0.08 s | 2.0x | 0.17 s | 0.13 s | 151 MB | 136 MB | 104 MB |
| ocel.read | order-management | 0.01 s | 0.01 s | 1.1x | 0.01 s | 0.01 s | 106 MB | 106 MB | 104 MB |
| ocel.read | windows-events | 0.52 s | 0.13 s | 4.0x | 0.52 s | 0.34 s | 275 MB | 202 MB | 104 MB |
| ocel.write | aoe2 | 5.21 s | 1.55 s | 3.4x | 5.21 s | 8.93 s | 4260 MB | 2169 MB | 1072 MB |
| ocel.write | boston-food-inspections | 1.44 s | 0.66 s | 2.2x | 1.44 s | 1.95 s | 1142 MB | 662 MB | 493 MB |
| ocel.write | container-logistics | not run | 0.06 s |  | not run | 0.09 s | not run | 149 MB | 137 MB |
| ocel.write | order-management | not run | 0.00 s |  | not run | 0.00 s | not run | 107 MB | 107 MB |
| ocel.write | windows-events | 0.17 s | 0.07 s | 2.4x | 0.17 s | 0.27 s | 275 MB | 239 MB | 185 MB |
| org.handover | bpic2019 | 0.39 s | 0.08 s | 4.8x | 0.39 s | 0.29 s | 616 MB | 364 MB | 265 MB |
| org.handover | bpic2019x4 | 1.43 s | 0.24 s | 6.1x | 1.43 s | 1.32 s | 1843 MB | 835 MB | 491 MB |
| org.handover | bpic2019x6 | 3.15 s | 0.50 s | 6.3x | 3.14 s | 2.34 s | 2701 MB | 1198 MB | 633 MB |
| org.handover | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.01 s | 201 MB | 199 MB | 199 MB |
| org.roles | bpic2019 | 0.12 s | 0.03 s | 4.2x | 0.12 s | 0.11 s | 519 MB | 324 MB | 258 MB |
| org.roles | bpic2019x4 | 0.38 s | 0.07 s | 5.8x | 0.38 s | 0.40 s | 1417 MB | 618 MB | 498 MB |
| org.roles | bpic2019x6 | 0.57 s | 0.10 s | 5.7x | 0.57 s | 0.61 s | 2129 MB | 790 MB | 639 MB |
| org.roles | sepsis | 0.00 s | 0.00 s |  | 0.00 s | 0.01 s | 194 MB | 199 MB | 200 MB |
| org.working_together | bpic2019 | 0.51 s | 0.11 s | 4.9x | 0.51 s | 0.34 s | 650 MB | 357 MB | 259 MB |
| org.working_together | bpic2019x4 | 1.92 s | 0.30 s | 6.3x | 1.92 s | 1.40 s | 1803 MB | 830 MB | 486 MB |
| org.working_together | bpic2019x6 | 3.70 s | 0.69 s | 5.3x | 3.70 s | 2.42 s | 2696 MB | 1198 MB | 634 MB |
| org.working_together | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.01 s | 203 MB | 195 MB | 195 MB |
| predict.next_activity | bpic2018 | gave up >180s | 136 s |  | gave up >180s | 953 s | gave up >180s | 4001 MB | 233 MB |
| predict.next_activity | bpic2019 | 33.25 s | 8.05 s | 4.1x | 34.32 s | 40.22 s | 1374 MB | 1049 MB | 262 MB |
| predict.next_activity | bpic2019x4 | 56.70 s | 12.09 s | 4.7x | 57.80 s | 44.28 s | 3574 MB | 1345 MB | 494 MB |
| predict.next_activity | bpic2019x6 | 73.09 s | 15.92 s | 4.6x | 74.24 s | 47.73 s | 4917 MB | 1860 MB | 642 MB |
| predict.next_activity | sepsis | 4.12 s | 1.73 s | 2.4x | 5.08 s | 6.48 s | 387 MB | 405 MB | 200 MB |
| predict.open_cases | bpic2018 | 2.82 s | 2.86 s | 1.0x | 3.90 s | 3.92 s | 1609 MB | 1442 MB | 229 MB |
| predict.open_cases | bpic2019 | 52.59 s | 15.90 s | 3.3x | 67.09 s | 89.08 s | 1133 MB | 1090 MB | 264 MB |
| predict.open_cases | bpic2019x4 | 55.94 s | 18.47 s | 3.0x | 70.84 s | 91.88 s | 1958 MB | 1365 MB | 489 MB |
| predict.open_cases | bpic2019x6 | 66.67 s | 30.18 s | 2.2x | 85.71 s | 118 s | 3356 MB | 2954 MB | 646 MB |
| predict.open_cases | sepsis | 8.00 s | 3.69 s | 2.2x | 12.19 s | 15.10 s | 411 MB | 430 MB | 203 MB |
| predict.outcome | bpic2018 | gave up >180s | 136 s |  | gave up >180s | 1030 s | gave up >180s | 2185 MB | 228 MB |
| predict.outcome | bpic2019 | 29.19 s | 7.66 s | 3.8x | 30.35 s | 37.61 s | 920 MB | 799 MB | 257 MB |
| predict.outcome | bpic2019x4 | 37.65 s | 16.42 s | 2.3x | 38.82 s | 54.25 s | 2483 MB | 2029 MB | 506 MB |
| predict.outcome | bpic2019x6 | 43.59 s | 22.16 s | 2.0x | 44.75 s | 58.74 s | 3657 MB | 2735 MB | 641 MB |
| predict.outcome | sepsis | 3.73 s | 1.64 s | 2.3x | 4.71 s | 5.84 s | 305 MB | 310 MB | 201 MB |
| process_tree.imf | bpic2018 | 0.87 s | 0.17 s | 5.0x | 0.87 s | 0.28 s | 622 MB | 306 MB | 210 MB |
| process_tree.imf | bpic2019 | 0.62 s | 0.13 s | 4.8x | 0.62 s | 0.30 s | 650 MB | 347 MB | 246 MB |
| process_tree.imf | bpic2019x4 | 2.34 s | 0.26 s | 9.1x | 2.34 s | 1.13 s | 1829 MB | 805 MB | 475 MB |
| process_tree.imf | bpic2019x6 | 3.58 s | 0.34 s | 10.6x | 3.58 s | 1.62 s | 2737 MB | 1112 MB | 619 MB |
| process_tree.imf | sepsis | 0.01 s | 0.01 s | 1.4x | 0.01 s | 0.01 s | 179 MB | 186 MB | 186 MB |
| process_tree.pnml | bpic2018 | 0.81 s | 0.17 s | 4.8x | 0.81 s | 0.36 s | 618 MB | 310 MB | 211 MB |
| process_tree.pnml | bpic2019 | 0.57 s | 0.16 s | 3.5x | 0.57 s | 0.53 s | 633 MB | 349 MB | 246 MB |
| process_tree.pnml | bpic2019x4 | 2.03 s | 0.39 s | 5.2x | 2.03 s | 2.05 s | 1844 MB | 865 MB | 479 MB |
| process_tree.pnml | bpic2019x6 | 3.07 s | 0.50 s | 6.2x | 3.07 s | 2.93 s | 2778 MB | 1215 MB | 632 MB |
| process_tree.pnml | sepsis | 0.03 s | 0.02 s | 1.3x | 0.03 s | 0.03 s | 186 MB | 184 MB | 181 MB |
| xes.read | bpic2017 | 5.75 s | 0.66 s | 8.7x | 5.75 s | 3.77 s | 1426 MB | 422 MB | 105 MB |
| xes.read | bpic2018 | 21.83 s | 2.22 s | 9.8x | 21.83 s | 11.67 s | 5156 MB | 1321 MB | 105 MB |
| xes.write | bpic2017 | 5.40 s | 0.45 s | 11.9x | 4.99 s | 1.77 s | 2398 MB | 641 MB | 585 MB |
| xes.write | bpic2018 | 13.96 s | 1.20 s | 11.6x | 13.95 s | 5.53 s | 9254 MB | 2205 MB | 2031 MB |

## The optimizations

### 1. One encoding of the log per request, done in Rust (`36fe547`)

Every native function works on integer codes for case and activity. A discovery request
turned the two string columns into codes four or five times with pandas
(`astype("category")` or `factorize`), and that was 60 to 80% of its time: on BPIC 2019
the miners themselves took 30 to 100 ms of a 0.8 to 1.6 s request.

`log_factorize_str` (Rust) reads the Python str objects of a column in place, without
copying them, and returns the same codes pandas would: in order of first appearance, or
ranked in sorted order. A row whose string equals the previous row's costs one comparison,
so a column sorted by case hardly touches the hash table. `app/services/pm/encoding.py`
keeps the codes of one frame for the length of one service call (`with shared(df)`), so
discovery, durations, start and end activities and the DFG share them. Nothing is cached
after the call. A column that is not plain str (missing values, numbers, categoricals)
keeps the pandas path, which gives the same codes.

The same commit replaces the comparison sort every native function started with (events by
case, time, row) by one pass that checks whether the rows are already in order and a
counting sort by case when they are not.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| discovery.alpha | bpic2018 | 1.49 s | 0.14 s | 10.8x | 1.49 s | 0.27 s | 554 MB | 343 MB | 221 MB |
| discovery.alpha | bpic2019 | 1.42 s | 0.13 s | 11.1x | 1.42 s | 0.32 s | 587 MB | 358 MB | 246 MB |
| discovery.alpha | bpic2019x4 | 5.63 s | 0.49 s | 11.4x | 5.63 s | 1.42 s | 1653 MB | 899 MB | 481 MB |
| discovery.alpha | bpic2019x6 | 11.70 s | 0.99 s | 11.8x | 11.70 s | 2.67 s | 2532 MB | 1286 MB | 625 MB |
| discovery.alpha | sepsis | 0.07 s | 0.01 s | 10.5x | 0.07 s | 0.01 s | 182 MB | 181 MB | 180 MB |
| discovery.dfg | bpic2018 | 0.85 s | 0.10 s | 8.8x | 0.85 s | 0.22 s | 506 MB | 313 MB | 211 MB |
| discovery.dfg | bpic2019 | 0.74 s | 0.11 s | 6.7x | 0.74 s | 0.33 s | 566 MB | 335 MB | 243 MB |
| discovery.dfg | bpic2019x4 | 3.30 s | 0.37 s | 8.9x | 3.30 s | 1.32 s | 1465 MB | 844 MB | 478 MB |
| discovery.dfg | bpic2019x6 | 8.17 s | 0.75 s | 10.9x | 8.17 s | 2.49 s | 2214 MB | 1218 MB | 630 MB |
| discovery.dfg | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.01 s | 182 MB | 180 MB | 179 MB |
| discovery.heuristic | bpic2018 | 1.48 s | 0.16 s | 9.2x | 1.48 s | 0.28 s | 558 MB | 332 MB | 210 MB |
| discovery.heuristic | bpic2019 | 1.36 s | 0.14 s | 9.7x | 1.36 s | 0.32 s | 577 MB | 351 MB | 239 MB |
| discovery.heuristic | bpic2019x4 | 5.43 s | 0.53 s | 10.3x | 5.43 s | 1.48 s | 1651 MB | 906 MB | 485 MB |
| discovery.heuristic | bpic2019x6 | 11.63 s | 1.10 s | 10.6x | 11.63 s | 2.78 s | 2542 MB | 1292 MB | 632 MB |
| discovery.heuristic | sepsis | 0.08 s | 0.01 s | 15.5x | 0.08 s | 0.01 s | 185 MB | 182 MB | 179 MB |
| discovery.inductive | bpic2018 | 1.63 s | 0.26 s | 6.3x | 1.63 s | 0.40 s | 558 MB | 361 MB | 209 MB |
| discovery.inductive | bpic2019 | 1.39 s | 0.19 s | 7.2x | 1.39 s | 0.43 s | 585 MB | 363 MB | 244 MB |
| discovery.inductive | bpic2019x4 | 5.49 s | 0.51 s | 10.7x | 5.49 s | 1.42 s | 1655 MB | 901 MB | 474 MB |
| discovery.inductive | bpic2019x6 | 11.60 s | 1.00 s | 11.6x | 11.59 s | 2.70 s | 2562 MB | 1286 MB | 617 MB |
| discovery.inductive | sepsis | 0.03 s | 0.01 s | 2.2x | 0.03 s | 0.03 s | 180 MB | 179 MB | 176 MB |
| discovery.inductive_imf | bpic2018 | 1.58 s | 0.28 s | 5.6x | 1.58 s | 0.41 s | 550 MB | 357 MB | 212 MB |
| discovery.inductive_imf | bpic2019 | 1.32 s | 0.20 s | 6.7x | 1.32 s | 0.39 s | 567 MB | 372 MB | 243 MB |
| discovery.inductive_imf | bpic2019x4 | 5.64 s | 0.55 s | 10.3x | 5.64 s | 1.58 s | 1705 MB | 911 MB | 479 MB |
| discovery.inductive_imf | bpic2019x6 | 11.58 s | 0.99 s | 11.7x | 11.58 s | 2.69 s | 2590 MB | 1287 MB | 628 MB |
| discovery.inductive_imf | sepsis | 0.02 s | 0.01 s | 2.3x | 0.02 s | 0.02 s | 186 MB | 185 MB | 183 MB |
| process_tree.imf | bpic2018 | 0.87 s | 0.17 s | 5.0x | 0.87 s | 0.28 s | 622 MB | 306 MB | 210 MB |
| process_tree.imf | bpic2019 | 0.62 s | 0.13 s | 4.8x | 0.62 s | 0.30 s | 650 MB | 347 MB | 246 MB |
| process_tree.imf | bpic2019x4 | 2.34 s | 0.26 s | 9.1x | 2.34 s | 1.13 s | 1829 MB | 805 MB | 475 MB |
| process_tree.imf | bpic2019x6 | 3.58 s | 0.34 s | 10.6x | 3.58 s | 1.62 s | 2737 MB | 1112 MB | 619 MB |
| process_tree.imf | sepsis | 0.01 s | 0.01 s | 1.4x | 0.01 s | 0.01 s | 179 MB | 186 MB | 186 MB |
| process_tree.pnml | bpic2018 | 0.81 s | 0.17 s | 4.8x | 0.81 s | 0.36 s | 618 MB | 310 MB | 211 MB |
| process_tree.pnml | bpic2019 | 0.57 s | 0.16 s | 3.5x | 0.57 s | 0.53 s | 633 MB | 349 MB | 246 MB |
| process_tree.pnml | bpic2019x4 | 2.03 s | 0.39 s | 5.2x | 2.03 s | 2.05 s | 1844 MB | 865 MB | 479 MB |
| process_tree.pnml | bpic2019x6 | 3.07 s | 0.50 s | 6.2x | 3.07 s | 2.93 s | 2778 MB | 1215 MB | 632 MB |
| process_tree.pnml | sepsis | 0.03 s | 0.02 s | 1.3x | 0.03 s | 0.03 s | 186 MB | 184 MB | 181 MB |

### 2. Token-replay precision, replay on all cores, no per-case dicts (`108b090`)

Precision asks, for every marking a log prefix reaches, which activities the model allows
next, silent transitions included. That search ran breadth first to its 20,000-marking
limit for almost every marking of an Inductive Miner net with many silent choices. It was
3.0 s of the 4.7 s token replay of BPIC 2019, and on small logs with a flower-like model it
was far worse: a generated log of 400 cases took 12.6 s, a 20,000-event one 33 s.

The search now stops as soon as every label has been found (the answer cannot change after
that), keeps its markings in one arena with a hash it updates per firing, and the distinct
markings are searched on all cores. Order and limit are unchanged, so the numbers are the
same to the last bit. The 400-case log takes 8 ms, the 20,000-event one 15 ms, precision on
BPIC 2019 against its IM model 4.9 s to 0.3 s.

Token replay and generalization replay the variants on all cores. The replay now returns
the generalization as well, so the service replays the log once instead of twice. The
service used to build one result dict per case (hundreds of MB on a million cases) and now
reads one result per distinct variant, for token replay and for footprints.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| conformance.footprints | bpic2018 | 1.15 s | 0.26 s | 4.4x | 1.15 s | 0.39 s | 589 MB | 375 MB | 208 MB |
| conformance.footprints | bpic2019 | 0.87 s | 0.16 s | 5.3x | 0.87 s | 0.35 s | 644 MB | 364 MB | 240 MB |
| conformance.footprints | bpic2019x4 | 3.69 s | 0.37 s | 9.8x | 3.69 s | 1.29 s | 1675 MB | 855 MB | 472 MB |
| conformance.footprints | bpic2019x6 | 5.83 s | 0.68 s | 8.5x | 5.83 s | 2.33 s | 2602 MB | 1217 MB | 629 MB |
| conformance.footprints | sepsis | 0.02 s | 0.01 s | 1.9x | 0.02 s | 0.02 s | 181 MB | 181 MB | 178 MB |
| conformance.token_replay | bpic2018 | 6.52 s | 0.61 s | 10.6x | 6.52 s | 3.28 s | 1175 MB | 655 MB | 209 MB |
| conformance.token_replay | bpic2019 | 4.55 s | 0.44 s | 10.3x | 4.55 s | 3.81 s | 670 MB | 485 MB | 240 MB |
| conformance.token_replay | bpic2019x4 | 8.43 s | 0.72 s | 11.7x | 8.42 s | 4.76 s | 1974 MB | 905 MB | 482 MB |
| conformance.token_replay | bpic2019x6 | 12.10 s | 1.04 s | 11.7x | 12.10 s | 5.76 s | 2864 MB | 1253 MB | 627 MB |
| conformance.token_replay | sepsis | 0.12 s | 0.02 s | 6.6x | 0.12 s | 0.14 s | 185 MB | 198 MB | 178 MB |

### 3. Alignment LP (`e40d7bd`)

The marking-equation LP was 80% of alignment time. The simplex keeps a basis mask instead
of searching the basis for every column, sums reduced costs row by row, updates only the
columns where the pivot row is not zero, and stops maintaining the artificial columns
after phase I. The constraint matrix depends on the net alone and is built once. Every sum
runs in the same order as before, so pivots, LP solutions, visited states and the
alignments returned are identical. Sepsis against its Inductive Miner model, all variants
to the end: 17.1 s to 5.4 s wall, 136 s to 42 s CPU.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| conformance.alignment | bpic2018 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | bpic2019 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | bpic2019x4 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | bpic2019x6 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | sepsis | 14.43 s | 4.94 s | 2.9x | 115 s | 39.11 s | 254 MB | 260 MB | 181 MB |
| conformance.alignment_inline | bpic2018 | 5.99 s | 5.20 s | 1.2x | 40.99 s | 40.31 s | 677 MB | 488 MB | 212 MB |
| conformance.alignment_inline | bpic2019 | 5.70 s | 5.21 s | 1.1x | 40.46 s | 40.20 s | 726 MB | 538 MB | 243 MB |
| conformance.alignment_inline | bpic2019x4 | 7.67 s | 5.59 s | 1.4x | 42.45 s | 41.36 s | 1605 MB | 1092 MB | 484 MB |
| conformance.alignment_inline | bpic2019x6 | 9.58 s | 6.02 s | 1.6x | 44.38 s | 42.52 s | 2544 MB | 1454 MB | 620 MB |
| conformance.alignment_inline | sepsis | 5.01 s | 4.82 s | 1.0x | 39.87 s | 38.14 s | 249 MB | 254 MB | 182 MB |

### 4. XES writing streams to disk (`4003bbf`)

`write_xes` built a reordered copy of the frame, a Python list and then a Rust String for
every text cell, the whole document as one String, and that again as bytes. The writer now
takes the row order as an array, reads text cells from the frame's own str objects and
writes the file a megabyte at a time. The bytes written are the same.

The same commit stops `discover_sna` from copying the frame to turn the resource column
into str, and `working_together` from walking every resource of the log for every case.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| org.handover | bpic2019 | 0.39 s | 0.08 s | 4.8x | 0.39 s | 0.29 s | 616 MB | 364 MB | 265 MB |
| org.handover | bpic2019x4 | 1.43 s | 0.24 s | 6.1x | 1.43 s | 1.32 s | 1843 MB | 835 MB | 491 MB |
| org.handover | bpic2019x6 | 3.15 s | 0.50 s | 6.3x | 3.14 s | 2.34 s | 2701 MB | 1198 MB | 633 MB |
| org.handover | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.01 s | 201 MB | 199 MB | 199 MB |
| org.roles | bpic2019 | 0.12 s | 0.03 s | 4.2x | 0.12 s | 0.11 s | 519 MB | 324 MB | 258 MB |
| org.roles | bpic2019x4 | 0.38 s | 0.07 s | 5.8x | 0.38 s | 0.40 s | 1417 MB | 618 MB | 498 MB |
| org.roles | bpic2019x6 | 0.57 s | 0.10 s | 5.7x | 0.57 s | 0.61 s | 2129 MB | 790 MB | 639 MB |
| org.roles | sepsis | 0.00 s | 0.00 s |  | 0.00 s | 0.01 s | 194 MB | 199 MB | 200 MB |
| org.working_together | bpic2019 | 0.51 s | 0.11 s | 4.9x | 0.51 s | 0.34 s | 650 MB | 357 MB | 259 MB |
| org.working_together | bpic2019x4 | 1.92 s | 0.30 s | 6.3x | 1.92 s | 1.40 s | 1803 MB | 830 MB | 486 MB |
| org.working_together | bpic2019x6 | 3.70 s | 0.69 s | 5.3x | 3.70 s | 2.42 s | 2696 MB | 1198 MB | 634 MB |
| org.working_together | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.01 s | 203 MB | 195 MB | 195 MB |
| xes.write | bpic2017 | 5.40 s | 0.45 s | 11.9x | 4.99 s | 1.77 s | 2398 MB | 641 MB | 585 MB |
| xes.write | bpic2018 | 13.96 s | 1.20 s | 11.6x | 13.95 s | 5.53 s | 9254 MB | 2205 MB | 2031 MB |

### 5. XES reading (`3d16f90`)

`read_xes` decompressed the file in Python and gave Rust the whole XML text (2 GB for BPIC
2018). Rust kept every cell as a 40-byte tagged value with its own heap string. Now the
file is parsed while it is read and gunzipped, a column stores its cells in their own type
(text as indices into a per-column dictionary), and a plain attribute goes from the tag's
bytes to its column with no intermediate objects. Text columns come back as object arrays,
which pandas takes without the copy a list needs. 4,000 generated documents (nested
attributes, escapes, duplicate keys, mixed kinds, events outside traces) parse the same
before and after.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| xes.read | bpic2017 | 5.75 s | 0.66 s | 8.7x | 5.75 s | 3.77 s | 1426 MB | 422 MB | 105 MB |
| xes.read | bpic2018 | 21.83 s | 2.22 s | 9.8x | 21.83 s | 11.67 s | 5156 MB | 1321 MB | 105 MB |

### 6. ILP miner on all cores, OCEL attribute tables (`c413f06`)

The ILP miner solves one integer program per causal pair, each independent of the others.
They now run on all cores and are kept in pair order, so the net is the same.

Reading an OCEL turned the long (owner, attribute, value) rows into one column per
attribute with `drop_duplicates` and `pivot`, half of the Python side of a read. That is
now a grouping by attribute code and one assignment per column.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.ilp | bpic2018 | 20.03 s | 2.69 s | 7.5x | 20.03 s | 31.25 s | 648 MB | 549 MB | 231 MB |
| advanced.ilp | bpic2019 | 7.92 s | 1.21 s | 6.5x | 7.92 s | 15.36 s | 516 MB | 404 MB | 254 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | 1.19 s | 6.2x | 7.38 s | 14.17 s | 1364 MB | 705 MB | 499 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | 1.23 s | 7.2x | 8.87 s | 16.40 s | 2088 MB | 955 MB | 646 MB |
| advanced.ilp | sepsis | 0.60 s | 0.10 s | 6.0x | 0.60 s | 1.30 s | 204 MB | 250 MB | 200 MB |

### 7. Cluster and feature summaries (`6095fc8`)

`cluster_log` summarised each cluster with a `groupby.apply` and a `sort_values` per case,
and `get_features` tested every cell of the feature table on its own. Both work on whole
columns now. What is left of clustering is mostly scikit-learn's KMeans.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.cluster | bpic2018 | 6.74 s | 2.82 s | 2.4x | 25.41 s | 21.53 s | 795 MB | 633 MB | 227 MB |
| advanced.cluster | bpic2019 | 5.38 s | 1.51 s | 3.6x | 19.64 s | 15.28 s | 807 MB | 593 MB | 258 MB |
| advanced.cluster | bpic2019x4 | 5.67 s | 1.72 s | 3.3x | 20.24 s | 16.33 s | 1545 MB | 922 MB | 496 MB |
| advanced.cluster | bpic2019x6 | 6.60 s | 1.80 s | 3.7x | 19.90 s | 17.84 s | 2251 MB | 1146 MB | 630 MB |
| advanced.cluster | sepsis | 0.70 s | 0.48 s | 1.5x | 2.00 s | 1.75 s | 283 MB | 286 MB | 200 MB |
| advanced.correlation | bpic2018 | 0.44 s | 0.24 s | 1.8x | 0.44 s | 0.28 s | 519 MB | 352 MB | 233 MB |
| advanced.correlation | bpic2019 | 0.21 s | 0.06 s | 3.2x | 0.21 s | 0.19 s | 503 MB | 331 MB | 258 MB |
| advanced.correlation | bpic2019x4 | 0.76 s | 0.18 s | 4.2x | 0.76 s | 0.86 s | 1350 MB | 695 MB | 488 MB |
| advanced.correlation | bpic2019x6 | 1.29 s | 0.21 s | 6.0x | 1.29 s | 1.23 s | 2094 MB | 953 MB | 645 MB |
| advanced.correlation | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 197 MB | 201 MB | 201 MB |
| advanced.features | bpic2018 | 0.70 s | 0.26 s | 2.6x | 0.70 s | 0.30 s | 519 MB | 334 MB | 234 MB |
| advanced.features | bpic2019 | 0.54 s | 0.15 s | 3.5x | 0.54 s | 0.29 s | 537 MB | 354 MB | 259 MB |
| advanced.features | bpic2019x4 | 1.09 s | 0.25 s | 4.3x | 1.09 s | 0.94 s | 1361 MB | 701 MB | 495 MB |
| advanced.features | bpic2019x6 | 1.56 s | 0.29 s | 5.4x | 1.56 s | 1.32 s | 2073 MB | 948 MB | 640 MB |
| advanced.features | sepsis | 0.04 s | 0.03 s | 1.6x | 0.04 s | 0.03 s | 198 MB | 200 MB | 196 MB |

### 8. Concurrency check of Alpha and Heuristics maps in Rust (`29e76da`)

The process map of an Alpha or Heuristics net marks activities that can run in parallel. It
finds them by walking up to 2,000 reachable markings, which was Python with Counters and
frozensets and took 0.1 to 0.3 s of a request that now takes 0.2 s otherwise. The same
search in Rust gives the same relation. Measured in the next full pass; the table of
section 1 shows `discovery.alpha` and `discovery.heuristic` before this change.

### 9. OCEL strings interned while parsing (`87b2c0e`)

The OCEL parsers made a String for every attribute name, type, qualifier, object id and
text value of every row, then hashed and freed each one when the Python strs were built.
Every string column now holds indices into one table of distinct strings that is filled
as the file is read. A repeated string costs a hash lookup and no allocation, and becomes
one Python str shared by all its rows (the object ids of the relations share the strs of
the objects table). 403 generated JSON documents with odd values (numbers as ids, null
qualifiers, nested values, wrong types that must be refused) give the same result or the
same refusal as before.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| ocel.read | aoe2 | 17.13 s | 2.22 s | 7.7x | 16.74 s | 10.13 s | 4260 MB | 1219 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.10 s | 3.5x | 3.84 s | 3.51 s | 1142 MB | 570 MB | 104 MB |
| ocel.read | container-logistics | 0.17 s | 0.08 s | 2.0x | 0.17 s | 0.13 s | 151 MB | 136 MB | 104 MB |
| ocel.read | order-management | 0.01 s | 0.01 s | 1.1x | 0.01 s | 0.01 s | 106 MB | 106 MB | 104 MB |
| ocel.read | windows-events | 0.52 s | 0.13 s | 4.0x | 0.52 s | 0.34 s | 275 MB | 202 MB | 104 MB |

### 10. OCEL clean-up by row number (`0220cc1`)

After parsing, the reader dropped relations to unknown objects, repeated (event, object)
pairs, and events and objects without relations, all by comparing id strings: four `isin`,
a `drop_duplicates` and two index lookups over every relation. On the Age of Empires log
(2.4M events, 10.4M relations) that was 6 of the 8 s of Python. The parser knows events and
objects by row, so it now returns the object row of each relation and the last row of each
id, and the clean-up is a few integer passes. 200 generated files with repeated ids,
dangling relations and attribute changes read the same before and after. The table of
section 9 includes this change.

### 11. XES parsed on all cores, frames built without copying columns (`2bd59f7`)

A trace is self-contained: nothing the parser knows carries from one `<trace>` to the next
except the row count. The reader cuts the document at trace starts into pieces of 4 MB,
parses the pieces on all cores while the file is still being read and gunzipped, and joins
their columns in document order as they finish. A cut is never made where a comment or a
CDATA section may be open. With a cut forced between every two traces, 4,000 generated
documents (now also with comments and CDATA between traces) give the same columns as one
pass.

Three more changes took most of the memory out:

- `read_xes` gives the arrays Rust made to the frame as they are. pandas otherwise copies
  them into one block per dtype, which held every text column of BPIC 2018 twice (1 GB).
- `format_dataframe` copied the frame, filtered it and sorted it, three full copies. It
  now works out the final row order first and copies each column once.
- `write_xes` made a new str for every cell of an object column holding bools or numbers
  (a boolean attribute that some events lack is such a column). Rust writes `str(cell)`
  itself.

BPIC 2018 read: same frame, hashed column by column. Written file: same SHA-1.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| xes.read | bpic2017 | 5.75 s | 0.66 s | 8.7x | 5.75 s | 3.77 s | 1426 MB | 422 MB | 105 MB |
| xes.read | bpic2018 | 21.83 s | 2.22 s | 9.8x | 21.83 s | 11.67 s | 5156 MB | 1321 MB | 105 MB |
| xes.write | bpic2017 | 5.40 s | 0.45 s | 11.9x | 4.99 s | 1.77 s | 2398 MB | 641 MB | 585 MB |
| xes.write | bpic2018 | 13.96 s | 1.20 s | 11.6x | 13.95 s | 5.53 s | 9254 MB | 2205 MB | 2031 MB |

### 12. OCEL 2.0 JSON read a stretch at a time (`fac61a2`)

The reader loaded the whole file and turned it into structs before filling its columns, so
the file and a second form of it were in memory at once. It now walks the top-level object
itself, hands each event and each object to serde on its own, and keeps 16 MB of the file
loaded. Anything but the usual shape (OCEL 1.0 keys, a repeated key, a wrong type, text
after the document) is parsed the old way, so results and errors for those are unchanged.
The window was tested down to one byte, where every value straddles a reload.

The relations frame is now built from its arrays without pandas copying them into one
block per dtype. That copy was a 1.3 GB spike on the Age of Empires log.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| ocel.read | aoe2 | 17.13 s | 2.22 s | 7.7x | 16.74 s | 10.13 s | 4260 MB | 1219 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.10 s | 3.5x | 3.84 s | 3.51 s | 1142 MB | 570 MB | 104 MB |
| ocel.read | container-logistics | 0.17 s | 0.08 s | 2.0x | 0.17 s | 0.13 s | 151 MB | 136 MB | 104 MB |
| ocel.read | order-management | 0.01 s | 0.01 s | 1.1x | 0.01 s | 0.01 s | 106 MB | 106 MB | 104 MB |
| ocel.read | windows-events | 0.52 s | 0.13 s | 4.0x | 0.52 s | 0.34 s | 275 MB | 202 MB | 104 MB |

### 13. Long columns coded on all cores, medians by selection (`056f369`)

On the 9.6M-event log the two string columns still took 0.8 s to code: half for the codes
and half for ranking 1.5M distinct case ids, which went through the hash table a second
time. A long column is now coded in stretches of 65,536 rows on all cores, and the
stretches are renumbered in row order, which gives the numbering of one pass. The
distinct values are ranked by a parallel sort with no table. 0.8 s became 0.4 s.

Edge and activity durations took the median of each group with a full sort, one group
after the other. They now select the median and handle all groups at once. The mean is
still summed in arrival order, so it is the same to the last bit.

### 14. XES writer inner loop (`d446b82`)

Per cell the writer built an array view for the value and another for the mask, escaped
text one character at a time, formatted dates through `format!` and assembled each line
from five pieces. It now holds each column as slices, keeps everything of a line that
comes before the value ready per column, copies text that needs no escaping in one go and
prints dates digit by digit. pandas no longer computes a missing-value mask for a text
column that has a value in every cell. BPIC 2018: 7.2 s to 2.4 s, same SHA-1.

### 15. ILP miner constraint table (`554d332`)

After every solve the miner checks all prefix constraints: 750,000 rows of 43 counts on
BPIC 2018, by every core at once, so the pass is bound by memory traffic. The counts now
sit in one flat table of bytes (u32 when a count exceeds 255) instead of a Vec per row,
and the batch of most violated rows is selected instead of sorting every violated row.
Two thirds of the remaining CPU time is the integer solver (microlp), which this work
does not touch.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.ilp | bpic2018 | 20.03 s | 2.69 s | 7.5x | 20.03 s | 31.25 s | 648 MB | 549 MB | 231 MB |
| advanced.ilp | bpic2019 | 7.92 s | 1.21 s | 6.5x | 7.92 s | 15.36 s | 516 MB | 404 MB | 254 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | 1.19 s | 6.2x | 7.38 s | 14.17 s | 1364 MB | 705 MB | 499 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | 1.23 s | 7.2x | 8.87 s | 16.40 s | 2088 MB | 955 MB | 646 MB |
| advanced.ilp | sepsis | 0.60 s | 0.10 s | 6.0x | 0.60 s | 1.30 s | 204 MB | 250 MB | 200 MB |
| xes.write | bpic2017 | 5.40 s | 0.45 s | 11.9x | 4.99 s | 1.77 s | 2398 MB | 641 MB | 585 MB |
| xes.write | bpic2018 | 13.96 s | 1.20 s | 11.6x | 13.95 s | 5.53 s | 9254 MB | 2205 MB | 2031 MB |

### 16. OCEL parser picks the relations and reads the event times (`089cfb0`)

Two passes pandas made over every relation and event move into the parser, which has what
they need at hand. Relations are stored event by event, so the last one of each (event,
object) pair is found inside one event's run, without hashing ten million pairs. Event
times in plain ISO 8601 (`2021-03-04T05:06:07`, optional fraction, optional `Z` or
`+01:00`) become ns as the strings are interned, each distinct one once. Anything else is
left to pandas, and so is a column that mixes times with and without an offset: pandas
gives the ones without an offset the offset of their neighbours there, which a per-string
parser cannot reproduce. Checked against pandas on 4,000 single strings and 300 columns.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| ocel.read | aoe2 | 17.13 s | 2.22 s | 7.7x | 16.74 s | 10.13 s | 4260 MB | 1219 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.10 s | 3.5x | 3.84 s | 3.51 s | 1142 MB | 570 MB | 104 MB |
| ocel.read | container-logistics | 0.17 s | 0.08 s | 2.0x | 0.17 s | 0.13 s | 151 MB | 136 MB | 104 MB |
| ocel.read | order-management | 0.01 s | 0.01 s | 1.1x | 0.01 s | 0.01 s | 106 MB | 106 MB | 104 MB |
| ocel.read | windows-events | 0.52 s | 0.13 s | 4.0x | 0.52 s | 0.34 s | 275 MB | 202 MB | 104 MB |

### 17. First N cases from the case codes (`f6eb33d`)

Clustering, features, ILP and correlation mining run on the first 20,000 cases of a bigger
log. Finding them took `nunique`, `unique` and `isin` over the case column. With the
column coded in order of first appearance they are the codes below 20,000.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.cluster | bpic2018 | 6.74 s | 2.82 s | 2.4x | 25.41 s | 21.53 s | 795 MB | 633 MB | 227 MB |
| advanced.cluster | bpic2019 | 5.38 s | 1.51 s | 3.6x | 19.64 s | 15.28 s | 807 MB | 593 MB | 258 MB |
| advanced.cluster | bpic2019x4 | 5.67 s | 1.72 s | 3.3x | 20.24 s | 16.33 s | 1545 MB | 922 MB | 496 MB |
| advanced.cluster | bpic2019x6 | 6.60 s | 1.80 s | 3.7x | 19.90 s | 17.84 s | 2251 MB | 1146 MB | 630 MB |
| advanced.cluster | sepsis | 0.70 s | 0.48 s | 1.5x | 2.00 s | 1.75 s | 283 MB | 286 MB | 200 MB |
| advanced.correlation | bpic2018 | 0.44 s | 0.24 s | 1.8x | 0.44 s | 0.28 s | 519 MB | 352 MB | 233 MB |
| advanced.correlation | bpic2019 | 0.21 s | 0.06 s | 3.2x | 0.21 s | 0.19 s | 503 MB | 331 MB | 258 MB |
| advanced.correlation | bpic2019x4 | 0.76 s | 0.18 s | 4.2x | 0.76 s | 0.86 s | 1350 MB | 695 MB | 488 MB |
| advanced.correlation | bpic2019x6 | 1.29 s | 0.21 s | 6.0x | 1.29 s | 1.23 s | 2094 MB | 953 MB | 645 MB |
| advanced.correlation | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 197 MB | 201 MB | 201 MB |
| advanced.features | bpic2018 | 0.70 s | 0.26 s | 2.6x | 0.70 s | 0.30 s | 519 MB | 334 MB | 234 MB |
| advanced.features | bpic2019 | 0.54 s | 0.15 s | 3.5x | 0.54 s | 0.29 s | 537 MB | 354 MB | 259 MB |
| advanced.features | bpic2019x4 | 1.09 s | 0.25 s | 4.3x | 1.09 s | 0.94 s | 1361 MB | 701 MB | 495 MB |
| advanced.features | bpic2019x6 | 1.56 s | 0.29 s | 5.4x | 1.56 s | 1.32 s | 2073 MB | 948 MB | 640 MB |
| advanced.features | sepsis | 0.04 s | 0.03 s | 1.6x | 0.04 s | 0.03 s | 198 MB | 200 MB | 196 MB |
| advanced.ilp | bpic2018 | 20.03 s | 2.69 s | 7.5x | 20.03 s | 31.25 s | 648 MB | 549 MB | 231 MB |
| advanced.ilp | bpic2019 | 7.92 s | 1.21 s | 6.5x | 7.92 s | 15.36 s | 516 MB | 404 MB | 254 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | 1.19 s | 6.2x | 7.38 s | 14.17 s | 1364 MB | 705 MB | 499 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | 1.23 s | 7.2x | 8.87 s | 16.40 s | 2088 MB | 955 MB | 646 MB |
| advanced.ilp | sepsis | 0.60 s | 0.10 s | 6.0x | 0.60 s | 1.30 s | 204 MB | 250 MB | 200 MB |

### 18. Fewer allocations in variant counting and alignment search (`ada6c5e`)

The Inductive Miner made a Vec for every case before looking its trace up among the
variants. It reuses one buffer and copies only a variant it has not seen. The aligner kept
one Vec of LP values per search state. They sit in one arena now. Same variants in the same
order, same alignments and state counts. Small: a few percent on discovery of logs with
millions of cases.

### 19. XES: pieces joined on their own thread, trace attributes once per trace (`d64419b`, `1b8da9e`)

After section 11 the thread that reads and gunzips the file also joined the parsed pieces,
one column after another: 1.7 s of the 3.6 s BPIC 2018 took to parse, most of it
renumbering the strings of id columns. A separate thread joins now, each column of a piece
on its own core, while the reader keeps reading.

BPIC 2018 has 62 trace attributes over 2.5M events, and the reader filled in every cell of
those columns one by one. It now hands `read_xes` one value per trace and the number of
rows it covers, and numpy repeats them.

A different gzip backend (zlib-rs instead of miniz_oxide) made no difference and was not
kept.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| xes.read | bpic2017 | 5.75 s | 0.66 s | 8.7x | 5.75 s | 3.77 s | 1426 MB | 422 MB | 105 MB |
| xes.read | bpic2018 | 21.83 s | 2.22 s | 9.8x | 21.83 s | 11.67 s | 5156 MB | 1321 MB | 105 MB |

### 20. Inductive Miner builds a node's DFG once (`f2be487`)

A node of the Inductive Miner that finds no cut tries its fall-throughs, and three of them
built the directly-follows graph of the same sublog again, a pass over every event each:
four builds where one is enough. They take the node's graph now. The concurrent-activity
fall-through looks activities up in a table instead of by binary search per event. On
BPIC 2018 the miner went from 0.21 s to 0.13 s. Mining the sublogs of a cut side by side
and trying the fall-through candidates on all cores is in the same commit; on these logs
the time is at the root, so that part changes little.

### 21. Prefix tree for precision replayed on all cores (`1349e4a`)

Precision replays every distinct prefix of the log once to find the marking it reaches:
1.2M prefixes on BPIC 2018, on one core, which after section 2 was most of what precision
took. The top of the prefix tree is walked until it has fanned out into a few hundred
subtrees, and those are replayed side by side, each with its own table of markings.
BPIC 2018 against its IM model: 0.53 s to 0.26 s, same number.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| conformance.token_replay | bpic2018 | 6.52 s | 0.61 s | 10.6x | 6.52 s | 3.28 s | 1175 MB | 655 MB | 209 MB |
| conformance.token_replay | bpic2019 | 4.55 s | 0.44 s | 10.3x | 4.55 s | 3.81 s | 670 MB | 485 MB | 240 MB |
| conformance.token_replay | bpic2019x4 | 8.43 s | 0.72 s | 11.7x | 8.42 s | 4.76 s | 1974 MB | 905 MB | 482 MB |
| conformance.token_replay | bpic2019x6 | 12.10 s | 1.04 s | 11.7x | 12.10 s | 5.76 s | 2864 MB | 1253 MB | 627 MB |
| conformance.token_replay | sepsis | 0.12 s | 0.02 s | 6.6x | 0.12 s | 0.14 s | 185 MB | 198 MB | 178 MB |
| discovery.inductive | bpic2018 | 1.63 s | 0.26 s | 6.3x | 1.63 s | 0.40 s | 558 MB | 361 MB | 209 MB |
| discovery.inductive | bpic2019 | 1.39 s | 0.19 s | 7.2x | 1.39 s | 0.43 s | 585 MB | 363 MB | 244 MB |
| discovery.inductive | bpic2019x4 | 5.49 s | 0.51 s | 10.7x | 5.49 s | 1.42 s | 1655 MB | 901 MB | 474 MB |
| discovery.inductive | bpic2019x6 | 11.60 s | 1.00 s | 11.6x | 11.59 s | 2.70 s | 2562 MB | 1286 MB | 617 MB |
| discovery.inductive | sepsis | 0.03 s | 0.01 s | 2.2x | 0.03 s | 0.03 s | 180 MB | 179 MB | 176 MB |
| discovery.inductive_imf | bpic2018 | 1.58 s | 0.28 s | 5.6x | 1.58 s | 0.41 s | 550 MB | 357 MB | 212 MB |
| discovery.inductive_imf | bpic2019 | 1.32 s | 0.20 s | 6.7x | 1.32 s | 0.39 s | 567 MB | 372 MB | 243 MB |
| discovery.inductive_imf | bpic2019x4 | 5.64 s | 0.55 s | 10.3x | 5.64 s | 1.58 s | 1705 MB | 911 MB | 479 MB |
| discovery.inductive_imf | bpic2019x6 | 11.58 s | 0.99 s | 11.7x | 11.58 s | 2.69 s | 2590 MB | 1287 MB | 628 MB |
| discovery.inductive_imf | sepsis | 0.02 s | 0.01 s | 2.3x | 0.02 s | 0.02 s | 186 MB | 185 MB | 183 MB |
| process_tree.imf | bpic2018 | 0.87 s | 0.17 s | 5.0x | 0.87 s | 0.28 s | 622 MB | 306 MB | 210 MB |
| process_tree.imf | bpic2019 | 0.62 s | 0.13 s | 4.8x | 0.62 s | 0.30 s | 650 MB | 347 MB | 246 MB |
| process_tree.imf | bpic2019x4 | 2.34 s | 0.26 s | 9.1x | 2.34 s | 1.13 s | 1829 MB | 805 MB | 475 MB |
| process_tree.imf | bpic2019x6 | 3.58 s | 0.34 s | 10.6x | 3.58 s | 1.62 s | 2737 MB | 1112 MB | 619 MB |
| process_tree.imf | sepsis | 0.01 s | 0.01 s | 1.4x | 0.01 s | 0.01 s | 179 MB | 186 MB | 186 MB |
| process_tree.pnml | bpic2018 | 0.81 s | 0.17 s | 4.8x | 0.81 s | 0.36 s | 618 MB | 310 MB | 211 MB |
| process_tree.pnml | bpic2019 | 0.57 s | 0.16 s | 3.5x | 0.57 s | 0.53 s | 633 MB | 349 MB | 246 MB |
| process_tree.pnml | bpic2019x4 | 2.03 s | 0.39 s | 5.2x | 2.03 s | 2.05 s | 1844 MB | 865 MB | 479 MB |
| process_tree.pnml | bpic2019x6 | 3.07 s | 0.50 s | 6.2x | 3.07 s | 2.93 s | 2778 MB | 1215 MB | 632 MB |
| process_tree.pnml | sepsis | 0.03 s | 0.02 s | 1.3x | 0.03 s | 0.03 s | 186 MB | 184 MB | 181 MB |

### 22. ILP miner keeps its prefix rows in one table (`34d11be`)

The miner held every distinct prefix twice as a Vec of counts, once in its row list and
once in the set that finds repeats: 300 MB for the 750,000 prefixes of BPIC 2018. Rows go
straight into the flat count table now, and a repeat is found by its hash and a look at
the table. Peak RSS on BPIC 2018 went from 977 MB to 828 MB. Same rows in the same order,
same net.

### 23. OCEL JSON writer reads strings in place (`809f6f7`)

The writer copied every id, type, attribute name, qualifier and text value into a String on
the way in, and the Python side built a list with one attribute name per value. Strings are
now written from the Python strs where they are, a string that needs no escaping skips the
escaper, and attribute names travel as codes into a short list. The files are
byte-identical on the eleven test logs and on 120 generated ones with odd values (inf,
quotes, numpy scalars, timestamps).

A second commit takes the pandas work out of the way: relation ids are matched to event
and object rows by one pass of the Rust string coder over both columns instead of a hash
index over millions of Python strings, and columns that hold a str in every cell skip
their `astype(str)`, `fillna` and missing-value masks.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| ocel.write | aoe2 | 5.21 s | 1.55 s | 3.4x | 5.21 s | 8.93 s | 4260 MB | 2169 MB | 1072 MB |
| ocel.write | boston-food-inspections | 1.44 s | 0.66 s | 2.2x | 1.44 s | 1.95 s | 1142 MB | 662 MB | 493 MB |
| ocel.write | container-logistics | not run | 0.06 s |  | not run | 0.09 s | not run | 149 MB | 137 MB |
| ocel.write | order-management | not run | 0.00 s |  | not run | 0.00 s | not run | 107 MB | 107 MB |
| ocel.write | windows-events | 0.17 s | 0.07 s | 2.4x | 0.17 s | 0.27 s | 275 MB | 239 MB | 185 MB |

### 24. OCEL events and objects parsed on all cores (`71ac337`)

After section 12 the JSON parse itself, serde on one core at 400 MB/s, was most of an OCEL
read. A first attempt to spread it over the cores lost to its own scan for element ends
(see below). This one needs no scan. The reader cuts the `events` and `objects` arrays
where an element with a leading `"id"` seems to start (relationships and attributes are
arrays of objects too, so `},{` alone is not enough), parses the pieces side by side and
adds them in file order. A cut may still fall inside a nested value, so every piece is
checked from both ends: its elements must fill it exactly, comma to comma. If one does not,
the file is read on one core as before. If a piece runs into the end of the array, the
reader goes back to that point and carries on from there. A file whose elements do not
start with their id is read without cuts.

Peak memory goes up a little (115 MB on the Boston log): parsed pieces wait their turn to
be added.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| ocel.read | aoe2 | 17.13 s | 2.22 s | 7.7x | 16.74 s | 10.13 s | 4260 MB | 1219 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.10 s | 3.5x | 3.84 s | 3.51 s | 1142 MB | 570 MB | 104 MB |
| ocel.read | container-logistics | 0.17 s | 0.08 s | 2.0x | 0.17 s | 0.13 s | 151 MB | 136 MB | 104 MB |
| ocel.read | order-management | 0.01 s | 0.01 s | 1.1x | 0.01 s | 0.01 s | 106 MB | 106 MB | 104 MB |
| ocel.read | windows-events | 0.52 s | 0.13 s | 4.0x | 0.52 s | 0.34 s | 275 MB | 202 MB | 104 MB |

### 25. Aligner thread count is a setting (`09586a3`)

The aligner searches one variant per thread and uses at most 8. `FLOWMINER_ALIGN_THREADS`
now sets the number when the caller passes none; unset, it is 8 as before. The alignments
are the same for any count (`tests/test_pm_align_threads.py`); under a time budget more
threads get through more variants.

What it buys depends on the machine. This one has 8 cores with two threads each, and a
full alignment of sepsis against its Inductive Miner model took:

| threads | wall | CPU | peak RSS |
|---|---|---|---|
| 4 | 8.1 s | 32 s | 223 MB |
| 8 (default) | 4.8 s | 38 s | 247 MB |
| 16 | 4.1 s | 58 s | 317 MB |

The second thread of a core adds 15% here, not 100%: the search is bound by memory
traffic. On a machine with 16 real cores, 16 threads should come close to half the time
of 8. The price is memory. Sepsis searches are small (about 10 MB each), but a search may
hold up to `max_states` states, around 500 MB at the default 2,000,000, so the worst case
is that times the thread count: 4 GB at 8 threads, 8 GB at 16. A worker with a 2 GB limit
wants 2 or 3.

### 26. The engine reads its parquet file a row group at a time (`f6c7a78`)

`MiningEngine.load_event_log` parses an upload once and afterwards reads the normalized
frame from a parquet file next to it. `pd.read_parquet` loads the file as one Arrow table,
converts it, and Arrow's allocator keeps the memory it freed. For the 9.6M-event log, a
frame of 0.5 GB, the process peaked at 1.9 GB and stayed there. In a worker with a 2 GB
limit that is the difference between running and being killed.

`app/services/pm/parquet.py` converts one row group at a time (pandas writes groups of a
million rows), joins the pieces one column after another so that only one column exists
twice, and tells the Arrow pool to return what it no longer uses. The frame is the one
`pd.read_parquet` gives, checked column by column, dtype by dtype, on strings, numbers,
bools and timestamps with and without missing values (`tests/test_pm_parquet_read.py`). A
file with dictionary or nested columns, dates, or a stored index goes to `pd.read_parquet`
as before, followed by the same release. Reading takes 0.1 to 0.2 s longer on the largest
logs, because the columns are copied once more when the pieces are joined.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| load.sidecar | bpic2018 | 0.11 s | 0.14 s | 0.8x | 0.21 s | 0.20 s | 387 MB | 278 MB | 107 MB |
| load.sidecar | bpic2019 | 0.13 s | 0.15 s | 0.8x | 0.33 s | 0.25 s | 463 MB | 335 MB | 107 MB |
| load.sidecar | bpic2019x4 | 0.46 s | 0.60 s | 0.8x | 1.08 s | 0.97 s | 1251 MB | 590 MB | 107 MB |
| load.sidecar | bpic2019x6 | 0.74 s | 0.91 s | 0.8x | 1.58 s | 1.49 s | 1917 MB | 780 MB | 107 MB |
| load.sidecar | sepsis | 0.03 s | 0.02 s | 1.3x | 0.08 s | 0.08 s | 176 MB | 179 MB | 107 MB |

### 27. ILP miner: table in bytes from the start, violated rows in a heap (`77518f7`)

Solving on all cores (section 6) cost 180 MB of peak memory on BPIC 2018. Two thirds of
that was not the solver. The count table was built as u32 and narrowed to bytes at the
end, with a hash map of row lists next to it, and every solving thread kept the slack of
all 388,000 rows plus a list of the violated ones to pick 512 from. The table is now bytes
from the first row (widened if a count ever passes 255), repeats are found through an
open-addressing table of row numbers, and the 512 most violated rows are kept in a heap
while the table is read once. Same rows in the same order, same batches, same net.

What is left above the serial miner is microlp's working memory, about 11 MB per thread.
Solving with 8 threads instead of 16 would save 90 MB and cost 0.3 s; not done.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.ilp | bpic2018 | 20.03 s | 2.69 s | 7.5x | 20.03 s | 31.25 s | 648 MB | 549 MB | 231 MB |
| advanced.ilp | bpic2019 | 7.92 s | 1.21 s | 6.5x | 7.92 s | 15.36 s | 516 MB | 404 MB | 254 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | 1.19 s | 6.2x | 7.38 s | 14.17 s | 1364 MB | 705 MB | 499 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | 1.23 s | 7.2x | 8.87 s | 16.40 s | 2088 MB | 955 MB | 646 MB |
| advanced.ilp | sepsis | 0.60 s | 0.10 s | 6.0x | 0.60 s | 1.30 s | 204 MB | 250 MB | 200 MB |

### 28. XES reader: the joiner and the cut check were in the way (`23b85f2`)

Timers in the reader showed two things section 19 had missed on BPIC 2018.

The thread that joins parsed pieces handed each column of a piece to the same pool the
pieces are parsed on, then waited for it. With every core busy parsing, each of the 464
pieces waited for one to come free: 2.5 s of joining for 0.4 s of work. The joiner now
appends the columns itself. A column whose values are nearly all distinct (event ids) is
appended without looking each string up in the column's dictionary, 2.5M lookups that
found nothing.

The reading thread checked every 4 MB piece for an unclosed comment or CDATA section with
two backward searches over the whole piece, and zero-filled each buffer before reading
into it. One forward search for `<!` finds both kinds, and the buffer is filled without
being cleared first. That thread now spends 1.36 of its 1.44 s in gunzip.

A text column with a value on every row is turned into its Python array in one tight
loop, and its Rust strings are freed on another thread.

BPIC 2018: 3.6 s to 2.2 s. Same frame (hashed column by column), and the 4,000 generated
documents parse as before. What remains is gunzip on one core (1.4 s), then making 5M
Python strs for the two id columns (0.6 s).

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| xes.read | bpic2017 | 5.75 s | 0.66 s | 8.7x | 5.75 s | 3.77 s | 1426 MB | 422 MB | 105 MB |
| xes.read | bpic2018 | 21.83 s | 2.22 s | 9.8x | 21.83 s | 11.67 s | 5156 MB | 1321 MB | 105 MB |

### 29. OCEL: the parsing cores build the columns and intern the strings (`62b23b8`)

After section 24 a parsed piece went back to the reading thread as a list of structs with
the strings of its own table. That thread looked every string up in the log's table,
renumbered the piece and pushed its elements into the columns one at a time: 1.1 s of the
1.7 s the Age of Empires log took to parse, on one core.

Now each core looks its piece's strings up in a table shared by all of them (64 parts by
hash, a lock each, ids from one counter) and builds the piece's columns itself. The
reading thread appends finished columns. At the end the strings are copied into one
buffer, in id order, so that making the Python strs reads memory front to back instead of
3.4M allocations scattered over every core's heap. The numbering of the strings now
depends on timing; nothing that leaves the parser does. The last row of every id, the
object row of every relation and the event times are worked out side by side.

Elements that no piece covers (the tail of an array, or a whole file whose elements do
not start with their id) are parsed by the reading thread with a table of its own that
starts over every 65,536 strings (`test_ocel_without_cuts_reads_like_with_cuts`).

### 30. OCEL: the frames are built without holding on to the parser's arrays (`4388bc3`)

The Python side kept every array the parser returned until the frames were done, and did
work that changed nothing on a clean log. On the Age of Empires log that was half the time
and most of the peak. Now:

- Arrays are taken out of the parser's dict as they are used, so each is freed once its
  rows are picked. The relation columns are 80 MB apiece on ten million relations.
- When no relation was left out and they are in time order already, the parser's arrays
  are the frame's columns: no gather through an index that is 0..n, no sort.
- A filter that keeps every event and a sort of events already in time order are skipped.
- Attribute names arrive as codes into a short list. They were one str per value, which
  pandas then factorized.
- When the parser has read the event times as numbers, it makes no strs for them (two
  million on this log).

Same frames on the 11 golden files, on 200 generated files with repeated ids, dangling
relations and attribute changes, and on 703 more generated documents (odd values, events
out of order, events without relations).

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| ocel.read | aoe2 | 17.13 s | 2.22 s | 7.7x | 16.74 s | 10.13 s | 4260 MB | 1219 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.10 s | 3.5x | 3.84 s | 3.51 s | 1142 MB | 570 MB | 104 MB |
| ocel.read | container-logistics | 0.17 s | 0.08 s | 2.0x | 0.17 s | 0.13 s | 151 MB | 136 MB | 104 MB |
| ocel.read | order-management | 0.01 s | 0.01 s | 1.1x | 0.01 s | 0.01 s | 106 MB | 106 MB | 104 MB |
| ocel.read | windows-events | 0.52 s | 0.13 s | 4.0x | 0.52 s | 0.34 s | 275 MB | 202 MB | 104 MB |

### 31. XES writer on all cores (`6c87713`)

The writer was one loop on one core: 2.7 s for the 2 GB of BPIC 2018. It reads Python
strs, so it cannot release the GIL, but it does not have to: the calling thread keeps the
GIL, which stops every other Python thread, and worker threads read the strs in place
meanwhile. Runs of about 4,096 rows are turned into XML side by side, and a second thread
writes each group to the file while the next one is rendered, because copying 2 GB into
the page cache (0.75 s) takes longer than producing it (0.4 s on 16 threads).

A worker cannot ask Python for anything. A run with a cell that needs it (a number in an
object column, whose text is `str(cell)`) is rendered by the calling thread instead. True
and False are recognised by their address, so a boolean attribute that some events lack
stays on the fast path.

On the Python side, numeric and date columns of plain numpy dtype are handed over as they
are. `fillna` and `astype` copied each one, 20 MB apiece on 2.5M rows, and all the copies
lived until the file was written.

Same bytes as before on BPIC 2017 and 2018 (SHA-1) and in the goldens' round trips.
`tests/test_pm_xes_write_runs.py` writes a log whole and a few cases at a time and
compares, with numbers and bools in an object column of some runs.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| xes.write | bpic2017 | 5.40 s | 0.45 s | 11.9x | 4.99 s | 1.77 s | 2398 MB | 641 MB | 585 MB |
| xes.write | bpic2018 | 13.96 s | 1.20 s | 11.6x | 13.95 s | 5.53 s | 9254 MB | 2205 MB | 2031 MB |

### 32. OCEL JSON writer on all cores, string coder merges in parallel (`b936cd4`)

The OCEL writer asked Python for every id, type and qualifier, one after another on one
core. It now works like the XES writer of section 31, and shares the part that renders
runs side by side and writes them in order (`rust_accel/src/misc/runs.rs`). Runs are 2,048
objects or events. Strs are escaped from where they are, with the escapes serde_json
writes. Attribute values that are not str (numbers, bools, numpy scalars) are turned into
JSON text once by the calling thread, so the workers need no Python for them. A run a
worker cannot finish (an id that is not a plain str, a str Python refuses to encode) is
rendered by the calling thread, which raises what the old writer raised.

With the Rust part at 0.5 s, the largest piece of an Age of Empires write was matching ten
million relation ids to event rows, which the string coder of section 13 does: it coded
its stretches on all cores and then merged them through one table on one core, 2.4M
lookups. Past 131,072 distinct texts the merge now splits the texts by hash into 64
parts, each with its own table on its own core, and numbers the distinct texts by the row
they first appear in. That is the numbering of one pass, checked against
`pandas.factorize` and `pandas.Categorical` on columns of up to two million distinct
values. Every flat task on a log with many cases gets this too.

The writers asked pandas a dozen times per file whether a column holds a str in every
cell (`infer_dtype`, one cell at a time, 30 ms per ten million). `log_all_str` answers on
all cores.

The files are byte-identical on the 11 golden logs, on 120 files with odd attribute
values, and on 140 generated logs with quotes, control characters, Latin-1, CJK and
astral characters in ids, types and qualifiers, numbers as ids, str subclasses, missing
qualifiers and lone surrogates (same error).

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| ocel.write | aoe2 | 5.21 s | 1.55 s | 3.4x | 5.21 s | 8.93 s | 4260 MB | 2169 MB | 1072 MB |
| ocel.write | boston-food-inspections | 1.44 s | 0.66 s | 2.2x | 1.44 s | 1.95 s | 1142 MB | 662 MB | 493 MB |
| ocel.write | container-logistics | not run | 0.06 s |  | not run | 0.09 s | not run | 149 MB | 137 MB |
| ocel.write | order-management | not run | 0.00 s |  | not run | 0.00 s | not run | 107 MB | 107 MB |
| ocel.write | windows-events | 0.17 s | 0.07 s | 2.4x | 0.17 s | 0.27 s | 275 MB | 239 MB | 185 MB |

### 33. The mining request paths, measured for the first time

Rounds 1 to 6 measured discovery, conformance, organisational and "advanced" mining and
the file readers and writers. The pages behind `app/services/mining/` (findings, rework,
Declare, DCR, log skeleton, LTL, batches, temporal profile) had never been timed on a big
log. On BPIC 2019 and 2018 they turned out to be the slowest requests left: findings took
10 to 15 s, Declare 8 s, an LTL check 6 s, the log skeleton 3 to 5 s. Sections 34 to 38
are what was done about that; the `mining.*` rows below are measured like every other flat
task.

The outputs of 25 of these paths on 19 logs were recorded from the unchanged build before
any of it was touched (475 results), and compared again after each change.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| mining.batches | bpic2018 | 0.00 s | 0.00 s |  | 0.00 s | 0.00 s | 408 MB | 265 MB | 228 MB |
| mining.batches | bpic2019 | 1.71 s | 0.33 s | 5.1x | 1.71 s | 0.59 s | 723 MB | 463 MB | 259 MB |
| mining.batches | bpic2019x4 | 6.87 s | 1.31 s | 5.2x | 6.87 s | 2.35 s | 2134 MB | 1219 MB | 494 MB |
| mining.batches | bpic2019x6 | 8.03 s | 1.13 s | 7.1x | 8.03 s | 2.95 s | 2809 MB | 1319 MB | 634 MB |
| mining.batches | sepsis | 0.02 s | 0.01 s | 2.6x | 0.02 s | 0.01 s | 204 MB | 204 MB | 201 MB |
| mining.bottlenecks | bpic2018 | 2.16 s | 0.53 s | 4.0x | 2.16 s | 0.64 s | 954 MB | 653 MB | 277 MB |
| mining.bottlenecks | bpic2019 | 1.31 s | 0.37 s | 3.6x | 1.31 s | 0.55 s | 834 MB | 565 MB | 308 MB |
| mining.bottlenecks | bpic2019x4 | 5.47 s | 1.32 s | 4.1x | 5.46 s | 2.23 s | 2397 MB | 1560 MB | 540 MB |
| mining.bottlenecks | bpic2019x6 | 10.22 s | 2.25 s | 4.5x | 10.22 s | 3.88 s | 3638 MB | 2234 MB | 691 MB |
| mining.bottlenecks | sepsis | 0.02 s | 0.01 s | 1.4x | 0.02 s | 0.02 s | 250 MB | 254 MB | 249 MB |
| mining.case_overlap | bpic2018 | 0.34 s | 0.06 s | 5.2x | 0.34 s | 0.18 s | 539 MB | 370 MB | 280 MB |
| mining.case_overlap | bpic2019 | 0.38 s | 0.14 s | 2.7x | 0.38 s | 0.32 s | 623 MB | 435 MB | 310 MB |
| mining.case_overlap | bpic2019x4 | 1.50 s | 0.59 s | 2.5x | 1.50 s | 1.50 s | 1488 MB | 1028 MB | 543 MB |
| mining.case_overlap | bpic2019x6 | 3.12 s | 1.02 s | 3.1x | 3.12 s | 2.65 s | 2298 MB | 1449 MB | 703 MB |
| mining.case_overlap | sepsis | 0.01 s | 0.01 s | 0.8x | 0.01 s | 0.01 s | 254 MB | 254 MB | 253 MB |
| mining.dbscan | bpic2018 | 1.96 s | 1.69 s | 1.2x | 3.13 s | 2.70 s | 1900 MB | 1748 MB | 279 MB |
| mining.dbscan | bpic2019 | 3.26 s | 0.99 s | 3.3x | 3.90 s | 1.79 s | 1009 MB | 781 MB | 310 MB |
| mining.dbscan | bpic2019x4 | 12.52 s | 1.62 s | 7.7x | 13.15 s | 3.11 s | 3097 MB | 1921 MB | 544 MB |
| mining.dbscan | bpic2019x6 | 19.69 s | 2.10 s | 9.4x | 20.32 s | 3.99 s | 4038 MB | 2746 MB | 696 MB |
| mining.dbscan | sepsis | 0.14 s | 0.14 s | 1.0x | 0.14 s | 0.14 s | 281 MB | 282 MB | 251 MB |
| mining.dcr | bpic2018 | 2.09 s | 0.71 s | 2.9x | 2.09 s | 0.96 s | 618 MB | 443 MB | 229 MB |
| mining.dcr | bpic2019 | 0.45 s | 0.20 s | 2.3x | 0.45 s | 0.39 s | 579 MB | 370 MB | 262 MB |
| mining.dcr | bpic2019x4 | 1.18 s | 0.34 s | 3.4x | 1.18 s | 1.25 s | 1516 MB | 814 MB | 494 MB |
| mining.dcr | bpic2019x6 | 2.65 s | 0.58 s | 4.5x | 2.65 s | 2.23 s | 2226 MB | 1134 MB | 643 MB |
| mining.dcr | sepsis | 0.02 s | 0.01 s | 2.9x | 0.02 s | 0.01 s | 204 MB | 206 MB | 204 MB |
| mining.decision_rules | bpic2018 | 1.07 s | 0.02 s | 54.3x | 1.07 s | 0.12 s | 683 MB | 325 MB | 277 MB |
| mining.decision_rules | bpic2019 | 5.49 s | 0.71 s | 7.8x | 5.49 s | 0.97 s | 1012 MB | 513 MB | 306 MB |
| mining.decision_rules | bpic2019x4 | 23.01 s | 1.83 s | 12.6x | 23.00 s | 3.00 s | 2936 MB | 1288 MB | 541 MB |
| mining.decision_rules | bpic2019x6 | 35.23 s | 2.59 s | 13.6x | 35.23 s | 4.71 s | 4534 MB | 1824 MB | 688 MB |
| mining.decision_rules | sepsis | 0.54 s | 0.25 s | 2.1x | 0.54 s | 0.26 s | 288 MB | 278 MB | 249 MB |
| mining.declare | bpic2018 | 8.21 s | 0.79 s | 10.4x | 8.20 s | 1.04 s | 618 MB | 449 MB | 235 MB |
| mining.declare | bpic2019 | 1.06 s | 0.19 s | 5.5x | 1.06 s | 0.39 s | 598 MB | 372 MB | 264 MB |
| mining.declare | bpic2019x4 | 1.75 s | 0.36 s | 4.8x | 1.75 s | 1.30 s | 1502 MB | 823 MB | 504 MB |
| mining.declare | bpic2019x6 | 3.24 s | 0.61 s | 5.3x | 3.24 s | 2.25 s | 2216 MB | 1135 MB | 643 MB |
| mining.declare | sepsis | 0.10 s | 0.01 s | 9.6x | 0.10 s | 0.02 s | 204 MB | 200 MB | 197 MB |
| mining.des_parameters | bpic2018 | 4.66 s | 1.32 s | 3.5x | 4.65 s | 1.46 s | 968 MB | 816 MB | 280 MB |
| mining.des_parameters | bpic2019 | 2.91 s | 1.21 s | 2.4x | 2.91 s | 1.53 s | 995 MB | 880 MB | 311 MB |
| mining.des_parameters | bpic2019x4 | 12.13 s | 5.02 s | 2.4x | 12.13 s | 6.77 s | 2988 MB | 2736 MB | 549 MB |
| mining.des_parameters | bpic2019x6 | 19.07 s | 7.54 s | 2.5x | 19.07 s | 10.32 s | 4513 MB | 3996 MB | 686 MB |
| mining.des_parameters | sepsis | 0.05 s | 0.04 s | 1.3x | 0.05 s | 0.05 s | 258 MB | 267 MB | 251 MB |
| mining.drift | bpic2018 | 6.95 s | 0.23 s | 29.7x | 6.95 s | 0.34 s | 710 MB | 535 MB | 285 MB |
| mining.drift | bpic2019 | 28.13 s | 0.20 s | 140.9x | 28.12 s | 0.36 s | 807 MB | 538 MB | 310 MB |
| mining.drift | bpic2019x4 | 114 s | 0.84 s | 135.8x | 114 s | 1.71 s | 2296 MB | 1436 MB | 541 MB |
| mining.drift | bpic2019x6 | 168 s | 1.27 s | 131.5x | 168 s | 2.88 s | 3569 MB | 2063 MB | 691 MB |
| mining.drift | sepsis | 0.17 s | 0.01 s | 15.3x | 0.17 s | 0.01 s | 259 MB | 258 MB | 252 MB |
| mining.insights | bpic2018 | 15.77 s | 1.78 s | 8.8x | 15.76 s | 1.88 s | 1422 MB | 830 MB | 283 MB |
| mining.insights | bpic2019 | 10.80 s | 1.61 s | 6.7x | 11.87 s | 2.86 s | 1142 MB | 678 MB | 310 MB |
| mining.insights | bpic2019x4 | 46.63 s | 6.01 s | 7.8x | 47.77 s | 8.02 s | 3549 MB | 1903 MB | 537 MB |
| mining.insights | bpic2019x6 | 83.86 s | 8.58 s | 9.8x | 84.98 s | 11.36 s | 4933 MB | 2721 MB | 695 MB |
| mining.insights | sepsis | 0.34 s | 0.14 s | 2.5x | 0.34 s | 0.24 s | 262 MB | 284 MB | 254 MB |
| mining.log_skeleton | bpic2018 | 5.22 s | 0.04 s | 122.9x | 5.22 s | 0.22 s | 537 MB | 312 MB | 226 MB |
| mining.log_skeleton | bpic2019 | 2.88 s | 0.09 s | 32.6x | 2.88 s | 0.40 s | 622 MB | 350 MB | 263 MB |
| mining.log_skeleton | bpic2019x4 | 9.74 s | 0.21 s | 46.7x | 9.74 s | 1.35 s | 1681 MB | 841 MB | 492 MB |
| mining.log_skeleton | bpic2019x6 | 14.80 s | 0.44 s | 33.5x | 14.80 s | 2.39 s | 2519 MB | 1212 MB | 648 MB |
| mining.log_skeleton | sepsis | 0.06 s | 0.00 s |  | 0.06 s | 0.01 s | 196 MB | 199 MB | 198 MB |
| mining.ltl | bpic2018 | 1.39 s | 0.68 s | 2.1x | 1.39 s | 0.68 s | 671 MB | 373 MB | 228 MB |
| mining.ltl | bpic2019 | 5.72 s | 0.43 s | 13.4x | 5.72 s | 0.43 s | 697 MB | 342 MB | 259 MB |
| mining.ltl | bpic2019x4 | 23.43 s | 2.23 s | 10.5x | 23.43 s | 2.23 s | 2054 MB | 803 MB | 498 MB |
| mining.ltl | bpic2019x6 | 35.41 s | 3.16 s | 11.2x | 35.40 s | 3.16 s | 3113 MB | 1100 MB | 641 MB |
| mining.ltl | sepsis | 0.03 s | 0.00 s |  | 0.03 s | 0.00 s | 209 MB | 200 MB | 200 MB |
| mining.rework | bpic2018 | 6.09 s | 0.40 s | 15.2x | 6.08 s | 0.51 s | 1119 MB | 497 MB | 235 MB |
| mining.rework | bpic2019 | 1.02 s | 0.13 s | 7.7x | 1.02 s | 0.30 s | 671 MB | 427 MB | 253 MB |
| mining.rework | bpic2019x4 | 4.60 s | 0.50 s | 9.2x | 4.60 s | 1.39 s | 2006 MB | 1192 MB | 488 MB |
| mining.rework | bpic2019x6 | 8.66 s | 0.87 s | 10.0x | 8.66 s | 2.53 s | 3132 MB | 1722 MB | 639 MB |
| mining.rework | sepsis | 0.03 s | 0.01 s | 4.7x | 0.03 s | 0.01 s | 205 MB | 203 MB | 201 MB |
| mining.root_cause | bpic2018 | 0.12 s | 0.03 s | 3.4x | 0.12 s | 0.08 s | 521 MB | 325 MB | 278 MB |
| mining.root_cause | bpic2019 | 2.06 s | 0.33 s | 6.2x | 3.14 s | 1.62 s | 692 MB | 442 MB | 312 MB |
| mining.root_cause | bpic2019x4 | 9.04 s | 1.15 s | 7.9x | 10.21 s | 3.02 s | 1770 MB | 1067 MB | 553 MB |
| mining.root_cause | bpic2019x6 | 18.45 s | 1.86 s | 9.9x | 19.61 s | 4.44 s | 2770 MB | 1481 MB | 692 MB |
| mining.root_cause | sepsis | 0.12 s | 0.07 s | 1.6x | 0.12 s | 0.08 s | 249 MB | 255 MB | 251 MB |
| mining.temporal_profile | bpic2018 | 2.90 s | 0.46 s | 6.2x | 2.90 s | 0.60 s | 1002 MB | 392 MB | 232 MB |
| mining.temporal_profile | bpic2019 | 0.69 s | 0.31 s | 2.2x | 0.69 s | 0.59 s | 649 MB | 418 MB | 260 MB |
| mining.temporal_profile | bpic2019x4 | 2.79 s | 1.33 s | 2.1x | 2.79 s | 2.91 s | 1808 MB | 1017 MB | 495 MB |
| mining.temporal_profile | bpic2019x6 | 6.06 s | 2.83 s | 2.1x | 6.05 s | 5.58 s | 2762 MB | 1468 MB | 654 MB |
| mining.temporal_profile | sepsis | 0.01 s | 0.01 s | 1.3x | 0.01 s | 0.01 s | 203 MB | 195 MB | 193 MB |
| mining.timed_declare | bpic2018 | 12.99 s | 0.18 s | 70.9x | 12.98 s | 0.28 s | 809 MB | 566 MB | 278 MB |
| mining.timed_declare | bpic2019 | 36.26 s | 0.20 s | 180.7x | 36.25 s | 0.42 s | 1370 MB | 527 MB | 309 MB |
| mining.timed_declare | bpic2019x4 | 142 s | 0.69 s | 206.8x | 142 s | 1.60 s | 4500 MB | 1396 MB | 543 MB |
| mining.timed_declare | bpic2019x6 | gave up >180s | 1.16 s |  | gave up >180s | 2.77 s | gave up >180s | 2004 MB | 695 MB |
| mining.timed_declare | sepsis | 0.16 s | 0.00 s |  | 0.16 s | 0.01 s | 261 MB | 251 MB | 250 MB |
| mining.twin_parameters | bpic2018 | 2.80 s | 0.90 s | 3.1x | 2.80 s | 1.04 s | 1118 MB | 786 MB | 277 MB |
| mining.twin_parameters | bpic2019 | 1.96 s | 0.84 s | 2.3x | 1.96 s | 1.21 s | 1047 MB | 726 MB | 311 MB |
| mining.twin_parameters | bpic2019x4 | 7.41 s | 3.08 s | 2.4x | 7.41 s | 4.66 s | 3339 MB | 2088 MB | 543 MB |
| mining.twin_parameters | bpic2019x6 | 12.11 s | 5.29 s | 2.3x | 12.11 s | 8.09 s | 4992 MB | 2972 MB | 690 MB |
| mining.twin_parameters | sepsis | 0.06 s | 0.04 s | 1.6x | 0.06 s | 0.05 s | 272 MB | 260 MB | 251 MB |

### 34. LTL check once per distinct trace (`acfc79f`)

`check_ltl` walked `groupby(case)` and built a DataFrame per case to get its activities:
20 µs a case, 5.8 s for the 250,000 cases of BPIC 2019. The formula only looks at the
sequence of activities, so it is now evaluated once per distinct trace. Cases come in the
same order as before (first appearance in time order), so the 200 sample violations are
the same ones. A categorical case column or a missing activity keeps the old loop, which
has its own answer for those.

The same commit takes two per-row Python loops out of batch detection: a `pd.Timestamp`
per batch for its start and end (now `pm/timefmt.py`, one numpy call for all of them, the
same strings), and one index lookup per case of every batch in the Rust wrapper, 1.4M
lookups on BPIC 2019.

### 35. Return-visit and routine-repeat detectors on codes (`825397c`)

Rework, bottlenecks, findings, Blueprint and the dashboard all ask
`app/services/evidence_rules.py` which hand-offs are time between visits and which
activities repeat by design. Both detectors sorted the log by case and time as strings and
then grouped and counted strings. `detect_routine_repeats` also turned every timestamp
into a `pd.Timestamp` object to look (case, time) pairs up in a Python set, and compared
the whole activity column with each activity name in turn: 5.7 s on BPIC 2018.

With case and activity as the integer codes of section 1 and times as nanoseconds, the
same counts, medians and shares come from `bincount` and `unique`. The medians are taken
over the same values in the same order, so they are the same floats. Columns that are not
plain str keep the pandas path.

### 36. Declare, DCR and log skeleton counts in Rust (`d74afe7`, `3904b61`)

`get_declare` looped over the variants and, inside each, over every ordered pair of its
activities, with two more loops for the alternate templates: 8 s for the 28,000 variants
of BPIC 2018. `discover_dcr_rules` needs two of the same counts (its "condition" is
Declare's Precedence, its "response" Declare's Response) and took 2.2 s for them.
`get_log_skeleton` first built a Python list per case with `groupby.agg(list)` and then
looped the same way: 3 to 5 s.

`rust_accel/src/misc/declare.rs` counts on all cores: `declare_counts` over variants,
`skeleton_counts` over cases read straight from the coded columns. Every count is a whole
number and the rules are comparisons of counts, so the results are the same; the Python
code that applies the rules and writes the narratives is unchanged. Logs with more than
400 activities keep the Python loops, because the counts are ten tables of n by n.
`tests/test_pm_declare_counts.py` compares the two paths on generated logs.

### 37. Temporal profile caps before it builds (`8302232`)

The native temporal profile returned a dict per deviation, 458,000 on BPIC 2018. The
wrapper rebuilt each one with an index lookup for the case id, and the caller then sorted
them and kept the 500 most severe. The wrapper now picks the 500 first (same order: a
stable sort by severity) and builds only those.

### 38. Findings share one encoding (`8302232`)

`generate_insights` runs a dozen analyses on the same frame, and each coded the case and
activity columns again. It now runs inside `shared(df)` (section 1), so they share the
codes and the case-and-time order of section 35. Its two helpers that grouped string
columns work on the codes.

Findings are still the slowest request, 6 s on BPIC 2018. What is left in them is spread
over root-cause analysis (1.6 s comparing 50 resources, a string `isin` over all cases for
each), bottlenecks, batches and several pandas group-bys of 0.2 to 0.5 s each.

### 39. Root cause: cases per resource from codes (`7ec4d36`)

`_analyze_resources` compares the case durations of the cases a resource worked on with
the rest, for the 50 busiest resources. To find those cases it dropped duplicate (case,
resource) rows as strings, grouped them into a Python list of case ids per resource, and
ran a string `isin` over all cases for each resource. With the case codes of section 1
the distinct pairs are one `np.unique` and each resource's cases a slice. The durations
compared, and so the means and p-values, are the same Series as before.

### 40. Batches without a case list each, temporal deviations picked in Rust (`01c87c8`, `59881ef`)

Two follow-ups to sections 34 and 37, after the 9.6M-event log showed batches at 4.5 s and
the temporal profile at 3.2 s.

`get_batches` shows each batch's activity, resource, size and times. The native function
also returned the cases of every batch, which the wrapper turned into lists of ids, for
300,000 batches. A `with_cases` flag, on by default, leaves them out for this caller:
4.5 s to 1.1 s on the 9.6M-event log, and 0.5 GB less at the peak.

The native temporal profile now collects deviations as tuples, sorts them by severity
(a stable sort, so ties stay in the order they were found, which is what sorting the full
list in Python gave) and builds dicts for the 500 kept. BPIC 2018: 1.0 s to 0.5 s.
`tests/test_pm_temporal_keep.py` checks the kept ones against the head of the sorted full
list on logs with many ties.

### 41. Findings group by the shared codes (`b8ebdfb`, `f3527f7`, `b282df2`)

Section 38 gave the dozen analyses behind Findings one encoding of the case and activity
columns. pandas did not use it: every `groupby(case)`, `nunique`, `value_counts` and
`sort_values` in bottlenecks, root cause, case overlap and the findings code hashed or
sorted the strings again, 34 factorizations and 113 sorts on one request.

`encoding.groupby(df, column)` hands pandas a Categorical built from the codes the request
already has, and returns a function that puts the plain ids back as the index of the
result. The result equals what grouping the strings gives, in the same order and with the
same index, so the code after it does not change. On 6.4M events a group-by of the case
column takes 0.04 to 0.09 s that way, against 0.57 s. `encoding.case_span` keeps the first
and last time of every case for the length of the request; four analyses asked for it.

Where the result was simple enough, the pandas step went away altogether:

- Start and end activities: the first and last row of every case in the order of
  `sort_values(time)`. That sort is not stable, so the same pandas call still makes the
  permutation; what is gone is the sorted copy of three columns and the group-by on it.
- The primary resource of a case (most events, alphabetically first on a tie) from one sort
  of (case, resource) numbers.
- Timestamp ties and events out of order: comparisons of neighbours in the case-and-time
  order that section 35 already builds.
- Distinct cases per activity and per hand-off in bottlenecks: one integer sort instead of
  `nunique` over case ids.
- Off-hours and weekend shares: hour and weekday from the nanoseconds.
- The drift check (first half against second half of the cases) keeps row positions
  instead of looking a million case ids up three times.
- Findings show the biggest batch. `get_batches` formatted and sorted all of them, 300,000
  on the 9.6M-event log, to have the first one picked. It takes `top=1` now.
- The case-and-time order itself comes from Rust (`log_order`, the counting sort of
  section 1) instead of `np.lexsort`: 0.4 s to 0.04 s on 6.4M events.
- Routine repeats: a "moment" (a case and a time) was found by factorizing every
  timestamp. In case-and-time order a moment is a run of rows.
- The variant rank key called `str()` on 1.85M activity names through a generator;
  `tuple(map(str, ...))` builds the same tuple in C.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| mining.bottlenecks | bpic2018 | 2.16 s | 0.53 s | 4.0x | 2.16 s | 0.64 s | 954 MB | 653 MB | 277 MB |
| mining.bottlenecks | bpic2019 | 1.31 s | 0.37 s | 3.6x | 1.31 s | 0.55 s | 834 MB | 565 MB | 308 MB |
| mining.bottlenecks | bpic2019x4 | 5.47 s | 1.32 s | 4.1x | 5.46 s | 2.23 s | 2397 MB | 1560 MB | 540 MB |
| mining.bottlenecks | bpic2019x6 | 10.22 s | 2.25 s | 4.5x | 10.22 s | 3.88 s | 3638 MB | 2234 MB | 691 MB |
| mining.bottlenecks | sepsis | 0.02 s | 0.01 s | 1.4x | 0.02 s | 0.02 s | 250 MB | 254 MB | 249 MB |
| mining.case_overlap | bpic2018 | 0.34 s | 0.06 s | 5.2x | 0.34 s | 0.18 s | 539 MB | 370 MB | 280 MB |
| mining.case_overlap | bpic2019 | 0.38 s | 0.14 s | 2.7x | 0.38 s | 0.32 s | 623 MB | 435 MB | 310 MB |
| mining.case_overlap | bpic2019x4 | 1.50 s | 0.59 s | 2.5x | 1.50 s | 1.50 s | 1488 MB | 1028 MB | 543 MB |
| mining.case_overlap | bpic2019x6 | 3.12 s | 1.02 s | 3.1x | 3.12 s | 2.65 s | 2298 MB | 1449 MB | 703 MB |
| mining.case_overlap | sepsis | 0.01 s | 0.01 s | 0.8x | 0.01 s | 0.01 s | 254 MB | 254 MB | 253 MB |
| mining.insights | bpic2018 | 15.77 s | 1.78 s | 8.8x | 15.76 s | 1.88 s | 1422 MB | 830 MB | 283 MB |
| mining.insights | bpic2019 | 10.80 s | 1.61 s | 6.7x | 11.87 s | 2.86 s | 1142 MB | 678 MB | 310 MB |
| mining.insights | bpic2019x4 | 46.63 s | 6.01 s | 7.8x | 47.77 s | 8.02 s | 3549 MB | 1903 MB | 537 MB |
| mining.insights | bpic2019x6 | 83.86 s | 8.58 s | 9.8x | 84.98 s | 11.36 s | 4933 MB | 2721 MB | 695 MB |
| mining.insights | sepsis | 0.34 s | 0.14 s | 2.5x | 0.34 s | 0.24 s | 262 MB | 284 MB | 254 MB |
| mining.rework | bpic2018 | 6.09 s | 0.40 s | 15.2x | 6.08 s | 0.51 s | 1119 MB | 497 MB | 235 MB |
| mining.rework | bpic2019 | 1.02 s | 0.13 s | 7.7x | 1.02 s | 0.30 s | 671 MB | 427 MB | 253 MB |
| mining.rework | bpic2019x4 | 4.60 s | 0.50 s | 9.2x | 4.60 s | 1.39 s | 2006 MB | 1192 MB | 488 MB |
| mining.rework | bpic2019x6 | 8.66 s | 0.87 s | 10.0x | 8.66 s | 2.53 s | 3132 MB | 1722 MB | 639 MB |
| mining.rework | sepsis | 0.03 s | 0.01 s | 4.7x | 0.03 s | 0.01 s | 205 MB | 203 MB | 201 MB |
| mining.root_cause | bpic2018 | 0.12 s | 0.03 s | 3.4x | 0.12 s | 0.08 s | 521 MB | 325 MB | 278 MB |
| mining.root_cause | bpic2019 | 2.06 s | 0.33 s | 6.2x | 3.14 s | 1.62 s | 692 MB | 442 MB | 312 MB |
| mining.root_cause | bpic2019x4 | 9.04 s | 1.15 s | 7.9x | 10.21 s | 3.02 s | 1770 MB | 1067 MB | 553 MB |
| mining.root_cause | bpic2019x6 | 18.45 s | 1.86 s | 9.9x | 19.61 s | 4.44 s | 2770 MB | 1481 MB | 692 MB |
| mining.root_cause | sepsis | 0.12 s | 0.07 s | 1.6x | 0.12 s | 0.08 s | 249 MB | 255 MB | 251 MB |

`tests/test_insights_coded_paths.py` compares each coded helper with its pandas version
on generated logs with ties, shuffled rows and missing times.

### 42. Root cause: the case durations are ranked once (`b8ebdfb`)

Root cause runs a Mann-Whitney U test per resource and per attribute value: the cases it
touches against the rest. `scipy.stats.mannwhitneyu(x[mask], x[~mask])` ranks all of `x`
on every call, a sort of every case duration, 50 times for the resources alone: 2 s on
6.4M events. The ranks and the tie correction depend only on `x`, so `_Ranks` works them
out once and a test is one sum of ranks. The steps are scipy's, in scipy's order, and a
sum of ranks is exact in floating point (ranks are multiples of one half), so the p-value
is the same number: 11,000 random comparisons against scipy, all bit-identical. A side
of eight or fewer cases without ties is scipy's exact method and still goes to scipy.

### 43. The engine methods nobody had timed (round 8)

Rounds 1 to 7 measured what `bench_switch.py` and the mining pages call. A sweep over every
`MiningEngine` method that takes a log, on BPIC 2019 and 2018, found more routes that take
seconds: drift detection 28 s, decision rules 5.8 s, DBSCAN clustering 3.1 s, the two
simulation-parameter miners 2.9 and 1.9 s (4.5 and 2.7 s on BPIC 2018). Sections 44 to 46
are about those. Six of them joined the recorded results (114 more, from the unchanged
build) and eight joined the bench.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| mining.dbscan | bpic2018 | 1.96 s | 1.69 s | 1.2x | 3.13 s | 2.70 s | 1900 MB | 1748 MB | 279 MB |
| mining.dbscan | bpic2019 | 3.26 s | 0.99 s | 3.3x | 3.90 s | 1.79 s | 1009 MB | 781 MB | 310 MB |
| mining.dbscan | bpic2019x4 | 12.52 s | 1.62 s | 7.7x | 13.15 s | 3.11 s | 3097 MB | 1921 MB | 544 MB |
| mining.dbscan | bpic2019x6 | 19.69 s | 2.10 s | 9.4x | 20.32 s | 3.99 s | 4038 MB | 2746 MB | 696 MB |
| mining.dbscan | sepsis | 0.14 s | 0.14 s | 1.0x | 0.14 s | 0.14 s | 281 MB | 282 MB | 251 MB |
| mining.decision_rules | bpic2018 | 1.07 s | 0.02 s | 54.3x | 1.07 s | 0.12 s | 683 MB | 325 MB | 277 MB |
| mining.decision_rules | bpic2019 | 5.49 s | 0.71 s | 7.8x | 5.49 s | 0.97 s | 1012 MB | 513 MB | 306 MB |
| mining.decision_rules | bpic2019x4 | 23.01 s | 1.83 s | 12.6x | 23.00 s | 3.00 s | 2936 MB | 1288 MB | 541 MB |
| mining.decision_rules | bpic2019x6 | 35.23 s | 2.59 s | 13.6x | 35.23 s | 4.71 s | 4534 MB | 1824 MB | 688 MB |
| mining.decision_rules | sepsis | 0.54 s | 0.25 s | 2.1x | 0.54 s | 0.26 s | 288 MB | 278 MB | 249 MB |
| mining.des_parameters | bpic2018 | 4.66 s | 1.32 s | 3.5x | 4.65 s | 1.46 s | 968 MB | 816 MB | 280 MB |
| mining.des_parameters | bpic2019 | 2.91 s | 1.21 s | 2.4x | 2.91 s | 1.53 s | 995 MB | 880 MB | 311 MB |
| mining.des_parameters | bpic2019x4 | 12.13 s | 5.02 s | 2.4x | 12.13 s | 6.77 s | 2988 MB | 2736 MB | 549 MB |
| mining.des_parameters | bpic2019x6 | 19.07 s | 7.54 s | 2.5x | 19.07 s | 10.32 s | 4513 MB | 3996 MB | 686 MB |
| mining.des_parameters | sepsis | 0.05 s | 0.04 s | 1.3x | 0.05 s | 0.05 s | 258 MB | 267 MB | 251 MB |
| mining.drift | bpic2018 | 6.95 s | 0.23 s | 29.7x | 6.95 s | 0.34 s | 710 MB | 535 MB | 285 MB |
| mining.drift | bpic2019 | 28.13 s | 0.20 s | 140.9x | 28.12 s | 0.36 s | 807 MB | 538 MB | 310 MB |
| mining.drift | bpic2019x4 | 114 s | 0.84 s | 135.8x | 114 s | 1.71 s | 2296 MB | 1436 MB | 541 MB |
| mining.drift | bpic2019x6 | 168 s | 1.27 s | 131.5x | 168 s | 2.88 s | 3569 MB | 2063 MB | 691 MB |
| mining.drift | sepsis | 0.17 s | 0.01 s | 15.3x | 0.17 s | 0.01 s | 259 MB | 258 MB | 252 MB |
| mining.twin_parameters | bpic2018 | 2.80 s | 0.90 s | 3.1x | 2.80 s | 1.04 s | 1118 MB | 786 MB | 277 MB |
| mining.twin_parameters | bpic2019 | 1.96 s | 0.84 s | 2.3x | 1.96 s | 1.21 s | 1047 MB | 726 MB | 311 MB |
| mining.twin_parameters | bpic2019x4 | 7.41 s | 3.08 s | 2.4x | 7.41 s | 4.66 s | 3339 MB | 2088 MB | 543 MB |
| mining.twin_parameters | bpic2019x6 | 12.11 s | 5.29 s | 2.3x | 12.11 s | 8.09 s | 4992 MB | 2972 MB | 690 MB |
| mining.twin_parameters | sepsis | 0.06 s | 0.04 s | 1.6x | 0.06 s | 0.05 s | 272 MB | 260 MB | 251 MB |

### 44. Drift detection from integer codes (`a7621bf`)

`detect_drifts` split the log into windows (a frame each), and for every window built a
frame per case, twice: once for the variants and once for the directly-follows counts.
28 s for the 250,000 cases of BPIC 2019, and it grows with the number of cases.

The log is now put in case and time order once, as codes. A new native function numbers
the variant of every case (`log_trace_variants`), and each window is a few numpy calls on
its slice: the distinct variants and their counts in order of first appearance, and the
same for the steps from one event to the next. BPIC 2019 takes 0.1 s.

The result has to match in more than its numbers. The lists of added and removed edges
are cut to five, and which five survive a tie depends on the order Python iterates a set
of edges, which depends on the order they went into the dicts. So the dicts are built in
the order the old loops built them. `tests/test_drift_coded_windows.py` compares the two
routes on generated logs for every window kind. A log whose activity names contain the
arrow that variant labels are joined with keeps the old route, because two paths could
then share a label.

### 45. Exact mean and standard deviation without a loop (`99cc7e2`)

The two simulation-parameter miners use `statistics.mean` and `statistics.stdev`. Those are
exact: they add the values as fractions and round once at the end, which costs one
`as_integer_ratio` call and a few big-integer operations per value, about a second per
million. numpy's mean is fast and differs in the last bits.

`pm/exactstats.py` gets the same fractions another way. A float is a whole number times a
power of two. numpy splits every value into the two, and adds the whole numbers of each
exponent in 64-bit integers, in halves small enough that nothing overflows (for the sum
of squares each product is split once more). Python integers then combine the few dozen
exponents, and the result is rounded once, like the standard library does. 2M values:
0.15 s against 1.3 s, same floats (`tests/test_pm_exactstats.py`, including subnormals,
values near the largest float and mixed signs).

The same commit takes the per-event Python loops out of `mine_des_parameters` (durations
per activity, edge counts, durations per edge, all in order of first appearance, from the
codes), orders its frame with `log_order`, drops a deep copy of the whole log it made
before doing anything, and makes `digital_twin_parameters` group two columns per activity
instead of a frame of every column.

A follow-up (`75e0d6c`) counts the cases per resource and picks the most common resource of each
activity from sorted (resource, case) and (activity, resource) numbers instead of
`nunique` and a `mode()` per group, and drops two more copies of the log. DES parameters
on the 9.6M-event log: 9.6 s to 7.5 s. `tests/test_des_parameters_coded.py` compares the
coded route with the pandas one on logs full of ties.

Decision rules: scikit-learn's tree sorts every class name it is given
(`np.unique` on an object array), per tree, 67 trees on BPIC 2019. The names are now
hashed into numbers in sorted order first, which is the encoding the tree arrives at, and
the names go back into the printed rules through `class_names`. 5.4 s to 2.1 s.

### 46. DBSCAN: distinct profiles by hash (`5fa76d4`)

DBSCAN clustering runs on the distinct activity profiles, each weighted by its number of
cases. Finding them was `np.unique(X, axis=0)`: a sort of the profile of every case,
2 s of the 3 s on BPIC 2019, which has 5,767 distinct profiles in 251,734 cases. The rows
are now told apart by a 64-bit hash first, checked value by value afterwards, and only
the distinct rows go through numpy's sort, so the three arrays are the same. The first
hash, a weighted sum of the bit patterns, put 44 different profiles in one bucket: simple
fractions differ only in their top bits and a product carries bits upwards only. The check
caught it; the hash now folds the top half down before and after multiplying.

What is left of this request is scikit-learn's DBSCAN itself (0.6 s on BPIC 2019, 1.2 s
and 1.2 GB on BPIC 2018).

### 47. Decision rules from codes, trees fitted on distinct rows (round 9)

Decision rules were the slowest request left on the 9.6M-event log, 12.5 s. The function
took a sorted copy of the whole frame, then handed pandas a frame per activity twice (once
for the splits, once for the joins) and turned every text attribute into category codes
per activity by hashing its strings again.

It now works on arrays. The rows are put in case and time order as a permutation
(`log_order`), next and previous activity are two shifted code arrays, the rows of an
activity are one slice of a stable argsort, and a text attribute is ranked once for the
whole log, from which the category codes of a group are the dense ranks of the values
present. `tree.score` is replaced by the leaf of every row and the most common class of
each leaf, which is what it computes after validating its input twice. That took 6.4M
events from 8.3 s to 3.6 s, of which 2.2 s were scikit-learn fitting the trees.

The second step is about those 2.2 s. Rows of one activity that agree in every attribute
and in the class are merged into one row with a weight, when that at least halves the
table. A tree fitted with weights is the same tree: its class counts are sums of whole
numbers either way, so every impurity is the same float. One thing is not automatic. The
plain tree is told the smallest leaf in rows (`min_samples_leaf`), the weighted one in
weight (`min_weight_fraction_leaf`), and the bound has to sit a quarter row under the row
count, not half a row. With half a row a node of `2 * min_leaf - 1` rows is searched for
a split where the plain tree does not search. No split exists there, so the node is a
leaf in both, but the search draws random numbers for the order of the features, and a
later tie between two features then went the other way: 2 different trees in 11,266 on
generated logs. With a quarter row, 0 in 22,674.

`tests/test_decision_rules_coded.py` compares the coded route with the frame route (kept
as the fallback for logs with missing values, numeric case ids, boolean or nullable
attributes) on 80 generated logs, plus the two that exposed the bound. The comparison
depends on how scikit-learn 1.9 builds a tree; if an upgrade changes that, this test fails
before a user sees a different rule.

How much the weights save depends on the attributes. BPIC 2019 has a resource and a
document number, and its real duplication is modest: 0.88 s to 0.58 s. The x4 and x6 logs
repeat every case, which flatters this step, so read their rows with that in mind.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| mining.decision_rules | bpic2018 | 1.07 s | 0.02 s | 54.3x | 1.07 s | 0.12 s | 683 MB | 325 MB | 277 MB |
| mining.decision_rules | bpic2019 | 5.49 s | 0.71 s | 7.8x | 5.49 s | 0.97 s | 1012 MB | 513 MB | 306 MB |
| mining.decision_rules | bpic2019x4 | 23.01 s | 1.83 s | 12.6x | 23.00 s | 3.00 s | 2936 MB | 1288 MB | 541 MB |
| mining.decision_rules | bpic2019x6 | 35.23 s | 2.59 s | 13.6x | 35.23 s | 4.71 s | 4534 MB | 1824 MB | 688 MB |
| mining.decision_rules | sepsis | 0.54 s | 0.25 s | 2.1x | 0.54 s | 0.26 s | 288 MB | 278 MB | 249 MB |

### 48. The routes outside `MiningEngine`, swept (round 9)

Round 8 left the routes of `process_analytics.py`, `analytics.py`, `overview.py`,
`dashboard_data.py`, `compliance.py`, `log_comparison.py`, the predictive service and a
few more services untimed. A sweep of 47 calls on BPIC 2019 (1.6M events) found most of
them under a second and a handful far above anything the earlier rounds dealt with:

| call | wall on BPIC 2019 |
|---|---|
| predictive: score open cases | 53 s |
| predictive: next activity | 33 s |
| predictive: outcome | 29 s |
| timed Declare, four constraints | 35 s |
| counterfactual for one case | 17 s |
| predictive: suffix | 12 s |
| predictive: remaining time | 5.2 s |
| log comparison (the log against its first half) | 2.8 s |
| causal graph | 2.4 s |
| compliance matrix, agents, inter-app graph | 1.0 to 1.2 s |

Sections 49 onwards take these in order of size.

### 49. Timed Declare on arrays (round 9)

`check_timed_declare` built a Python list of activities and a pandas Series of timestamps
for every case, then for every constraint walked every case in Python, turning the Series
into a list of `Timestamp` objects each time. Four constraints on BPIC 2019: 35 s, and it
grows with cases times constraints.

The new route puts the log in case and time order once, as arrays. A response constraint
is then "the first B at or after each row" (a running minimum from the back), a
precedence constraint "the last A before each row" (a running maximum), existence and
absence the first A of each case. The gaps of a whole constraint are computed in one
numpy expression and reduced per case.

The seconds have to be the same floats as before, and two details decide that.
`Timedelta.total_seconds()` drops everything below a microsecond, so the array version
divides the whole microseconds by 1e6 and not the nanoseconds by 1e9. And the
business-day formula is float arithmetic (floor divisions and a modulo by 7) that is
written out again operation by operation for arrays. `tests/test_timed_declare_coded.py`
compares 5,000 random pairs of timestamps with the scalar function, and the full result
with the old route on 40 generated logs with 30 constraints each (all four kinds, with and
without business days, A equal to B, activities that do not exist, unknown kinds). The old
route stays for logs with missing values, non-string ids or timestamps that are not in
nanoseconds.

No test covered this function before. It is in the recorded results now (five constraints
on 19 logs, recorded from the old build, all equal).

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| mining.timed_declare | bpic2018 | 12.99 s | 0.18 s | 70.9x | 12.98 s | 0.28 s | 809 MB | 566 MB | 278 MB |
| mining.timed_declare | bpic2019 | 36.26 s | 0.20 s | 180.7x | 36.25 s | 0.42 s | 1370 MB | 527 MB | 309 MB |
| mining.timed_declare | bpic2019x4 | 142 s | 0.69 s | 206.8x | 142 s | 1.60 s | 4500 MB | 1396 MB | 543 MB |
| mining.timed_declare | bpic2019x6 | gave up >180s | 1.16 s |  | gave up >180s | 2.77 s | gave up >180s | 2004 MB | 695 MB |
| mining.timed_declare | sepsis | 0.16 s | 0.00 s |  | 0.16 s | 0.01 s | 261 MB | 251 MB | 250 MB |

### 50. Predictive service: forests trained on several threads (round 9)

The first predictive request for a log trains its models: a random forest of 200 trees for
the outcome and one for the next activity, each once on all rows and once per case fold.
The forests were built with `n_jobs=1`, one tree after the other. Scoring the open cases
of BPIC 2019 took 52 s, nearly all of it in scikit-learn's tree builder.

The trees of a forest get their seeds before the first one is built and do not see each
other, so the forest is the same on any number of threads. `_fit` trains on
`FLOWMINER_TRAIN_THREADS` threads (default: one per core, at most 8, like the aligner)
and sets the forest back to one thread afterwards. That last part matters: when a forest
predicts on several threads, scikit-learn adds the votes of the trees in the order the
threads finish, and the last bits of a probability change from call to call. `_proba`
lets the trees vote on threads and adds the votes in tree order, which is the sum one
thread makes.

`predict_next_activity` scored every case, built three dicts per case with a Python sort,
and returned the first 200. It scores those 200. A case's score does not depend on the
other rows, so they are the same numbers.

The five predictive calls give identical results on sepsis and BPIC 2019 with 1, 8 and 16
threads and against the unchanged code (`tests/test_predictive_train_threads.py` checks
1 against 4 threads and the vote sums bit for bit). On BPIC 2019: open cases 52 s to
15 s, next activity 32 s to 7.0 s, outcome 28 s to 7.3 s, suffix 12 s to 6.5 s. More
threads mean more memory in use at once while training; the setting is there for small
machines.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| predict.next_activity | bpic2018 | gave up >180s | 136 s |  | gave up >180s | 953 s | gave up >180s | 4001 MB | 233 MB |
| predict.next_activity | bpic2019 | 33.25 s | 8.05 s | 4.1x | 34.32 s | 40.22 s | 1374 MB | 1049 MB | 262 MB |
| predict.next_activity | bpic2019x4 | 56.70 s | 12.09 s | 4.7x | 57.80 s | 44.28 s | 3574 MB | 1345 MB | 494 MB |
| predict.next_activity | bpic2019x6 | 73.09 s | 15.92 s | 4.6x | 74.24 s | 47.73 s | 4917 MB | 1860 MB | 642 MB |
| predict.next_activity | sepsis | 4.12 s | 1.73 s | 2.4x | 5.08 s | 6.48 s | 387 MB | 405 MB | 200 MB |
| predict.open_cases | bpic2018 | 2.82 s | 2.86 s | 1.0x | 3.90 s | 3.92 s | 1609 MB | 1442 MB | 229 MB |
| predict.open_cases | bpic2019 | 52.59 s | 15.90 s | 3.3x | 67.09 s | 89.08 s | 1133 MB | 1090 MB | 264 MB |
| predict.open_cases | bpic2019x4 | 55.94 s | 18.47 s | 3.0x | 70.84 s | 91.88 s | 1958 MB | 1365 MB | 489 MB |
| predict.open_cases | bpic2019x6 | 66.67 s | 30.18 s | 2.2x | 85.71 s | 118 s | 3356 MB | 2954 MB | 646 MB |
| predict.open_cases | sepsis | 8.00 s | 3.69 s | 2.2x | 12.19 s | 15.10 s | 411 MB | 430 MB | 203 MB |
| predict.outcome | bpic2018 | gave up >180s | 136 s |  | gave up >180s | 1030 s | gave up >180s | 2185 MB | 228 MB |
| predict.outcome | bpic2019 | 29.19 s | 7.66 s | 3.8x | 30.35 s | 37.61 s | 920 MB | 799 MB | 257 MB |
| predict.outcome | bpic2019x4 | 37.65 s | 16.42 s | 2.3x | 38.82 s | 54.25 s | 2483 MB | 2029 MB | 506 MB |
| predict.outcome | bpic2019x6 | 43.59 s | 22.16 s | 2.0x | 44.75 s | 58.74 s | 3657 MB | 2735 MB | 641 MB |
| predict.outcome | sepsis | 3.73 s | 1.64 s | 2.3x | 4.71 s | 5.84 s | 305 MB | 310 MB | 201 MB |

## Tried and dropped

- Fat LTO with one codegen unit in the release profile: no measurable change on alignment,
  XES reading, precision, ILP or OCEL parsing (all within run-to-run noise), and the build
  went from 10 s to 38 s. Not kept.
- Coding the OCEL string columns on all cores before taking the GIL: slower than doing it
  on one core (1.0 s against about 0.6 s on the Boston log). The strings were allocated by
  the parser thread, and twelve threads freeing them fight over that thread's allocator
  arena. Not kept. The real fix is to never allocate a String per row, which means
  interning while deserializing; that is on the list below.

- Sorting the encoded columns once per request, so that each native function reads its
  events front to back instead of through its own permutation: 0 to 10% on a log in time
  order, nothing on a log in case order, and 100 MB more memory at 9.6M events. Not kept.
- A column-wise layout of the ILP constraint table (read only the columns where the
  candidate place has an arc): no better than rows, because early candidates have arcs
  nearly everywhere. The byte-wide row table is what helped.

- Parsing the events and objects of an OCEL JSON file in batches on all cores (a scan for
  the end of each element on one core, serde on the others, symbols merged in file order):
  CPU time went from 7 s to 11 s on the Age of Empires log and wall time did not move. The
  scan, the copy into batches and the merge cost what the cores saved. Not kept. A small
  table of recently seen strings in front of the symbol table changed nothing either:
  the time is in serde's parsing, about 400 MB/s, not in the lookups.

- zlib-rs as the gzip backend, tried a second time now that the XES reading thread does
  nothing but gunzip: 2.2 to 2.3 s on BPIC 2018 against 2.1 to 2.2 s with miniz_oxide. Not
  kept. Gunzip of one stream on one core (1.4 s for 2 GB) is the floor of that read.
- 16-bit lanes for the ILP miner's constraint scan (plain x86-64 has no 32-bit vector
  multiply): CPU time moved by 2%, within noise. Not kept.
- Our own solver for the ILP subproblems: not attempted. A place and its copy with a
  self-loop on some activity have the same objective, so optima are often not unique, and
  which one comes back depends on microlp's pivoting. A different solver would return a
  different net on some logs.
- Writing the rendered XES runs to the file from several threads at their own offsets: no
  faster than one thread, on tmpfs. Replaced by one writing thread that overlaps with the
  rendering.

- A flat table of input arcs for the silent-closure search of precision (one array instead of a Vec per transition): no measurable change. Not kept.

## Correctness checks

- `tests/pm_parity` (compares with pm4py 2.7.22.4): 963 passed, 4 skipped, unchanged.
- Full backend suite at the tip (final, after round 9): 3962 passed, 14 skipped (3298 before this work, plus the tests added here).
- Differential goldens, old build against new: about 60 steps per log (service results,
  `app.services.pm` functions, `rust_accel` wrappers, XES round trip) on 21 logs, from
  generated logs of a few hundred events to BPIC 2019 x6. 1,315 steps compared, all equal, checked again after each round and at the end.
  The logs include shuffled rows, rows ordered by time, missing values, integer and
  categorical case ids and non-ASCII names. The one step that needs care is the ILP
  service result, which lists places from a Python set, so its order changes from run to
  run on the old build too; compared as sets it is equal.
- OCEL: 209 steps on 11 files (JSON 1.0 and 2.0, XML, SQLite, up to the Boston log with
  617k relations), all equal. Frames of 903 generated JSON documents equal, written files
  of 260 generated logs byte-identical.
- XES: frames hashed column by column on BPIC 2017 and 2018, equal; written files
  byte-identical; 4,000 generated documents parse the same.
- Alignments: same costs, same alignments, same visited and queued state counts.
- Parquet reader: same frame as `pd.read_parquet`, column by column.
- Mining request paths: 34 calls (findings, rework, Declare, DCR, log skeleton, LTL,
  batches, temporal profile, case explorer, organisational checks, statistics, variants,
  bottlenecks, simulation summary, and from round 8 drift detection, decision rules,
  DBSCAN, the two simulation-parameter miners and queue analysis, from round 9 the two
  stochastic conformance methods and timed Declare) on 19 logs, 646 results, all equal. 594 of them are from
  the unchanged build and 52 from that build with the four bug fixes of round 9 (see "Bugs
  fixed"). The runs still pin `PYTHONHASHSEED`, though no recorded step needs it any more.

The final pass on 2026-12-22, at the tip of the branch: suite and `pm_parity` green, flat
differential 1,315 of 1,315 equal, OCEL 209 of 209, mining 646 of 646, the generated OCEL
documents and written files byte-identical to the baseline.

## Bugs fixed

Round 9 fixed the four things round 8 had only written down. Each has its own commit and
its own test file. Their results change on purpose, so the recorded results of exactly
those steps were taken again, from the old build (`bfc8a6a`) with nothing but the four
fixes patched in: 14 entries replaced (drift detection on the 10 logs where a tie existed,
the timeline on 2 logs, the dotted chart and DBSCAN on 1 each) and 38 added (the two
stochastic methods on 19 logs). Every other entry is the one recorded before.

- `cluster_log_dbscan` raised `TypeError` on a log with a missing activity, because it
  sorted the names with `None` among them. Events without a case id or an activity are
  left out before the profiles are counted (`beede15`, `tests/test_dbscan_missing_values.py`).
- Drift detection cuts its added, removed and changed edges to five each, and ties fell
  in the order Python iterates a set of string pairs. That order changes with the hash
  seed, so two workers could list different edges for one drift. Ties go by the edge's
  names now (`0c649ce`, `tests/test_drift_tie_order.py`, which runs the detection under
  four hash seeds).
- The two stochastic conformance methods (EMD and JSD) sampled the model with an unseeded
  random playout, so one log against one model scored 0.0769, then 0.0785. The playout
  has one fixed seed, and the variant lists and sums no longer walk a set (`5019c0b`,
  `tests/test_stochastic_conformance_repeatable.py`). Both methods are part of the
  recorded results now, and they come out the same under hash seeds 0, 5 and 9.
- `get_dotted_chart` raised `TypeError` on an event without a timestamp. `get_timeline`
  raised on a categorical or string column, where the previous activity of a case's first
  event is `pd.NA`, and it had the dotted chart's bug too on any log short enough for the
  timeless events to fall inside its 5,000-event limit. Both leave out events with no
  case id, activity or timestamp, and test for missing values with `isna` (`cf55cfe`,
  `tests/test_case_explorer_missing_values.py`).

Earlier, before round 1: every `rust_accel` wrapper, SNA, case overlap and the ILP miner
panicked on a frame with a missing case id or activity (the category code -1 was used as
an index). Those rows are left out (`bfc8a6a`, `tests/test_pm_missing_values.py`). The
feature tables wrote such an event into the last case's row; they skip it now.

## Seen on the way, not changed

- `get_cases` does not raise on a log with missing values, but what it returns for such a
  log is of little use: a case whose last event has no timestamp gets the end time `NaT`
  and a `NaN` duration, and a missing activity shows up in the variant as the text `None`.
  Ingestion does not write such rows, so this only matters for frames built elsewhere.

## Left undone

Round 9 was the last round. This is what it left, biggest first, and why.

- The predictive service on BPIC 2018: outcome and next activity take 136 s each (past
  the 180 s limit before). The log has 43,809 cases of 57 events on average, so the
  20,000 sampled cases make over a million prefix rows, and each call fits four forests
  of 200 trees on them. Fewer prefix rows per case, or histogram-based trees, would cut
  it, and both change the predictions, so that is a product decision and not a
  like-for-like optimization.
- Counterfactual for one case: 17 s on BPIC 2019. Found by the sweep of section 48 and not
  looked into. It was next in line when the work stopped.
- Predictive service after section 50: open cases 15 s, next activity 7 s, outcome 7 s,
  suffix 6.5 s, remaining time 5 s on BPIC 2019. What is left is scikit-learn training on
  up to 20,000 sampled cases (the forests on 8 threads, the boosted trees on all cores
  already), `_current_state_features` and `_score_rows` with their Python loops over
  250,000 cases, and in the open-case route a top-3 sort per case in Python that
  `np.argsort(kind="stable")` over the whole table would replace.
- DES parameters 7.5 s and twin parameters 5.1 s on the 9.6M-event log. Planned for round
  9 and dropped when the sweep turned up requests five to ten times slower. DES is a
  dozen 0.1 to 0.3 s steps: the sorted frame is encoded again although the unsorted one
  already was (three string columns, 0.6 s on 6.4M events; the codes can be carried over
  with the permutation), first and last activity per case by group-by (0.5 s; they are
  the rows at the case boundaries), the pool grouping through a pandas Series (0.4 s),
  two shifts and a `notna` (0.3 s), the concurrency sort (0.3 s).
- Dotted chart (0.9 s on BPIC 2019, 1.3 s on 2018), timeline (0.5 and 1.0 s) and the case
  list (0.4 s). Round 9 fixed their crashes (see "Bugs fixed") and did not get to their
  speed. All three sort a copy of every column to return a few thousand rows and can work
  on the case-and-time order and the codes.
- Log comparison 2.8 s, causal graph 2.4 s, compliance matrix, agent mining and inter-app
  graph 1.0 to 1.2 s on BPIC 2019: measured in the sweep, not profiled.
- LTL 0.4 and 0.6 s (two pandas factorizes) and the temporal profile on the 9.6M-event log
  (2.7 s, two passes over the eventually-follows pairs on one core): on the list for
  round 9, not reached.
- Decision rules after section 47: what is left is scikit-learn on the distinct rows.
- Findings on the 9.6M-event log: 40 s after round 7, 8.3 s after round 8 (84 s before this work),
  and 2.7 GB at the peak against 4.2 GB. No single culprit is left. In order
  of size on 6.4M events: root cause 1.5 s (0.4 s of it boolean picks on a pandas Series
  per resource), bottlenecks 1.2 s (group-by median, quantile and mean over 4.8M gaps),
  batches 1.1 s (the native detection on one core, 0.5 s, and a dict per batch built in
  Rust although Findings need one), start and end counts 0.6 s (the unstable time sort
  that has to be reproduced), rework 0.5 s, temporal profile 0.4 s. The peak is the
  results of the sub-analyses plus the `int64` copies numpy makes of the codes; freeing
  each sub-result once its finding is written would take it down.
- Queue analysis 0.8 and 1.4 s, simulation summary 0.7 and 1.1 s, variants 0.5 and 0.8 s
  (the native call is 0.15 s, the rest is Python around it), LTL 0.4 and 0.6 s (two pandas
  factorizes), Declare and DCR 0.7 s each on BPIC 2018.
- Alignment: a full alignment of sepsis takes 4.9 s on 8 threads, 60% of the CPU time in
  the LP. Making the LP faster without changing which optimal solution it returns (and so
  which alignment the user sees) is not obvious. The thread count is a setting now
  (section 25).
- Clustering: 1.6 to 2.5 s, of which scikit-learn's KMeans is 1.1 to 2 s on 16 threads
  for 20,000 cases. Fewer threads may well be faster, but KMeans sums in a different order
  with a different thread count, so the labels are not guaranteed to stay the same.
- ILP miner on BPIC 2018: 2.4 s on 16 threads, three quarters of it in microlp. See the
  dropped list for why the solver stays.
- XES reading of BPIC 2018: 2.2 s, of which gunzip on one core is 1.4 s and the Python
  strs of two id columns 0.6 s. A gzip stream cannot be inflated on several cores without
  guessing block starts.
- Age of Empires OCEL: read 2.1 s, write 1.5 s. In the read, serde on all cores and the
  shared string table are 1.0 s, the Python strs 0.5 s, the frames 0.6 s. In the write,
  matching relation ids to rows is 0.4 s and pandas masks and gathers 0.5 s. The write
  still peaks 0.9 GB above the loaded log, from the long attribute tables and the id
  matching; that is the next memory item.
- Boston OCEL read: 1.1 s, half of it `_wide` in pandas (one typed column per attribute:
  `to_numeric`, `infer_objects`, `to_datetime` per column). Moving that to Rust means
  reproducing pandas' type inference exactly.
- Flat tasks on the 9.6M-event log take 0.7 to 1.0 s. DFG, edge durations and activity
  durations are three passes over the events (0.4 s together) that one pass could share.
- XES writing of BPIC 2018: 1.2 s, of which 0.75 s is the kernel copying 2 GB into the
  page cache.
- `ConformanceService.find_deviations` filters the whole frame once per deviating case. No
  route calls it today; if one ever does, it needs a grouped pass first.

To pick this up again: branch `feat/rust-core-opt`, build with `maturin develop --release` in
`backend/rust_accel`. The check scripts are in the repo now, in
`backend/scripts/opt_checks/`, with a README on how to run them and how to record the
baselines again from commit `bfc8a6a`. In short:

- `run_gold.sh <out>` then `gcmp.py <gold0> <out>`: about 60 steps per flat log on 21 logs.
- `run_gold_ocel.sh <out>` then `gcmp.py <gold0> <out>`: 11 OCEL files.
- `run_mine.sh <out> [prefixes]` then `gcmp.py <mine0> <out>`: the 34 mining paths on 19
  logs. `mine_prof.py <log> <step>` profiles one by function, `mine_lines.py <log> <step>`
  by line of app code (time in pandas or numpy counts for the app line that called it).
- `ocel_edge3.py`, `ocel_write_fuzz.py`, `xes_fuzz.py`, `xes_bench.py` for the readers and
  writers.

The baselines themselves (`gold0/`, `mine0/`, the old tree and its extension) are not in
the repo. During rounds 1 to 9 they lived in a RAM-disk scratch folder, which a reboot
clears; the README has the commands that rebuild them in about half an hour. `bench_opt.py
--tree ... --ext ...` rebuilds "before" numbers from the same old tree.

When a path is added to `mine_t.py`, record it from the old build into a new folder and
add it to the baseline with `merge_gold.py`. Run the recorded step twice first: two of the
paths tried in round 8 turned out not to repeat (see "Seen on the way").
