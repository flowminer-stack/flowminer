# Rust core optimization: report

Branch `feat/rust-core-opt`. This file is regenerated after every round by
`python backend/scripts/bench_opt.py --render` from `report.src.md` (the prose) and
`runs.jsonl` (every measurement, one JSON object per run).

**Status, 2026-12-22 early morning:** round 1 is done and verified. The "before" pass over all tasks has run; the "now" pass is running, so tables show "not run" in the now columns until it finishes and this file is rendered again. The prose of each section already carries the main before and after figures.

## How the numbers are measured

Each number is one task on one log in a fresh Python process, one process at a time
(`backend/scripts/bench_opt.py`). Wall and CPU time cover the task only, not loading the
log or importing modules. CPU is user plus system time of the process, so CPU above wall
means several cores were busy. Peak RSS is the whole process, loaded log included; "RSS at
start" is what the process held right before the task, for scale.

"before" is commit `bfc8a6a`: `feat/rust-core` after the misc track merged, plus the fix
for the missing-activity panic. "now" is the tip of this branch at the last round. The
tasks are the ones of `bench_switch.py` (the calls the app makes), on sepsis (15k events),
BPIC 2019 (1.6M), BPIC 2018 (2.5M, long traces), BPIC 2019 x4 (6.4M) and x6 (9.6M), plus
XES and OCEL file reads and an XES write.

A run is killed after 180 s and shown as "gave up". `conformance.alignment` gives the
aligner a 600 s budget, so on the big logs it runs into that limit by design, before and
now; `conformance.alignment_inline` is the same call with the 5 s budget a request gets,
so its wall time is the budget, and what changes is how many variants get aligned in it.

## End-to-end task times, before and now

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.cluster | bpic2018 | 6.74 s | not run |  | 25.41 s | not run | 795 MB | not run | 406 MB |
| advanced.cluster | bpic2019 | 5.38 s | not run |  | 19.64 s | not run | 807 MB | not run | 510 MB |
| advanced.cluster | bpic2019x4 | 5.67 s | not run |  | 20.24 s | not run | 1545 MB | not run | 1262 MB |
| advanced.cluster | bpic2019x6 | 6.60 s | not run |  | 19.90 s | not run | 2251 MB | not run | 1938 MB |
| advanced.cluster | sepsis | 0.70 s | not run |  | 2.00 s | not run | 283 MB | not run | 196 MB |
| advanced.correlation | bpic2018 | 0.44 s | not run |  | 0.44 s | not run | 519 MB | not run | 414 MB |
| advanced.correlation | bpic2019 | 0.21 s | not run |  | 0.21 s | not run | 503 MB | not run | 470 MB |
| advanced.correlation | bpic2019x4 | 0.76 s | not run |  | 0.76 s | not run | 1350 MB | not run | 1269 MB |
| advanced.correlation | bpic2019x6 | 1.29 s | not run |  | 1.29 s | not run | 2094 MB | not run | 1976 MB |
| advanced.correlation | sepsis | 0.01 s | not run |  | 0.01 s | not run | 197 MB | not run | 196 MB |
| advanced.features | bpic2018 | 0.70 s | not run |  | 0.70 s | not run | 519 MB | not run | 410 MB |
| advanced.features | bpic2019 | 0.54 s | not run |  | 0.54 s | not run | 537 MB | not run | 484 MB |
| advanced.features | bpic2019x4 | 1.09 s | not run |  | 1.09 s | not run | 1361 MB | not run | 1278 MB |
| advanced.features | bpic2019x6 | 1.56 s | not run |  | 1.56 s | not run | 2073 MB | not run | 1956 MB |
| advanced.features | sepsis | 0.04 s | not run |  | 0.04 s | not run | 198 MB | not run | 194 MB |
| advanced.ilp | bpic2018 | 20.03 s | not run |  | 20.03 s | not run | 648 MB | not run | 410 MB |
| advanced.ilp | bpic2019 | 7.92 s | not run |  | 7.92 s | not run | 516 MB | not run | 482 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | not run |  | 7.38 s | not run | 1364 MB | not run | 1282 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | not run |  | 8.87 s | not run | 2088 MB | not run | 1970 MB |
| advanced.ilp | sepsis | 0.60 s | not run |  | 0.60 s | not run | 204 MB | not run | 198 MB |
| conformance.alignment | bpic2018 | gave up >180s | not run |  | gave up >180s | not run | gave up >180s | not run |  |
| conformance.alignment | bpic2019 | gave up >180s | not run |  | gave up >180s | not run | gave up >180s | not run |  |
| conformance.alignment | bpic2019x4 | gave up >180s | not run |  | gave up >180s | not run | gave up >180s | not run |  |
| conformance.alignment | bpic2019x6 | gave up >180s | not run |  | gave up >180s | not run | gave up >180s | not run |  |
| conformance.alignment | sepsis | 14.43 s | not run |  | 115 s | not run | 254 MB | not run | 176 MB |
| conformance.alignment_inline | bpic2018 | 5.99 s | not run |  | 40.99 s | not run | 677 MB | not run | 386 MB |
| conformance.alignment_inline | bpic2019 | 5.70 s | not run |  | 40.46 s | not run | 726 MB | not run | 473 MB |
| conformance.alignment_inline | bpic2019x4 | 7.67 s | not run |  | 42.45 s | not run | 1605 MB | not run | 1199 MB |
| conformance.alignment_inline | bpic2019x6 | 9.58 s | not run |  | 44.38 s | not run | 2544 MB | not run | 1911 MB |
| conformance.alignment_inline | sepsis | 5.01 s | not run |  | 39.87 s | not run | 249 MB | not run | 178 MB |
| conformance.footprints | bpic2018 | 1.15 s | not run |  | 1.15 s | not run | 589 MB | not run | 392 MB |
| conformance.footprints | bpic2019 | 0.87 s | not run |  | 0.87 s | not run | 644 MB | not run | 463 MB |
| conformance.footprints | bpic2019x4 | 3.69 s | not run |  | 3.69 s | not run | 1675 MB | not run | 1269 MB |
| conformance.footprints | bpic2019x6 | 5.83 s | not run |  | 5.83 s | not run | 2602 MB | not run | 1968 MB |
| conformance.footprints | sepsis | 0.02 s | not run |  | 0.02 s | not run | 181 MB | not run | 176 MB |
| conformance.token_replay | bpic2018 | 6.52 s | not run |  | 6.52 s | not run | 1175 MB | not run | 390 MB |
| conformance.token_replay | bpic2019 | 4.55 s | not run |  | 4.55 s | not run | 670 MB | not run | 461 MB |
| conformance.token_replay | bpic2019x4 | 8.43 s | not run |  | 8.42 s | not run | 1974 MB | not run | 1303 MB |
| conformance.token_replay | bpic2019x6 | 12.10 s | not run |  | 12.10 s | not run | 2864 MB | not run | 1897 MB |
| conformance.token_replay | sepsis | 0.12 s | not run |  | 0.12 s | not run | 185 MB | not run | 181 MB |
| discovery.alpha | bpic2018 | 1.49 s | not run |  | 1.49 s | not run | 554 MB | not run | 386 MB |
| discovery.alpha | bpic2019 | 1.42 s | not run |  | 1.42 s | not run | 587 MB | not run | 481 MB |
| discovery.alpha | bpic2019x4 | 5.63 s | not run |  | 5.63 s | not run | 1653 MB | not run | 1247 MB |
| discovery.alpha | bpic2019x6 | 11.70 s | not run |  | 11.70 s | not run | 2532 MB | not run | 1898 MB |
| discovery.alpha | sepsis | 0.07 s | not run |  | 0.07 s | not run | 182 MB | not run | 178 MB |
| discovery.dfg | bpic2018 | 0.85 s | not run |  | 0.85 s | not run | 506 MB | not run | 396 MB |
| discovery.dfg | bpic2019 | 0.74 s | not run |  | 0.74 s | not run | 566 MB | not run | 477 MB |
| discovery.dfg | bpic2019x4 | 3.30 s | not run |  | 3.30 s | not run | 1465 MB | not run | 1271 MB |
| discovery.dfg | bpic2019x6 | 8.17 s | not run |  | 8.17 s | not run | 2214 MB | not run | 1939 MB |
| discovery.dfg | sepsis | 0.01 s | not run |  | 0.01 s | not run | 182 MB | not run | 180 MB |
| discovery.heuristic | bpic2018 | 1.48 s | not run |  | 1.48 s | not run | 558 MB | not run | 391 MB |
| discovery.heuristic | bpic2019 | 1.36 s | not run |  | 1.36 s | not run | 577 MB | not run | 471 MB |
| discovery.heuristic | bpic2019x4 | 5.43 s | not run |  | 5.43 s | not run | 1651 MB | not run | 1245 MB |
| discovery.heuristic | bpic2019x6 | 11.63 s | not run |  | 11.63 s | not run | 2542 MB | not run | 1909 MB |
| discovery.heuristic | sepsis | 0.08 s | not run |  | 0.08 s | not run | 185 MB | not run | 181 MB |
| discovery.inductive | bpic2018 | 1.63 s | not run |  | 1.63 s | not run | 558 MB | not run | 390 MB |
| discovery.inductive | bpic2019 | 1.39 s | not run |  | 1.39 s | not run | 585 MB | not run | 479 MB |
| discovery.inductive | bpic2019x4 | 5.49 s | not run |  | 5.49 s | not run | 1655 MB | not run | 1249 MB |
| discovery.inductive | bpic2019x6 | 11.60 s | not run |  | 11.59 s | not run | 2562 MB | not run | 1929 MB |
| discovery.inductive | sepsis | 0.03 s | not run |  | 0.03 s | not run | 180 MB | not run | 177 MB |
| discovery.inductive_imf | bpic2018 | 1.58 s | not run |  | 1.58 s | not run | 550 MB | not run | 382 MB |
| discovery.inductive_imf | bpic2019 | 1.32 s | not run |  | 1.32 s | not run | 567 MB | not run | 461 MB |
| discovery.inductive_imf | bpic2019x4 | 5.64 s | not run |  | 5.64 s | not run | 1705 MB | not run | 1299 MB |
| discovery.inductive_imf | bpic2019x6 | 11.58 s | not run |  | 11.58 s | not run | 2590 MB | not run | 1956 MB |
| discovery.inductive_imf | sepsis | 0.02 s | not run |  | 0.02 s | not run | 186 MB | not run | 182 MB |
| org.handover | bpic2019 | 0.39 s | not run |  | 0.39 s | not run | 616 MB | not run | 471 MB |
| org.handover | bpic2019x4 | 1.43 s | not run |  | 1.43 s | not run | 1843 MB | not run | 1309 MB |
| org.handover | bpic2019x6 | 3.15 s | not run |  | 3.14 s | not run | 2701 MB | not run | 1957 MB |
| org.handover | sepsis | 0.01 s | not run |  | 0.01 s | not run | 201 MB | not run | 197 MB |
| org.roles | bpic2019 | 0.12 s | not run |  | 0.12 s | not run | 519 MB | not run | 477 MB |
| org.roles | bpic2019x4 | 0.38 s | not run |  | 0.38 s | not run | 1417 MB | not run | 1283 MB |
| org.roles | bpic2019x6 | 0.57 s | not run |  | 0.57 s | not run | 2129 MB | not run | 1928 MB |
| org.roles | sepsis | 0.00 s | not run |  | 0.00 s | not run | 194 MB | not run | 194 MB |
| org.working_together | bpic2019 | 0.51 s | not run |  | 0.51 s | not run | 650 MB | not run | 505 MB |
| org.working_together | bpic2019x4 | 1.92 s | not run |  | 1.92 s | not run | 1803 MB | not run | 1269 MB |
| org.working_together | bpic2019x6 | 3.70 s | not run |  | 3.70 s | not run | 2696 MB | not run | 1952 MB |
| org.working_together | sepsis | 0.01 s | not run |  | 0.01 s | not run | 203 MB | not run | 198 MB |
| process_tree.imf | bpic2018 | 0.87 s | not run |  | 0.87 s | not run | 622 MB | not run | 395 MB |
| process_tree.imf | bpic2019 | 0.62 s | not run |  | 0.62 s | not run | 650 MB | not run | 491 MB |
| process_tree.imf | bpic2019x4 | 2.34 s | not run |  | 2.34 s | not run | 1829 MB | not run | 1276 MB |
| process_tree.imf | bpic2019x6 | 3.58 s | not run |  | 3.58 s | not run | 2737 MB | not run | 1883 MB |
| process_tree.imf | sepsis | 0.01 s | not run |  | 0.01 s | not run | 179 MB | not run | 175 MB |
| process_tree.pnml | bpic2018 | 0.81 s | not run |  | 0.81 s | not run | 618 MB | not run | 389 MB |
| process_tree.pnml | bpic2019 | 0.57 s | not run |  | 0.57 s | not run | 633 MB | not run | 473 MB |
| process_tree.pnml | bpic2019x4 | 2.03 s | not run |  | 2.03 s | not run | 1844 MB | not run | 1290 MB |
| process_tree.pnml | bpic2019x6 | 3.07 s | not run |  | 3.07 s | not run | 2778 MB | not run | 1923 MB |
| process_tree.pnml | sepsis | 0.03 s | not run |  | 0.03 s | not run | 186 MB | not run | 181 MB |
| xes.read | bpic2017 | 5.75 s | not run |  | 5.75 s | not run | 1426 MB | not run | 102 MB |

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
| discovery.alpha | bpic2018 | 1.49 s | not run |  | 1.49 s | not run | 554 MB | not run | 386 MB |
| discovery.alpha | bpic2019 | 1.42 s | not run |  | 1.42 s | not run | 587 MB | not run | 481 MB |
| discovery.alpha | bpic2019x4 | 5.63 s | not run |  | 5.63 s | not run | 1653 MB | not run | 1247 MB |
| discovery.alpha | bpic2019x6 | 11.70 s | not run |  | 11.70 s | not run | 2532 MB | not run | 1898 MB |
| discovery.alpha | sepsis | 0.07 s | not run |  | 0.07 s | not run | 182 MB | not run | 178 MB |
| discovery.dfg | bpic2018 | 0.85 s | not run |  | 0.85 s | not run | 506 MB | not run | 396 MB |
| discovery.dfg | bpic2019 | 0.74 s | not run |  | 0.74 s | not run | 566 MB | not run | 477 MB |
| discovery.dfg | bpic2019x4 | 3.30 s | not run |  | 3.30 s | not run | 1465 MB | not run | 1271 MB |
| discovery.dfg | bpic2019x6 | 8.17 s | not run |  | 8.17 s | not run | 2214 MB | not run | 1939 MB |
| discovery.dfg | sepsis | 0.01 s | not run |  | 0.01 s | not run | 182 MB | not run | 180 MB |
| discovery.heuristic | bpic2018 | 1.48 s | not run |  | 1.48 s | not run | 558 MB | not run | 391 MB |
| discovery.heuristic | bpic2019 | 1.36 s | not run |  | 1.36 s | not run | 577 MB | not run | 471 MB |
| discovery.heuristic | bpic2019x4 | 5.43 s | not run |  | 5.43 s | not run | 1651 MB | not run | 1245 MB |
| discovery.heuristic | bpic2019x6 | 11.63 s | not run |  | 11.63 s | not run | 2542 MB | not run | 1909 MB |
| discovery.heuristic | sepsis | 0.08 s | not run |  | 0.08 s | not run | 185 MB | not run | 181 MB |
| discovery.inductive | bpic2018 | 1.63 s | not run |  | 1.63 s | not run | 558 MB | not run | 390 MB |
| discovery.inductive | bpic2019 | 1.39 s | not run |  | 1.39 s | not run | 585 MB | not run | 479 MB |
| discovery.inductive | bpic2019x4 | 5.49 s | not run |  | 5.49 s | not run | 1655 MB | not run | 1249 MB |
| discovery.inductive | bpic2019x6 | 11.60 s | not run |  | 11.59 s | not run | 2562 MB | not run | 1929 MB |
| discovery.inductive | sepsis | 0.03 s | not run |  | 0.03 s | not run | 180 MB | not run | 177 MB |
| discovery.inductive_imf | bpic2018 | 1.58 s | not run |  | 1.58 s | not run | 550 MB | not run | 382 MB |
| discovery.inductive_imf | bpic2019 | 1.32 s | not run |  | 1.32 s | not run | 567 MB | not run | 461 MB |
| discovery.inductive_imf | bpic2019x4 | 5.64 s | not run |  | 5.64 s | not run | 1705 MB | not run | 1299 MB |
| discovery.inductive_imf | bpic2019x6 | 11.58 s | not run |  | 11.58 s | not run | 2590 MB | not run | 1956 MB |
| discovery.inductive_imf | sepsis | 0.02 s | not run |  | 0.02 s | not run | 186 MB | not run | 182 MB |
| process_tree.imf | bpic2018 | 0.87 s | not run |  | 0.87 s | not run | 622 MB | not run | 395 MB |
| process_tree.imf | bpic2019 | 0.62 s | not run |  | 0.62 s | not run | 650 MB | not run | 491 MB |
| process_tree.imf | bpic2019x4 | 2.34 s | not run |  | 2.34 s | not run | 1829 MB | not run | 1276 MB |
| process_tree.imf | bpic2019x6 | 3.58 s | not run |  | 3.58 s | not run | 2737 MB | not run | 1883 MB |
| process_tree.imf | sepsis | 0.01 s | not run |  | 0.01 s | not run | 179 MB | not run | 175 MB |
| process_tree.pnml | bpic2018 | 0.81 s | not run |  | 0.81 s | not run | 618 MB | not run | 389 MB |
| process_tree.pnml | bpic2019 | 0.57 s | not run |  | 0.57 s | not run | 633 MB | not run | 473 MB |
| process_tree.pnml | bpic2019x4 | 2.03 s | not run |  | 2.03 s | not run | 1844 MB | not run | 1290 MB |
| process_tree.pnml | bpic2019x6 | 3.07 s | not run |  | 3.07 s | not run | 2778 MB | not run | 1923 MB |
| process_tree.pnml | sepsis | 0.03 s | not run |  | 0.03 s | not run | 186 MB | not run | 181 MB |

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
| conformance.footprints | bpic2018 | 1.15 s | not run |  | 1.15 s | not run | 589 MB | not run | 392 MB |
| conformance.footprints | bpic2019 | 0.87 s | not run |  | 0.87 s | not run | 644 MB | not run | 463 MB |
| conformance.footprints | bpic2019x4 | 3.69 s | not run |  | 3.69 s | not run | 1675 MB | not run | 1269 MB |
| conformance.footprints | bpic2019x6 | 5.83 s | not run |  | 5.83 s | not run | 2602 MB | not run | 1968 MB |
| conformance.footprints | sepsis | 0.02 s | not run |  | 0.02 s | not run | 181 MB | not run | 176 MB |
| conformance.token_replay | bpic2018 | 6.52 s | not run |  | 6.52 s | not run | 1175 MB | not run | 390 MB |
| conformance.token_replay | bpic2019 | 4.55 s | not run |  | 4.55 s | not run | 670 MB | not run | 461 MB |
| conformance.token_replay | bpic2019x4 | 8.43 s | not run |  | 8.42 s | not run | 1974 MB | not run | 1303 MB |
| conformance.token_replay | bpic2019x6 | 12.10 s | not run |  | 12.10 s | not run | 2864 MB | not run | 1897 MB |
| conformance.token_replay | sepsis | 0.12 s | not run |  | 0.12 s | not run | 185 MB | not run | 181 MB |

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
| conformance.alignment | bpic2018 | gave up >180s | not run |  | gave up >180s | not run | gave up >180s | not run |  |
| conformance.alignment | bpic2019 | gave up >180s | not run |  | gave up >180s | not run | gave up >180s | not run |  |
| conformance.alignment | bpic2019x4 | gave up >180s | not run |  | gave up >180s | not run | gave up >180s | not run |  |
| conformance.alignment | bpic2019x6 | gave up >180s | not run |  | gave up >180s | not run | gave up >180s | not run |  |
| conformance.alignment | sepsis | 14.43 s | not run |  | 115 s | not run | 254 MB | not run | 176 MB |
| conformance.alignment_inline | bpic2018 | 5.99 s | not run |  | 40.99 s | not run | 677 MB | not run | 386 MB |
| conformance.alignment_inline | bpic2019 | 5.70 s | not run |  | 40.46 s | not run | 726 MB | not run | 473 MB |
| conformance.alignment_inline | bpic2019x4 | 7.67 s | not run |  | 42.45 s | not run | 1605 MB | not run | 1199 MB |
| conformance.alignment_inline | bpic2019x6 | 9.58 s | not run |  | 44.38 s | not run | 2544 MB | not run | 1911 MB |
| conformance.alignment_inline | sepsis | 5.01 s | not run |  | 39.87 s | not run | 249 MB | not run | 178 MB |

### 4. XES writing streams to disk (`4003bbf`)

`write_xes` built a reordered copy of the frame, a Python list and then a Rust String for
every text cell, the whole document as one String, and that again as bytes. The writer now
takes the row order as an array, reads text cells from the frame's own str objects and
writes the file a megabyte at a time. The bytes written are the same.

The same commit stops `discover_sna` from copying the frame to turn the resource column
into str, and `working_together` from walking every resource of the log for every case.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| org.handover | bpic2019 | 0.39 s | not run |  | 0.39 s | not run | 616 MB | not run | 471 MB |
| org.handover | bpic2019x4 | 1.43 s | not run |  | 1.43 s | not run | 1843 MB | not run | 1309 MB |
| org.handover | bpic2019x6 | 3.15 s | not run |  | 3.14 s | not run | 2701 MB | not run | 1957 MB |
| org.handover | sepsis | 0.01 s | not run |  | 0.01 s | not run | 201 MB | not run | 197 MB |
| org.roles | bpic2019 | 0.12 s | not run |  | 0.12 s | not run | 519 MB | not run | 477 MB |
| org.roles | bpic2019x4 | 0.38 s | not run |  | 0.38 s | not run | 1417 MB | not run | 1283 MB |
| org.roles | bpic2019x6 | 0.57 s | not run |  | 0.57 s | not run | 2129 MB | not run | 1928 MB |
| org.roles | sepsis | 0.00 s | not run |  | 0.00 s | not run | 194 MB | not run | 194 MB |
| org.working_together | bpic2019 | 0.51 s | not run |  | 0.51 s | not run | 650 MB | not run | 505 MB |
| org.working_together | bpic2019x4 | 1.92 s | not run |  | 1.92 s | not run | 1803 MB | not run | 1269 MB |
| org.working_together | bpic2019x6 | 3.70 s | not run |  | 3.70 s | not run | 2696 MB | not run | 1952 MB |
| org.working_together | sepsis | 0.01 s | not run |  | 0.01 s | not run | 203 MB | not run | 198 MB |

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
| xes.read | bpic2017 | 5.75 s | not run |  | 5.75 s | not run | 1426 MB | not run | 102 MB |

### 6. ILP miner on all cores, OCEL attribute tables (`c413f06`)

The ILP miner solves one integer program per causal pair, each independent of the others.
They now run on all cores and are kept in pair order, so the net is the same.

Reading an OCEL turned the long (owner, attribute, value) rows into one column per
attribute with `drop_duplicates` and `pivot`, half of the Python side of a read. That is
now a grouping by attribute code and one assignment per column.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.ilp | bpic2018 | 20.03 s | not run |  | 20.03 s | not run | 648 MB | not run | 410 MB |
| advanced.ilp | bpic2019 | 7.92 s | not run |  | 7.92 s | not run | 516 MB | not run | 482 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | not run |  | 7.38 s | not run | 1364 MB | not run | 1282 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | not run |  | 8.87 s | not run | 2088 MB | not run | 1970 MB |
| advanced.ilp | sepsis | 0.60 s | not run |  | 0.60 s | not run | 204 MB | not run | 198 MB |

### 7. Cluster and feature summaries (`6095fc8`)

`cluster_log` summarised each cluster with a `groupby.apply` and a `sort_values` per case,
and `get_features` tested every cell of the feature table on its own. Both work on whole
columns now. What is left of clustering is mostly scikit-learn's KMeans.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.cluster | bpic2018 | 6.74 s | not run |  | 25.41 s | not run | 795 MB | not run | 406 MB |
| advanced.cluster | bpic2019 | 5.38 s | not run |  | 19.64 s | not run | 807 MB | not run | 510 MB |
| advanced.cluster | bpic2019x4 | 5.67 s | not run |  | 20.24 s | not run | 1545 MB | not run | 1262 MB |
| advanced.cluster | bpic2019x6 | 6.60 s | not run |  | 19.90 s | not run | 2251 MB | not run | 1938 MB |
| advanced.cluster | sepsis | 0.70 s | not run |  | 2.00 s | not run | 283 MB | not run | 196 MB |
| advanced.correlation | bpic2018 | 0.44 s | not run |  | 0.44 s | not run | 519 MB | not run | 414 MB |
| advanced.correlation | bpic2019 | 0.21 s | not run |  | 0.21 s | not run | 503 MB | not run | 470 MB |
| advanced.correlation | bpic2019x4 | 0.76 s | not run |  | 0.76 s | not run | 1350 MB | not run | 1269 MB |
| advanced.correlation | bpic2019x6 | 1.29 s | not run |  | 1.29 s | not run | 2094 MB | not run | 1976 MB |
| advanced.correlation | sepsis | 0.01 s | not run |  | 0.01 s | not run | 197 MB | not run | 196 MB |
| advanced.features | bpic2018 | 0.70 s | not run |  | 0.70 s | not run | 519 MB | not run | 410 MB |
| advanced.features | bpic2019 | 0.54 s | not run |  | 0.54 s | not run | 537 MB | not run | 484 MB |
| advanced.features | bpic2019x4 | 1.09 s | not run |  | 1.09 s | not run | 1361 MB | not run | 1278 MB |
| advanced.features | bpic2019x6 | 1.56 s | not run |  | 1.56 s | not run | 2073 MB | not run | 1956 MB |
| advanced.features | sepsis | 0.04 s | not run |  | 0.04 s | not run | 198 MB | not run | 194 MB |

## Tried and dropped

- Fat LTO with one codegen unit in the release profile: no measurable change on alignment,
  XES reading, precision, ILP or OCEL parsing (all within run-to-run noise), and the build
  went from 10 s to 38 s. Not kept.
- Coding the OCEL string columns on all cores before taking the GIL: slower than doing it
  on one core (1.0 s against about 0.6 s on the Boston log). The strings were allocated by
  the parser thread, and twelve threads freeing them fight over that thread's allocator
  arena. Not kept. The real fix is to never allocate a String per row, which means
  interning while deserializing; that is on the list below.

## Correctness checks

- `tests/pm_parity` (compares with pm4py 2.7.22.4): 963 passed, 4 skipped, unchanged.
- Differential goldens, old build against new: about 60 steps per log (service results,
  `app.services.pm` functions, `rust_accel` wrappers, XES round trip) on 21 logs, from
  generated logs of a few hundred events to BPIC 2019 x6. 1,311 steps compared, all equal.
  The logs include shuffled rows, rows ordered by time, missing values, integer and
  categorical case ids and non-ASCII names. The one step that needs care is the ILP
  service result, which lists places from a Python set, so its order changes from run to
  run on the old build too; compared as sets it is equal.
- OCEL: 209 steps on 11 files (JSON 1.0 and 2.0, XML, SQLite, up to the Boston log with
  617k relations), all equal.
- XES: frames hashed column by column on BPIC 2017, equal; written files byte-identical.
- Alignments: same costs, same alignments, same visited and queued state counts.

## Bug fixed on the way

Every `rust_accel` wrapper, SNA, case overlap and the ILP miner panicked on a frame with a
missing case id or activity (the category code -1 was used as an index). Those rows are now
left out (`bfc8a6a`, `tests/test_pm_missing_values.py`). The feature tables wrote such an
event into the last case's row; they skip it now.

## Next

Open costs, biggest first, as of the last round:

- OCEL reading: the parsers allocate a String per row and per attribute name; interning
  while deserializing would remove most of the Rust time and memory.
- Alignment: the search outside the LP (state storage, solution vectors per node).
- Discovery on Alpha and Heuristics nets: the concurrency check over reachable markings is
  Python.
- XES reading is now bound by the XML tokenizer.
