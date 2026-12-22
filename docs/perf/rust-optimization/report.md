# Rust core optimization: report

Branch `feat/rust-core-opt`. This file is regenerated after every round by
`python backend/scripts/bench_opt.py --render` from `report.src.md` (the prose) and
`runs.jsonl` (every measurement, one JSON object per run).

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
| advanced.cluster | bpic2018 | 6.74 s | 2.79 s | 2.4x | 25.41 s | 22.12 s | 795 MB | 798 MB | 409 MB |
| advanced.cluster | bpic2019 | 5.38 s | 1.79 s | 3.0x | 19.64 s | 15.66 s | 807 MB | 787 MB | 489 MB |
| advanced.cluster | bpic2019x4 | 5.67 s | 2.31 s | 2.5x | 20.24 s | 16.58 s | 1545 MB | 1577 MB | 1293 MB |
| advanced.cluster | bpic2019x6 | 6.60 s | 2.89 s | 2.3x | 19.90 s | 16.54 s | 2251 MB | 2287 MB | 1975 MB |
| advanced.cluster | sepsis | 0.70 s | 0.52 s | 1.4x | 2.00 s | 1.72 s | 283 MB | 285 MB | 199 MB |
| advanced.correlation | bpic2018 | 0.44 s | 0.42 s | 1.0x | 0.44 s | 0.42 s | 519 MB | 499 MB | 395 MB |
| advanced.correlation | bpic2019 | 0.21 s | 0.21 s | 1.0x | 0.21 s | 0.21 s | 503 MB | 501 MB | 469 MB |
| advanced.correlation | bpic2019x4 | 0.76 s | 0.77 s | 1.0x | 0.76 s | 0.77 s | 1350 MB | 1376 MB | 1295 MB |
| advanced.correlation | bpic2019x6 | 1.29 s | 1.24 s | 1.0x | 1.29 s | 1.24 s | 2094 MB | 2094 MB | 1977 MB |
| advanced.correlation | sepsis | 0.01 s | 0.01 s | 1.2x | 0.01 s | 0.01 s | 197 MB | 200 MB | 199 MB |
| advanced.features | bpic2018 | 0.70 s | 0.46 s | 1.5x | 0.70 s | 0.46 s | 519 MB | 510 MB | 401 MB |
| advanced.features | bpic2019 | 0.54 s | 0.30 s | 1.8x | 0.54 s | 0.30 s | 537 MB | 567 MB | 509 MB |
| advanced.features | bpic2019x4 | 1.09 s | 0.86 s | 1.3x | 1.09 s | 0.86 s | 1361 MB | 1309 MB | 1227 MB |
| advanced.features | bpic2019x6 | 1.56 s | 1.35 s | 1.2x | 1.56 s | 1.35 s | 2073 MB | 2106 MB | 1989 MB |
| advanced.features | sepsis | 0.04 s | 0.03 s | 1.6x | 0.04 s | 0.03 s | 198 MB | 202 MB | 197 MB |
| advanced.ilp | bpic2018 | 20.03 s | 4.20 s | 4.8x | 20.03 s | 48.72 s | 648 MB | 863 MB | 403 MB |
| advanced.ilp | bpic2019 | 7.92 s | 1.50 s | 5.3x | 7.92 s | 15.89 s | 516 MB | 630 MB | 475 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | 1.70 s | 4.3x | 7.38 s | 14.34 s | 1364 MB | 1431 MB | 1279 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | 2.41 s | 3.7x | 8.87 s | 17.03 s | 2088 MB | 2096 MB | 1925 MB |
| advanced.ilp | sepsis | 0.60 s | 0.11 s | 5.4x | 0.60 s | 1.28 s | 204 MB | 249 MB | 197 MB |
| conformance.alignment | bpic2018 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | bpic2019 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | bpic2019x4 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | bpic2019x6 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | sepsis | 14.43 s | 5.50 s | 2.6x | 115 s | 42.92 s | 254 MB | 263 MB | 184 MB |
| conformance.alignment_inline | bpic2018 | 5.99 s | 5.28 s | 1.1x | 40.99 s | 40.27 s | 677 MB | 640 MB | 382 MB |
| conformance.alignment_inline | bpic2019 | 5.70 s | 5.30 s | 1.1x | 40.46 s | 39.81 s | 726 MB | 726 MB | 467 MB |
| conformance.alignment_inline | bpic2019x4 | 7.67 s | 6.01 s | 1.3x | 42.45 s | 40.82 s | 1605 MB | 1747 MB | 1241 MB |
| conformance.alignment_inline | bpic2019x6 | 9.58 s | 6.66 s | 1.4x | 44.38 s | 41.41 s | 2544 MB | 2573 MB | 1892 MB |
| conformance.alignment_inline | sepsis | 5.01 s | 4.83 s | 1.0x | 39.87 s | 38.08 s | 249 MB | 259 MB | 183 MB |
| conformance.footprints | bpic2018 | 1.15 s | 0.34 s | 3.4x | 1.15 s | 0.34 s | 589 MB | 521 MB | 372 MB |
| conformance.footprints | bpic2019 | 0.87 s | 0.23 s | 3.8x | 0.87 s | 0.23 s | 644 MB | 588 MB | 479 MB |
| conformance.footprints | bpic2019x4 | 3.69 s | 0.77 s | 4.8x | 3.69 s | 0.77 s | 1675 MB | 1621 MB | 1285 MB |
| conformance.footprints | bpic2019x6 | 5.83 s | 1.30 s | 4.5x | 5.83 s | 1.30 s | 2602 MB | 2338 MB | 1912 MB |
| conformance.footprints | sepsis | 0.02 s | 0.01 s | 2.5x | 0.02 s | 0.01 s | 181 MB | 181 MB | 179 MB |
| conformance.token_replay | bpic2018 | 6.52 s | 0.99 s | 6.6x | 6.52 s | 2.88 s | 1175 MB | 834 MB | 386 MB |
| conformance.token_replay | bpic2019 | 4.55 s | 0.53 s | 8.7x | 4.55 s | 3.53 s | 670 MB | 727 MB | 485 MB |
| conformance.token_replay | bpic2019x4 | 8.43 s | 1.12 s | 7.5x | 8.42 s | 4.17 s | 1974 MB | 1689 MB | 1267 MB |
| conformance.token_replay | bpic2019x6 | 12.10 s | 1.76 s | 6.9x | 12.10 s | 4.75 s | 2864 MB | 2512 MB | 1921 MB |
| conformance.token_replay | sepsis | 0.12 s | 0.02 s | 7.3x | 0.12 s | 0.13 s | 185 MB | 203 MB | 182 MB |
| discovery.alpha | bpic2018 | 1.49 s | 0.36 s | 4.2x | 1.49 s | 0.36 s | 554 MB | 509 MB | 394 MB |
| discovery.alpha | bpic2019 | 1.42 s | 0.31 s | 4.6x | 1.42 s | 0.31 s | 587 MB | 572 MB | 475 MB |
| discovery.alpha | bpic2019x4 | 5.63 s | 1.05 s | 5.4x | 5.63 s | 1.05 s | 1653 MB | 1647 MB | 1261 MB |
| discovery.alpha | bpic2019x6 | 11.70 s | 1.79 s | 6.5x | 11.70 s | 1.79 s | 2532 MB | 2404 MB | 1911 MB |
| discovery.alpha | sepsis | 0.07 s | 0.06 s | 1.3x | 0.07 s | 0.06 s | 182 MB | 185 MB | 182 MB |
| discovery.dfg | bpic2018 | 0.85 s | 0.15 s | 5.5x | 0.85 s | 0.15 s | 506 MB | 470 MB | 380 MB |
| discovery.dfg | bpic2019 | 0.74 s | 0.17 s | 4.4x | 0.74 s | 0.17 s | 566 MB | 565 MB | 489 MB |
| discovery.dfg | bpic2019x4 | 3.30 s | 0.81 s | 4.1x | 3.30 s | 0.81 s | 1465 MB | 1543 MB | 1259 MB |
| discovery.dfg | bpic2019x6 | 8.17 s | 1.42 s | 5.7x | 8.17 s | 1.42 s | 2214 MB | 2318 MB | 1915 MB |
| discovery.dfg | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 182 MB | 177 MB | 177 MB |
| discovery.heuristic | bpic2018 | 1.48 s | 0.30 s | 4.9x | 1.48 s | 0.30 s | 558 MB | 501 MB | 388 MB |
| discovery.heuristic | bpic2019 | 1.36 s | 0.27 s | 5.0x | 1.36 s | 0.27 s | 577 MB | 591 MB | 492 MB |
| discovery.heuristic | bpic2019x4 | 5.43 s | 1.03 s | 5.3x | 5.43 s | 1.03 s | 1651 MB | 1643 MB | 1271 MB |
| discovery.heuristic | bpic2019x6 | 11.63 s | 1.84 s | 6.3x | 11.63 s | 1.84 s | 2542 MB | 2421 MB | 1914 MB |
| discovery.heuristic | sepsis | 0.08 s | 0.08 s | 1.1x | 0.08 s | 0.08 s | 185 MB | 186 MB | 183 MB |
| discovery.inductive | bpic2018 | 1.63 s | 0.37 s | 4.4x | 1.63 s | 0.37 s | 558 MB | 533 MB | 396 MB |
| discovery.inductive | bpic2019 | 1.39 s | 0.28 s | 5.0x | 1.39 s | 0.28 s | 585 MB | 568 MB | 463 MB |
| discovery.inductive | bpic2019x4 | 5.49 s | 0.98 s | 5.6x | 5.49 s | 0.98 s | 1655 MB | 1654 MB | 1283 MB |
| discovery.inductive | bpic2019x6 | 11.60 s | 1.72 s | 6.7x | 11.59 s | 1.72 s | 2562 MB | 2449 MB | 1946 MB |
| discovery.inductive | sepsis | 0.03 s | 0.01 s | 2.7x | 0.03 s | 0.01 s | 180 MB | 183 MB | 181 MB |
| discovery.inductive_imf | bpic2018 | 1.58 s | 0.30 s | 5.3x | 1.58 s | 0.30 s | 550 MB | 512 MB | 382 MB |
| discovery.inductive_imf | bpic2019 | 1.32 s | 0.27 s | 4.9x | 1.32 s | 0.27 s | 567 MB | 591 MB | 483 MB |
| discovery.inductive_imf | bpic2019x4 | 5.64 s | 0.98 s | 5.7x | 5.64 s | 0.98 s | 1705 MB | 1626 MB | 1245 MB |
| discovery.inductive_imf | bpic2019x6 | 11.58 s | 1.77 s | 6.6x | 11.58 s | 1.77 s | 2590 MB | 2378 MB | 1892 MB |
| discovery.inductive_imf | sepsis | 0.02 s | 0.01 s | 1.8x | 0.02 s | 0.01 s | 186 MB | 185 MB | 183 MB |
| ocel.read | aoe2 | 17.13 s | 7.81 s | 2.2x | 16.74 s | 7.81 s | 4260 MB | 3315 MB | 103 MB |
| ocel.read | boston-food-inspections | 3.84 s | 2.13 s | 1.8x | 3.84 s | 2.13 s | 1142 MB | 677 MB | 103 MB |
| ocel.read | container-logistics | 0.17 s | 0.11 s | 1.5x | 0.17 s | 0.11 s | 151 MB | 138 MB | 103 MB |
| ocel.read | order-management | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 106 MB | 105 MB | 103 MB |
| ocel.read | windows-events | 0.52 s | 0.28 s | 1.9x | 0.52 s | 0.28 s | 275 MB | 257 MB | 103 MB |
| org.handover | bpic2019 | 0.39 s | 0.15 s | 2.5x | 0.39 s | 0.15 s | 616 MB | 584 MB | 499 MB |
| org.handover | bpic2019x4 | 1.43 s | 0.65 s | 2.2x | 1.43 s | 0.65 s | 1843 MB | 1621 MB | 1307 MB |
| org.handover | bpic2019x6 | 3.15 s | 1.16 s | 2.7x | 3.14 s | 1.16 s | 2701 MB | 2355 MB | 1945 MB |
| org.handover | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 201 MB | 201 MB | 202 MB |
| org.roles | bpic2019 | 0.12 s | 0.05 s | 2.2x | 0.12 s | 0.05 s | 519 MB | 528 MB | 509 MB |
| org.roles | bpic2019x4 | 0.38 s | 0.16 s | 2.3x | 0.38 s | 0.16 s | 1417 MB | 1334 MB | 1261 MB |
| org.roles | bpic2019x6 | 0.57 s | 0.27 s | 2.1x | 0.57 s | 0.27 s | 2129 MB | 2105 MB | 1995 MB |
| org.roles | sepsis | 0.00 s | 0.00 s |  | 0.00 s | 0.00 s | 194 MB | 202 MB | 203 MB |
| org.working_together | bpic2019 | 0.51 s | 0.17 s | 3.0x | 0.51 s | 0.17 s | 650 MB | 558 MB | 479 MB |
| org.working_together | bpic2019x4 | 1.92 s | 0.73 s | 2.6x | 1.92 s | 0.73 s | 1803 MB | 1586 MB | 1257 MB |
| org.working_together | bpic2019x6 | 3.70 s | 1.23 s | 3.0x | 3.70 s | 1.23 s | 2696 MB | 2375 MB | 1959 MB |
| org.working_together | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 203 MB | 199 MB | 199 MB |
| process_tree.imf | bpic2018 | 0.87 s | 0.17 s | 5.2x | 0.87 s | 0.17 s | 622 MB | 475 MB | 386 MB |
| process_tree.imf | bpic2019 | 0.62 s | 0.18 s | 3.5x | 0.62 s | 0.18 s | 650 MB | 523 MB | 455 MB |
| process_tree.imf | bpic2019x4 | 2.34 s | 0.48 s | 4.9x | 2.34 s | 0.48 s | 1829 MB | 1437 MB | 1235 MB |
| process_tree.imf | bpic2019x6 | 3.58 s | 0.65 s | 5.5x | 3.58 s | 0.65 s | 2737 MB | 2285 MB | 1961 MB |
| process_tree.imf | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 179 MB | 183 MB | 183 MB |
| process_tree.pnml | bpic2018 | 0.81 s | 0.20 s | 4.0x | 0.81 s | 0.20 s | 618 MB | 487 MB | 394 MB |
| process_tree.pnml | bpic2019 | 0.57 s | 0.24 s | 2.4x | 0.57 s | 0.24 s | 633 MB | 551 MB | 475 MB |
| process_tree.pnml | bpic2019x4 | 2.03 s | 0.77 s | 2.6x | 2.03 s | 0.77 s | 1844 MB | 1506 MB | 1247 MB |
| process_tree.pnml | bpic2019x6 | 3.07 s | 1.07 s | 2.9x | 3.07 s | 1.07 s | 2778 MB | 2238 MB | 1864 MB |
| process_tree.pnml | sepsis | 0.03 s | 0.01 s | 1.9x | 0.03 s | 0.01 s | 186 MB | 183 MB | 180 MB |
| xes.read | bpic2017 | 5.75 s | 1.11 s | 5.2x | 5.75 s | 3.32 s | 1426 MB | 498 MB | 104 MB |
| xes.read | bpic2018 | 21.83 s | 4.86 s | 4.5x | 21.83 s | 11.96 s | 5156 MB | 1795 MB | 105 MB |
| xes.write | bpic2017 | 5.40 s | 2.06 s | 2.6x | 4.99 s | 2.06 s | 2398 MB | 636 MB | 636 MB |
| xes.write | bpic2018 | 13.96 s | 7.50 s | 1.9x | 13.95 s | 7.49 s | 9254 MB | 2213 MB | 2149 MB |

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
| discovery.alpha | bpic2018 | 1.49 s | 0.36 s | 4.2x | 1.49 s | 0.36 s | 554 MB | 509 MB | 394 MB |
| discovery.alpha | bpic2019 | 1.42 s | 0.31 s | 4.6x | 1.42 s | 0.31 s | 587 MB | 572 MB | 475 MB |
| discovery.alpha | bpic2019x4 | 5.63 s | 1.05 s | 5.4x | 5.63 s | 1.05 s | 1653 MB | 1647 MB | 1261 MB |
| discovery.alpha | bpic2019x6 | 11.70 s | 1.79 s | 6.5x | 11.70 s | 1.79 s | 2532 MB | 2404 MB | 1911 MB |
| discovery.alpha | sepsis | 0.07 s | 0.06 s | 1.3x | 0.07 s | 0.06 s | 182 MB | 185 MB | 182 MB |
| discovery.dfg | bpic2018 | 0.85 s | 0.15 s | 5.5x | 0.85 s | 0.15 s | 506 MB | 470 MB | 380 MB |
| discovery.dfg | bpic2019 | 0.74 s | 0.17 s | 4.4x | 0.74 s | 0.17 s | 566 MB | 565 MB | 489 MB |
| discovery.dfg | bpic2019x4 | 3.30 s | 0.81 s | 4.1x | 3.30 s | 0.81 s | 1465 MB | 1543 MB | 1259 MB |
| discovery.dfg | bpic2019x6 | 8.17 s | 1.42 s | 5.7x | 8.17 s | 1.42 s | 2214 MB | 2318 MB | 1915 MB |
| discovery.dfg | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 182 MB | 177 MB | 177 MB |
| discovery.heuristic | bpic2018 | 1.48 s | 0.30 s | 4.9x | 1.48 s | 0.30 s | 558 MB | 501 MB | 388 MB |
| discovery.heuristic | bpic2019 | 1.36 s | 0.27 s | 5.0x | 1.36 s | 0.27 s | 577 MB | 591 MB | 492 MB |
| discovery.heuristic | bpic2019x4 | 5.43 s | 1.03 s | 5.3x | 5.43 s | 1.03 s | 1651 MB | 1643 MB | 1271 MB |
| discovery.heuristic | bpic2019x6 | 11.63 s | 1.84 s | 6.3x | 11.63 s | 1.84 s | 2542 MB | 2421 MB | 1914 MB |
| discovery.heuristic | sepsis | 0.08 s | 0.08 s | 1.1x | 0.08 s | 0.08 s | 185 MB | 186 MB | 183 MB |
| discovery.inductive | bpic2018 | 1.63 s | 0.37 s | 4.4x | 1.63 s | 0.37 s | 558 MB | 533 MB | 396 MB |
| discovery.inductive | bpic2019 | 1.39 s | 0.28 s | 5.0x | 1.39 s | 0.28 s | 585 MB | 568 MB | 463 MB |
| discovery.inductive | bpic2019x4 | 5.49 s | 0.98 s | 5.6x | 5.49 s | 0.98 s | 1655 MB | 1654 MB | 1283 MB |
| discovery.inductive | bpic2019x6 | 11.60 s | 1.72 s | 6.7x | 11.59 s | 1.72 s | 2562 MB | 2449 MB | 1946 MB |
| discovery.inductive | sepsis | 0.03 s | 0.01 s | 2.7x | 0.03 s | 0.01 s | 180 MB | 183 MB | 181 MB |
| discovery.inductive_imf | bpic2018 | 1.58 s | 0.30 s | 5.3x | 1.58 s | 0.30 s | 550 MB | 512 MB | 382 MB |
| discovery.inductive_imf | bpic2019 | 1.32 s | 0.27 s | 4.9x | 1.32 s | 0.27 s | 567 MB | 591 MB | 483 MB |
| discovery.inductive_imf | bpic2019x4 | 5.64 s | 0.98 s | 5.7x | 5.64 s | 0.98 s | 1705 MB | 1626 MB | 1245 MB |
| discovery.inductive_imf | bpic2019x6 | 11.58 s | 1.77 s | 6.6x | 11.58 s | 1.77 s | 2590 MB | 2378 MB | 1892 MB |
| discovery.inductive_imf | sepsis | 0.02 s | 0.01 s | 1.8x | 0.02 s | 0.01 s | 186 MB | 185 MB | 183 MB |
| process_tree.imf | bpic2018 | 0.87 s | 0.17 s | 5.2x | 0.87 s | 0.17 s | 622 MB | 475 MB | 386 MB |
| process_tree.imf | bpic2019 | 0.62 s | 0.18 s | 3.5x | 0.62 s | 0.18 s | 650 MB | 523 MB | 455 MB |
| process_tree.imf | bpic2019x4 | 2.34 s | 0.48 s | 4.9x | 2.34 s | 0.48 s | 1829 MB | 1437 MB | 1235 MB |
| process_tree.imf | bpic2019x6 | 3.58 s | 0.65 s | 5.5x | 3.58 s | 0.65 s | 2737 MB | 2285 MB | 1961 MB |
| process_tree.imf | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 179 MB | 183 MB | 183 MB |
| process_tree.pnml | bpic2018 | 0.81 s | 0.20 s | 4.0x | 0.81 s | 0.20 s | 618 MB | 487 MB | 394 MB |
| process_tree.pnml | bpic2019 | 0.57 s | 0.24 s | 2.4x | 0.57 s | 0.24 s | 633 MB | 551 MB | 475 MB |
| process_tree.pnml | bpic2019x4 | 2.03 s | 0.77 s | 2.6x | 2.03 s | 0.77 s | 1844 MB | 1506 MB | 1247 MB |
| process_tree.pnml | bpic2019x6 | 3.07 s | 1.07 s | 2.9x | 3.07 s | 1.07 s | 2778 MB | 2238 MB | 1864 MB |
| process_tree.pnml | sepsis | 0.03 s | 0.01 s | 1.9x | 0.03 s | 0.01 s | 186 MB | 183 MB | 180 MB |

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
| conformance.footprints | bpic2018 | 1.15 s | 0.34 s | 3.4x | 1.15 s | 0.34 s | 589 MB | 521 MB | 372 MB |
| conformance.footprints | bpic2019 | 0.87 s | 0.23 s | 3.8x | 0.87 s | 0.23 s | 644 MB | 588 MB | 479 MB |
| conformance.footprints | bpic2019x4 | 3.69 s | 0.77 s | 4.8x | 3.69 s | 0.77 s | 1675 MB | 1621 MB | 1285 MB |
| conformance.footprints | bpic2019x6 | 5.83 s | 1.30 s | 4.5x | 5.83 s | 1.30 s | 2602 MB | 2338 MB | 1912 MB |
| conformance.footprints | sepsis | 0.02 s | 0.01 s | 2.5x | 0.02 s | 0.01 s | 181 MB | 181 MB | 179 MB |
| conformance.token_replay | bpic2018 | 6.52 s | 0.99 s | 6.6x | 6.52 s | 2.88 s | 1175 MB | 834 MB | 386 MB |
| conformance.token_replay | bpic2019 | 4.55 s | 0.53 s | 8.7x | 4.55 s | 3.53 s | 670 MB | 727 MB | 485 MB |
| conformance.token_replay | bpic2019x4 | 8.43 s | 1.12 s | 7.5x | 8.42 s | 4.17 s | 1974 MB | 1689 MB | 1267 MB |
| conformance.token_replay | bpic2019x6 | 12.10 s | 1.76 s | 6.9x | 12.10 s | 4.75 s | 2864 MB | 2512 MB | 1921 MB |
| conformance.token_replay | sepsis | 0.12 s | 0.02 s | 7.3x | 0.12 s | 0.13 s | 185 MB | 203 MB | 182 MB |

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
| conformance.alignment | sepsis | 14.43 s | 5.50 s | 2.6x | 115 s | 42.92 s | 254 MB | 263 MB | 184 MB |
| conformance.alignment_inline | bpic2018 | 5.99 s | 5.28 s | 1.1x | 40.99 s | 40.27 s | 677 MB | 640 MB | 382 MB |
| conformance.alignment_inline | bpic2019 | 5.70 s | 5.30 s | 1.1x | 40.46 s | 39.81 s | 726 MB | 726 MB | 467 MB |
| conformance.alignment_inline | bpic2019x4 | 7.67 s | 6.01 s | 1.3x | 42.45 s | 40.82 s | 1605 MB | 1747 MB | 1241 MB |
| conformance.alignment_inline | bpic2019x6 | 9.58 s | 6.66 s | 1.4x | 44.38 s | 41.41 s | 2544 MB | 2573 MB | 1892 MB |
| conformance.alignment_inline | sepsis | 5.01 s | 4.83 s | 1.0x | 39.87 s | 38.08 s | 249 MB | 259 MB | 183 MB |

### 4. XES writing streams to disk (`4003bbf`)

`write_xes` built a reordered copy of the frame, a Python list and then a Rust String for
every text cell, the whole document as one String, and that again as bytes. The writer now
takes the row order as an array, reads text cells from the frame's own str objects and
writes the file a megabyte at a time. The bytes written are the same.

The same commit stops `discover_sna` from copying the frame to turn the resource column
into str, and `working_together` from walking every resource of the log for every case.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| org.handover | bpic2019 | 0.39 s | 0.15 s | 2.5x | 0.39 s | 0.15 s | 616 MB | 584 MB | 499 MB |
| org.handover | bpic2019x4 | 1.43 s | 0.65 s | 2.2x | 1.43 s | 0.65 s | 1843 MB | 1621 MB | 1307 MB |
| org.handover | bpic2019x6 | 3.15 s | 1.16 s | 2.7x | 3.14 s | 1.16 s | 2701 MB | 2355 MB | 1945 MB |
| org.handover | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 201 MB | 201 MB | 202 MB |
| org.roles | bpic2019 | 0.12 s | 0.05 s | 2.2x | 0.12 s | 0.05 s | 519 MB | 528 MB | 509 MB |
| org.roles | bpic2019x4 | 0.38 s | 0.16 s | 2.3x | 0.38 s | 0.16 s | 1417 MB | 1334 MB | 1261 MB |
| org.roles | bpic2019x6 | 0.57 s | 0.27 s | 2.1x | 0.57 s | 0.27 s | 2129 MB | 2105 MB | 1995 MB |
| org.roles | sepsis | 0.00 s | 0.00 s |  | 0.00 s | 0.00 s | 194 MB | 202 MB | 203 MB |
| org.working_together | bpic2019 | 0.51 s | 0.17 s | 3.0x | 0.51 s | 0.17 s | 650 MB | 558 MB | 479 MB |
| org.working_together | bpic2019x4 | 1.92 s | 0.73 s | 2.6x | 1.92 s | 0.73 s | 1803 MB | 1586 MB | 1257 MB |
| org.working_together | bpic2019x6 | 3.70 s | 1.23 s | 3.0x | 3.70 s | 1.23 s | 2696 MB | 2375 MB | 1959 MB |
| org.working_together | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 203 MB | 199 MB | 199 MB |
| xes.write | bpic2017 | 5.40 s | 2.06 s | 2.6x | 4.99 s | 2.06 s | 2398 MB | 636 MB | 636 MB |
| xes.write | bpic2018 | 13.96 s | 7.50 s | 1.9x | 13.95 s | 7.49 s | 9254 MB | 2213 MB | 2149 MB |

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
| xes.read | bpic2017 | 5.75 s | 1.11 s | 5.2x | 5.75 s | 3.32 s | 1426 MB | 498 MB | 104 MB |
| xes.read | bpic2018 | 21.83 s | 4.86 s | 4.5x | 21.83 s | 11.96 s | 5156 MB | 1795 MB | 105 MB |

### 6. ILP miner on all cores, OCEL attribute tables (`c413f06`)

The ILP miner solves one integer program per causal pair, each independent of the others.
They now run on all cores and are kept in pair order, so the net is the same.

Reading an OCEL turned the long (owner, attribute, value) rows into one column per
attribute with `drop_duplicates` and `pivot`, half of the Python side of a read. That is
now a grouping by attribute code and one assignment per column.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.ilp | bpic2018 | 20.03 s | 4.20 s | 4.8x | 20.03 s | 48.72 s | 648 MB | 863 MB | 403 MB |
| advanced.ilp | bpic2019 | 7.92 s | 1.50 s | 5.3x | 7.92 s | 15.89 s | 516 MB | 630 MB | 475 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | 1.70 s | 4.3x | 7.38 s | 14.34 s | 1364 MB | 1431 MB | 1279 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | 2.41 s | 3.7x | 8.87 s | 17.03 s | 2088 MB | 2096 MB | 1925 MB |
| advanced.ilp | sepsis | 0.60 s | 0.11 s | 5.4x | 0.60 s | 1.28 s | 204 MB | 249 MB | 197 MB |

### 7. Cluster and feature summaries (`6095fc8`)

`cluster_log` summarised each cluster with a `groupby.apply` and a `sort_values` per case,
and `get_features` tested every cell of the feature table on its own. Both work on whole
columns now. What is left of clustering is mostly scikit-learn's KMeans.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.cluster | bpic2018 | 6.74 s | 2.79 s | 2.4x | 25.41 s | 22.12 s | 795 MB | 798 MB | 409 MB |
| advanced.cluster | bpic2019 | 5.38 s | 1.79 s | 3.0x | 19.64 s | 15.66 s | 807 MB | 787 MB | 489 MB |
| advanced.cluster | bpic2019x4 | 5.67 s | 2.31 s | 2.5x | 20.24 s | 16.58 s | 1545 MB | 1577 MB | 1293 MB |
| advanced.cluster | bpic2019x6 | 6.60 s | 2.89 s | 2.3x | 19.90 s | 16.54 s | 2251 MB | 2287 MB | 1975 MB |
| advanced.cluster | sepsis | 0.70 s | 0.52 s | 1.4x | 2.00 s | 1.72 s | 283 MB | 285 MB | 199 MB |
| advanced.correlation | bpic2018 | 0.44 s | 0.42 s | 1.0x | 0.44 s | 0.42 s | 519 MB | 499 MB | 395 MB |
| advanced.correlation | bpic2019 | 0.21 s | 0.21 s | 1.0x | 0.21 s | 0.21 s | 503 MB | 501 MB | 469 MB |
| advanced.correlation | bpic2019x4 | 0.76 s | 0.77 s | 1.0x | 0.76 s | 0.77 s | 1350 MB | 1376 MB | 1295 MB |
| advanced.correlation | bpic2019x6 | 1.29 s | 1.24 s | 1.0x | 1.29 s | 1.24 s | 2094 MB | 2094 MB | 1977 MB |
| advanced.correlation | sepsis | 0.01 s | 0.01 s | 1.2x | 0.01 s | 0.01 s | 197 MB | 200 MB | 199 MB |
| advanced.features | bpic2018 | 0.70 s | 0.46 s | 1.5x | 0.70 s | 0.46 s | 519 MB | 510 MB | 401 MB |
| advanced.features | bpic2019 | 0.54 s | 0.30 s | 1.8x | 0.54 s | 0.30 s | 537 MB | 567 MB | 509 MB |
| advanced.features | bpic2019x4 | 1.09 s | 0.86 s | 1.3x | 1.09 s | 0.86 s | 1361 MB | 1309 MB | 1227 MB |
| advanced.features | bpic2019x6 | 1.56 s | 1.35 s | 1.2x | 1.56 s | 1.35 s | 2073 MB | 2106 MB | 1989 MB |
| advanced.features | sepsis | 0.04 s | 0.03 s | 1.6x | 0.04 s | 0.03 s | 198 MB | 202 MB | 197 MB |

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
| ocel.read | aoe2 | 17.13 s | 7.81 s | 2.2x | 16.74 s | 7.81 s | 4260 MB | 3315 MB | 103 MB |
| ocel.read | boston-food-inspections | 3.84 s | 2.13 s | 1.8x | 3.84 s | 2.13 s | 1142 MB | 677 MB | 103 MB |
| ocel.read | container-logistics | 0.17 s | 0.11 s | 1.5x | 0.17 s | 0.11 s | 151 MB | 138 MB | 103 MB |
| ocel.read | order-management | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 106 MB | 105 MB | 103 MB |
| ocel.read | windows-events | 0.52 s | 0.28 s | 1.9x | 0.52 s | 0.28 s | 275 MB | 257 MB | 103 MB |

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
| xes.read | bpic2017 | 5.75 s | 1.11 s | 5.2x | 5.75 s | 3.32 s | 1426 MB | 498 MB | 104 MB |
| xes.read | bpic2018 | 21.83 s | 4.86 s | 4.5x | 21.83 s | 11.96 s | 5156 MB | 1795 MB | 105 MB |
| xes.write | bpic2017 | 5.40 s | 2.06 s | 2.6x | 4.99 s | 2.06 s | 2398 MB | 636 MB | 636 MB |
| xes.write | bpic2018 | 13.96 s | 7.50 s | 1.9x | 13.95 s | 7.49 s | 9254 MB | 2213 MB | 2149 MB |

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

- OCEL reading of the 1.5 GB Age of Empires log: 7.8 s and 3.3 GB, most of the memory being the file held while it is parsed.
- XES writing of BPIC 2018: 7.5 s, single core (it reads Python strs, so it holds the GIL).
- Alignment: the search outside the LP (state storage, solution vectors per node).
- ILP miner on BPIC 2018: 4.2 s.
