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

A flat task gets its log the way the app does, from the parquet file `MiningEngine` keeps
next to an upload. Before this work that was `pd.read_parquet`; from section 26 on it is
the row-group reader. So "RSS at start" and every peak of a flat task dropped with that
section, by 0.1 GB on BPIC 2019 and 1.3 GB on the 9.6M-event log, whatever the task does.
The `load.sidecar` rows measure the load on its own.

"before" is commit `bfc8a6a`: `feat/rust-core` after the misc track merged, plus the fix
for the missing-activity panic. "now" is the tip of this branch at the last round. The
tasks are the ones of `bench_switch.py` (the calls the app makes), on sepsis (15k events),
BPIC 2019 (1.6M), BPIC 2018 (2.5M, long traces), BPIC 2019 x4 (6.4M) and x6 (9.6M), plus
XES and OCEL file reads and writes, the load of a log's parquet file, and from round 7 on
eight request paths of `app/services/mining` (section 33).

A run is killed after 180 s and shown as "gave up". `conformance.alignment` gives the
aligner a 600 s budget, so on the big logs it runs into that limit by design, before and
now; `conformance.alignment_inline` is the same call with the 5 s budget a request gets,
so its wall time is the budget, and what changes is how many variants get aligned in it.

## End-to-end task times, before and now

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.cluster | bpic2018 | 6.74 s | 2.65 s | 2.5x | 25.41 s | 21.52 s | 795 MB | 636 MB | 228 MB |
| advanced.cluster | bpic2019 | 5.38 s | 1.54 s | 3.5x | 19.64 s | 15.58 s | 807 MB | 588 MB | 253 MB |
| advanced.cluster | bpic2019x4 | 5.67 s | 1.69 s | 3.4x | 20.24 s | 16.39 s | 1545 MB | 917 MB | 495 MB |
| advanced.cluster | bpic2019x6 | 6.60 s | 1.75 s | 3.8x | 19.90 s | 17.30 s | 2251 MB | 1157 MB | 642 MB |
| advanced.cluster | sepsis | 0.70 s | 0.50 s | 1.4x | 2.00 s | 1.71 s | 283 MB | 287 MB | 201 MB |
| advanced.correlation | bpic2018 | 0.44 s | 0.24 s | 1.8x | 0.44 s | 0.28 s | 519 MB | 349 MB | 229 MB |
| advanced.correlation | bpic2019 | 0.21 s | 0.06 s | 3.4x | 0.21 s | 0.18 s | 503 MB | 331 MB | 257 MB |
| advanced.correlation | bpic2019x4 | 0.76 s | 0.17 s | 4.5x | 0.76 s | 0.87 s | 1350 MB | 712 MB | 505 MB |
| advanced.correlation | bpic2019x6 | 1.29 s | 0.20 s | 6.4x | 1.29 s | 1.24 s | 2094 MB | 944 MB | 635 MB |
| advanced.correlation | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 197 MB | 198 MB | 197 MB |
| advanced.features | bpic2018 | 0.70 s | 0.26 s | 2.7x | 0.70 s | 0.30 s | 519 MB | 330 MB | 229 MB |
| advanced.features | bpic2019 | 0.54 s | 0.15 s | 3.5x | 0.54 s | 0.28 s | 537 MB | 354 MB | 259 MB |
| advanced.features | bpic2019x4 | 1.09 s | 0.25 s | 4.4x | 1.09 s | 0.94 s | 1361 MB | 692 MB | 484 MB |
| advanced.features | bpic2019x6 | 1.56 s | 0.31 s | 5.0x | 1.56 s | 1.35 s | 2073 MB | 958 MB | 648 MB |
| advanced.features | sepsis | 0.04 s | 0.03 s | 1.2x | 0.04 s | 0.03 s | 198 MB | 198 MB | 194 MB |
| advanced.ilp | bpic2018 | 20.03 s | 2.41 s | 8.3x | 20.03 s | 31.03 s | 648 MB | 550 MB | 232 MB |
| advanced.ilp | bpic2019 | 7.92 s | 1.14 s | 6.9x | 7.92 s | 15.08 s | 516 MB | 409 MB | 259 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | 1.03 s | 7.2x | 7.38 s | 13.75 s | 1364 MB | 697 MB | 490 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | 1.42 s | 6.2x | 8.87 s | 15.96 s | 2088 MB | 944 MB | 637 MB |
| advanced.ilp | sepsis | 0.60 s | 0.09 s | 6.4x | 0.60 s | 1.29 s | 204 MB | 249 MB | 197 MB |
| conformance.alignment | bpic2018 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | bpic2019 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | bpic2019x4 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | bpic2019x6 | gave up >180s | gave up >180s |  | gave up >180s | gave up >180s | gave up >180s | gave up >180s |  |
| conformance.alignment | sepsis | 14.43 s | 4.86 s | 3.0x | 115 s | 38.46 s | 254 MB | 257 MB | 180 MB |
| conformance.alignment_inline | bpic2018 | 5.99 s | 5.20 s | 1.2x | 40.99 s | 40.32 s | 677 MB | 501 MB | 223 MB |
| conformance.alignment_inline | bpic2019 | 5.70 s | 5.21 s | 1.1x | 40.46 s | 40.15 s | 726 MB | 539 MB | 242 MB |
| conformance.alignment_inline | bpic2019x4 | 7.67 s | 5.58 s | 1.4x | 42.45 s | 41.29 s | 1605 MB | 1085 MB | 479 MB |
| conformance.alignment_inline | bpic2019x6 | 9.58 s | 6.03 s | 1.6x | 44.38 s | 42.52 s | 2544 MB | 1461 MB | 625 MB |
| conformance.alignment_inline | sepsis | 5.01 s | 5.01 s | 1.0x | 39.87 s | 39.80 s | 249 MB | 260 MB | 183 MB |
| conformance.footprints | bpic2018 | 1.15 s | 0.26 s | 4.5x | 1.15 s | 0.38 s | 589 MB | 378 MB | 211 MB |
| conformance.footprints | bpic2019 | 0.87 s | 0.16 s | 5.5x | 0.87 s | 0.33 s | 644 MB | 362 MB | 238 MB |
| conformance.footprints | bpic2019x4 | 3.69 s | 0.38 s | 9.8x | 3.69 s | 1.30 s | 1675 MB | 859 MB | 477 MB |
| conformance.footprints | bpic2019x6 | 5.83 s | 0.68 s | 8.5x | 5.83 s | 2.37 s | 2602 MB | 1214 MB | 624 MB |
| conformance.footprints | sepsis | 0.02 s | 0.01 s | 1.8x | 0.02 s | 0.02 s | 181 MB | 179 MB | 176 MB |
| conformance.token_replay | bpic2018 | 6.52 s | 0.62 s | 10.5x | 6.52 s | 3.27 s | 1175 MB | 662 MB | 216 MB |
| conformance.token_replay | bpic2019 | 4.55 s | 0.50 s | 9.2x | 4.55 s | 4.02 s | 670 MB | 492 MB | 244 MB |
| conformance.token_replay | bpic2019x4 | 8.43 s | 0.75 s | 11.3x | 8.42 s | 4.86 s | 1974 MB | 905 MB | 470 MB |
| conformance.token_replay | bpic2019x6 | 12.10 s | 1.05 s | 11.5x | 12.10 s | 5.82 s | 2864 MB | 1260 MB | 628 MB |
| conformance.token_replay | sepsis | 0.12 s | 0.02 s | 6.7x | 0.12 s | 0.14 s | 185 MB | 196 MB | 174 MB |
| discovery.alpha | bpic2018 | 1.49 s | 0.14 s | 10.8x | 1.49 s | 0.27 s | 554 MB | 330 MB | 207 MB |
| discovery.alpha | bpic2019 | 1.42 s | 0.13 s | 11.3x | 1.42 s | 0.31 s | 587 MB | 359 MB | 247 MB |
| discovery.alpha | bpic2019x4 | 5.63 s | 0.50 s | 11.2x | 5.63 s | 1.43 s | 1653 MB | 892 MB | 471 MB |
| discovery.alpha | bpic2019x6 | 11.70 s | 1.01 s | 11.6x | 11.70 s | 2.73 s | 2532 MB | 1295 MB | 636 MB |
| discovery.alpha | sepsis | 0.07 s | 0.01 s | 12.3x | 0.07 s | 0.01 s | 182 MB | 183 MB | 181 MB |
| discovery.dfg | bpic2018 | 0.85 s | 0.11 s | 7.5x | 0.85 s | 0.24 s | 506 MB | 305 MB | 206 MB |
| discovery.dfg | bpic2019 | 0.74 s | 0.09 s | 8.3x | 0.74 s | 0.28 s | 566 MB | 329 MB | 235 MB |
| discovery.dfg | bpic2019x4 | 3.30 s | 0.36 s | 9.2x | 3.30 s | 1.31 s | 1465 MB | 838 MB | 471 MB |
| discovery.dfg | bpic2019x6 | 8.17 s | 0.77 s | 10.6x | 8.17 s | 2.50 s | 2214 MB | 1211 MB | 623 MB |
| discovery.dfg | sepsis | 0.01 s | 0.01 s | 2.4x | 0.01 s | 0.01 s | 182 MB | 182 MB | 180 MB |
| discovery.heuristic | bpic2018 | 1.48 s | 0.15 s | 9.8x | 1.48 s | 0.27 s | 558 MB | 337 MB | 212 MB |
| discovery.heuristic | bpic2019 | 1.36 s | 0.18 s | 7.7x | 1.36 s | 0.40 s | 577 MB | 356 MB | 244 MB |
| discovery.heuristic | bpic2019x4 | 5.43 s | 0.55 s | 9.8x | 5.43 s | 1.53 s | 1651 MB | 895 MB | 473 MB |
| discovery.heuristic | bpic2019x6 | 11.63 s | 1.01 s | 11.5x | 11.63 s | 2.74 s | 2542 MB | 1284 MB | 622 MB |
| discovery.heuristic | sepsis | 0.08 s | 0.01 s | 7.6x | 0.08 s | 0.02 s | 185 MB | 184 MB | 182 MB |
| discovery.inductive | bpic2018 | 1.63 s | 0.26 s | 6.2x | 1.63 s | 0.40 s | 558 MB | 362 MB | 210 MB |
| discovery.inductive | bpic2019 | 1.39 s | 0.18 s | 7.8x | 1.39 s | 0.37 s | 585 MB | 365 MB | 244 MB |
| discovery.inductive | bpic2019x4 | 5.49 s | 0.51 s | 10.8x | 5.49 s | 1.51 s | 1655 MB | 899 MB | 471 MB |
| discovery.inductive | bpic2019x6 | 11.60 s | 1.03 s | 11.3x | 11.59 s | 2.75 s | 2562 MB | 1292 MB | 622 MB |
| discovery.inductive | sepsis | 0.03 s | 0.02 s | 1.5x | 0.03 s | 0.04 s | 180 MB | 184 MB | 181 MB |
| discovery.inductive_imf | bpic2018 | 1.58 s | 0.24 s | 6.5x | 1.58 s | 0.38 s | 550 MB | 356 MB | 210 MB |
| discovery.inductive_imf | bpic2019 | 1.32 s | 0.20 s | 6.7x | 1.32 s | 0.38 s | 567 MB | 369 MB | 241 MB |
| discovery.inductive_imf | bpic2019x4 | 5.64 s | 0.54 s | 10.4x | 5.64 s | 1.48 s | 1705 MB | 915 MB | 478 MB |
| discovery.inductive_imf | bpic2019x6 | 11.58 s | 0.99 s | 11.7x | 11.58 s | 2.69 s | 2590 MB | 1279 MB | 618 MB |
| discovery.inductive_imf | sepsis | 0.02 s | 0.01 s | 1.7x | 0.02 s | 0.02 s | 186 MB | 185 MB | 183 MB |
| load.sidecar | bpic2018 | 0.11 s | 0.13 s | 0.8x | 0.21 s | 0.20 s | 387 MB | 287 MB | 107 MB |
| load.sidecar | bpic2019 | 0.13 s | 0.14 s | 0.9x | 0.33 s | 0.23 s | 463 MB | 326 MB | 107 MB |
| load.sidecar | bpic2019x4 | 0.46 s | 0.55 s | 0.8x | 1.08 s | 0.90 s | 1251 MB | 623 MB | 107 MB |
| load.sidecar | bpic2019x6 | 0.74 s | 0.84 s | 0.9x | 1.58 s | 1.39 s | 1917 MB | 786 MB | 107 MB |
| load.sidecar | sepsis | 0.03 s | 0.02 s | 1.3x | 0.08 s | 0.07 s | 176 MB | 179 MB | 107 MB |
| mining.batches | bpic2018 | 0.00 s | 0.00 s |  | 0.00 s | 0.00 s | 408 MB | 277 MB | 223 MB |
| mining.batches | bpic2019 | 1.71 s | 0.31 s | 5.5x | 1.71 s | 0.52 s | 723 MB | 464 MB | 261 MB |
| mining.batches | bpic2019x4 | 6.87 s | 1.30 s | 5.3x | 6.87 s | 2.37 s | 2134 MB | 1221 MB | 483 MB |
| mining.batches | bpic2019x6 | 8.03 s | 1.11 s | 7.2x | 8.03 s | 2.95 s | 2809 MB | 1324 MB | 638 MB |
| mining.batches | sepsis | 0.02 s | 0.01 s | 2.9x | 0.02 s | 0.01 s | 204 MB | 204 MB | 200 MB |
| mining.dcr | bpic2018 | 2.09 s | 0.71 s | 2.9x | 2.09 s | 0.95 s | 618 MB | 443 MB | 230 MB |
| mining.dcr | bpic2019 | 0.45 s | 0.20 s | 2.3x | 0.45 s | 0.43 s | 579 MB | 369 MB | 260 MB |
| mining.dcr | bpic2019x4 | 1.18 s | 0.33 s | 3.5x | 1.18 s | 1.29 s | 1516 MB | 814 MB | 494 MB |
| mining.dcr | bpic2019x6 | 2.65 s | 0.62 s | 4.3x | 2.65 s | 2.31 s | 2226 MB | 1136 MB | 645 MB |
| mining.dcr | sepsis | 0.02 s | 0.01 s | 3.2x | 0.02 s | 0.01 s | 204 MB | 202 MB | 200 MB |
| mining.declare | bpic2018 | 8.21 s | 0.75 s | 11.0x | 8.20 s | 0.99 s | 618 MB | 441 MB | 226 MB |
| mining.declare | bpic2019 | 1.06 s | 0.19 s | 5.7x | 1.06 s | 0.38 s | 598 MB | 367 MB | 255 MB |
| mining.declare | bpic2019x4 | 1.75 s | 0.37 s | 4.7x | 1.75 s | 1.29 s | 1502 MB | 814 MB | 493 MB |
| mining.declare | bpic2019x6 | 3.24 s | 0.63 s | 5.2x | 3.24 s | 2.27 s | 2216 MB | 1128 MB | 637 MB |
| mining.declare | sepsis | 0.10 s | 0.01 s | 10.6x | 0.10 s | 0.02 s | 204 MB | 202 MB | 199 MB |
| mining.insights | bpic2018 | 15.77 s | 5.11 s | 3.1x | 15.76 s | 5.19 s | 1422 MB | 1122 MB | 277 MB |
| mining.insights | bpic2019 | 10.80 s | 5.39 s | 2.0x | 11.87 s | 6.70 s | 1142 MB | 1030 MB | 315 MB |
| mining.insights | bpic2019x4 | 46.63 s | 23.45 s | 2.0x | 47.77 s | 25.56 s | 3549 MB | 3171 MB | 544 MB |
| mining.insights | bpic2019x6 | 83.86 s | 40.14 s | 2.1x | 84.98 s | 43.22 s | 4933 MB | 4206 MB | 689 MB |
| mining.insights | sepsis | 0.34 s | 0.19 s | 1.7x | 0.34 s | 0.30 s | 262 MB | 282 MB | 248 MB |
| mining.log_skeleton | bpic2018 | 5.22 s | 0.04 s | 125.9x | 5.22 s | 0.22 s | 537 MB | 313 MB | 227 MB |
| mining.log_skeleton | bpic2019 | 2.88 s | 0.08 s | 36.1x | 2.88 s | 0.37 s | 622 MB | 350 MB | 262 MB |
| mining.log_skeleton | bpic2019x4 | 9.74 s | 0.22 s | 43.6x | 9.74 s | 1.34 s | 1681 MB | 843 MB | 493 MB |
| mining.log_skeleton | bpic2019x6 | 14.80 s | 0.42 s | 35.0x | 14.80 s | 2.40 s | 2519 MB | 1197 MB | 633 MB |
| mining.log_skeleton | sepsis | 0.06 s | 0.00 s |  | 0.06 s | 0.01 s | 196 MB | 204 MB | 203 MB |
| mining.ltl | bpic2018 | 1.39 s | 0.68 s | 2.1x | 1.39 s | 0.68 s | 671 MB | 370 MB | 224 MB |
| mining.ltl | bpic2019 | 5.72 s | 0.44 s | 13.0x | 5.72 s | 0.44 s | 697 MB | 343 MB | 259 MB |
| mining.ltl | bpic2019x4 | 23.43 s | 1.91 s | 12.3x | 23.43 s | 1.91 s | 2054 MB | 805 MB | 499 MB |
| mining.ltl | bpic2019x6 | 35.41 s | 3.14 s | 11.3x | 35.40 s | 3.14 s | 3113 MB | 1100 MB | 644 MB |
| mining.ltl | sepsis | 0.03 s | 0.00 s |  | 0.03 s | 0.00 s | 209 MB | 199 MB | 199 MB |
| mining.rework | bpic2018 | 6.09 s | 1.29 s | 4.7x | 6.08 s | 1.49 s | 1119 MB | 598 MB | 227 MB |
| mining.rework | bpic2019 | 1.02 s | 0.34 s | 3.0x | 1.02 s | 0.71 s | 671 MB | 414 MB | 261 MB |
| mining.rework | bpic2019x4 | 4.60 s | 1.28 s | 3.6x | 4.60 s | 3.00 s | 2006 MB | 1067 MB | 491 MB |
| mining.rework | bpic2019x6 | 8.66 s | 2.14 s | 4.0x | 8.66 s | 5.34 s | 3132 MB | 1484 MB | 635 MB |
| mining.rework | sepsis | 0.03 s | 0.01 s | 2.8x | 0.03 s | 0.02 s | 205 MB | 203 MB | 200 MB |
| mining.temporal_profile | bpic2018 | 2.90 s | 0.46 s | 6.3x | 2.90 s | 0.60 s | 1002 MB | 396 MB | 233 MB |
| mining.temporal_profile | bpic2019 | 0.69 s | 0.35 s | 2.0x | 0.69 s | 0.72 s | 649 MB | 417 MB | 257 MB |
| mining.temporal_profile | bpic2019x4 | 2.79 s | 1.33 s | 2.1x | 2.79 s | 2.92 s | 1808 MB | 1021 MB | 500 MB |
| mining.temporal_profile | bpic2019x6 | 6.06 s | 2.74 s | 2.2x | 6.05 s | 5.67 s | 2762 MB | 1435 MB | 633 MB |
| mining.temporal_profile | sepsis | 0.01 s | 0.01 s | 1.1x | 0.01 s | 0.01 s | 203 MB | 203 MB | 200 MB |
| ocel.read | aoe2 | 17.13 s | 2.18 s | 7.9x | 16.74 s | 9.99 s | 4260 MB | 1267 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.08 s | 3.6x | 3.84 s | 3.51 s | 1142 MB | 581 MB | 104 MB |
| ocel.read | container-logistics | 0.17 s | 0.08 s | 2.2x | 0.17 s | 0.12 s | 151 MB | 137 MB | 104 MB |
| ocel.read | order-management | 0.01 s | 0.01 s | 1.3x | 0.01 s | 0.01 s | 106 MB | 106 MB | 104 MB |
| ocel.read | windows-events | 0.52 s | 0.13 s | 4.1x | 0.52 s | 0.36 s | 275 MB | 218 MB | 104 MB |
| ocel.write | aoe2 | 5.21 s | 1.52 s | 3.4x | 5.21 s | 9.28 s | 4260 MB | 2144 MB | 1057 MB |
| ocel.write | boston-food-inspections | 1.44 s | 0.65 s | 2.2x | 1.44 s | 1.99 s | 1142 MB | 687 MB | 509 MB |
| ocel.write | container-logistics | not run | 0.03 s |  | not run | 0.08 s | not run | 150 MB | 137 MB |
| ocel.write | order-management | not run | 0.00 s |  | not run | 0.00 s | not run | 107 MB | 107 MB |
| ocel.write | windows-events | 0.17 s | 0.07 s | 2.5x | 0.17 s | 0.27 s | 275 MB | 232 MB | 182 MB |
| org.handover | bpic2019 | 0.39 s | 0.09 s | 4.5x | 0.39 s | 0.31 s | 616 MB | 359 MB | 260 MB |
| org.handover | bpic2019x4 | 1.43 s | 0.24 s | 5.9x | 1.43 s | 1.31 s | 1843 MB | 834 MB | 489 MB |
| org.handover | bpic2019x6 | 3.15 s | 0.47 s | 6.6x | 3.14 s | 2.34 s | 2701 MB | 1203 MB | 637 MB |
| org.handover | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.01 s | 201 MB | 199 MB | 199 MB |
| org.roles | bpic2019 | 0.12 s | 0.02 s | 5.8x | 0.12 s | 0.11 s | 519 MB | 339 MB | 260 MB |
| org.roles | bpic2019x4 | 0.38 s | 0.06 s | 6.4x | 0.38 s | 0.41 s | 1417 MB | 619 MB | 490 MB |
| org.roles | bpic2019x6 | 0.57 s | 0.09 s | 6.1x | 0.57 s | 0.62 s | 2129 MB | 786 MB | 637 MB |
| org.roles | sepsis | 0.00 s | 0.00 s |  | 0.00 s | 0.00 s | 194 MB | 201 MB | 201 MB |
| org.working_together | bpic2019 | 0.51 s | 0.09 s | 5.9x | 0.51 s | 0.30 s | 650 MB | 356 MB | 259 MB |
| org.working_together | bpic2019x4 | 1.92 s | 0.31 s | 6.1x | 1.92 s | 1.37 s | 1803 MB | 841 MB | 495 MB |
| org.working_together | bpic2019x6 | 3.70 s | 0.59 s | 6.2x | 3.70 s | 2.50 s | 2696 MB | 1196 MB | 631 MB |
| org.working_together | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.01 s | 203 MB | 193 MB | 193 MB |
| process_tree.imf | bpic2018 | 0.87 s | 0.16 s | 5.3x | 0.87 s | 0.28 s | 622 MB | 315 MB | 218 MB |
| process_tree.imf | bpic2019 | 0.62 s | 0.14 s | 4.5x | 0.62 s | 0.31 s | 650 MB | 342 MB | 242 MB |
| process_tree.imf | bpic2019x4 | 2.34 s | 0.26 s | 9.2x | 2.34 s | 1.12 s | 1829 MB | 807 MB | 478 MB |
| process_tree.imf | bpic2019x6 | 3.58 s | 0.35 s | 10.2x | 3.58 s | 1.66 s | 2737 MB | 1112 MB | 619 MB |
| process_tree.imf | sepsis | 0.01 s | 0.01 s | 2.0x | 0.01 s | 0.01 s | 179 MB | 178 MB | 177 MB |
| process_tree.pnml | bpic2018 | 0.81 s | 0.17 s | 4.7x | 0.81 s | 0.36 s | 618 MB | 312 MB | 213 MB |
| process_tree.pnml | bpic2019 | 0.57 s | 0.16 s | 3.4x | 0.57 s | 0.53 s | 633 MB | 344 MB | 240 MB |
| process_tree.pnml | bpic2019x4 | 2.03 s | 0.37 s | 5.4x | 2.03 s | 2.01 s | 1844 MB | 859 MB | 469 MB |
| process_tree.pnml | bpic2019x6 | 3.07 s | 0.49 s | 6.2x | 3.07 s | 2.97 s | 2778 MB | 1209 MB | 625 MB |
| process_tree.pnml | sepsis | 0.03 s | 0.01 s | 1.8x | 0.03 s | 0.02 s | 186 MB | 185 MB | 182 MB |
| xes.read | bpic2017 | 5.75 s | 0.66 s | 8.7x | 5.75 s | 4.09 s | 1426 MB | 407 MB | 104 MB |
| xes.read | bpic2018 | 21.83 s | 2.18 s | 10.0x | 21.83 s | 11.49 s | 5156 MB | 1322 MB | 104 MB |
| xes.write | bpic2017 | 5.40 s | 0.43 s | 12.5x | 4.99 s | 1.94 s | 2398 MB | 650 MB | 594 MB |
| xes.write | bpic2018 | 13.96 s | 1.15 s | 12.1x | 13.95 s | 6.06 s | 9254 MB | 2203 MB | 2029 MB |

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
| discovery.alpha | bpic2018 | 1.49 s | 0.14 s | 10.8x | 1.49 s | 0.27 s | 554 MB | 330 MB | 207 MB |
| discovery.alpha | bpic2019 | 1.42 s | 0.13 s | 11.3x | 1.42 s | 0.31 s | 587 MB | 359 MB | 247 MB |
| discovery.alpha | bpic2019x4 | 5.63 s | 0.50 s | 11.2x | 5.63 s | 1.43 s | 1653 MB | 892 MB | 471 MB |
| discovery.alpha | bpic2019x6 | 11.70 s | 1.01 s | 11.6x | 11.70 s | 2.73 s | 2532 MB | 1295 MB | 636 MB |
| discovery.alpha | sepsis | 0.07 s | 0.01 s | 12.3x | 0.07 s | 0.01 s | 182 MB | 183 MB | 181 MB |
| discovery.dfg | bpic2018 | 0.85 s | 0.11 s | 7.5x | 0.85 s | 0.24 s | 506 MB | 305 MB | 206 MB |
| discovery.dfg | bpic2019 | 0.74 s | 0.09 s | 8.3x | 0.74 s | 0.28 s | 566 MB | 329 MB | 235 MB |
| discovery.dfg | bpic2019x4 | 3.30 s | 0.36 s | 9.2x | 3.30 s | 1.31 s | 1465 MB | 838 MB | 471 MB |
| discovery.dfg | bpic2019x6 | 8.17 s | 0.77 s | 10.6x | 8.17 s | 2.50 s | 2214 MB | 1211 MB | 623 MB |
| discovery.dfg | sepsis | 0.01 s | 0.01 s | 2.4x | 0.01 s | 0.01 s | 182 MB | 182 MB | 180 MB |
| discovery.heuristic | bpic2018 | 1.48 s | 0.15 s | 9.8x | 1.48 s | 0.27 s | 558 MB | 337 MB | 212 MB |
| discovery.heuristic | bpic2019 | 1.36 s | 0.18 s | 7.7x | 1.36 s | 0.40 s | 577 MB | 356 MB | 244 MB |
| discovery.heuristic | bpic2019x4 | 5.43 s | 0.55 s | 9.8x | 5.43 s | 1.53 s | 1651 MB | 895 MB | 473 MB |
| discovery.heuristic | bpic2019x6 | 11.63 s | 1.01 s | 11.5x | 11.63 s | 2.74 s | 2542 MB | 1284 MB | 622 MB |
| discovery.heuristic | sepsis | 0.08 s | 0.01 s | 7.6x | 0.08 s | 0.02 s | 185 MB | 184 MB | 182 MB |
| discovery.inductive | bpic2018 | 1.63 s | 0.26 s | 6.2x | 1.63 s | 0.40 s | 558 MB | 362 MB | 210 MB |
| discovery.inductive | bpic2019 | 1.39 s | 0.18 s | 7.8x | 1.39 s | 0.37 s | 585 MB | 365 MB | 244 MB |
| discovery.inductive | bpic2019x4 | 5.49 s | 0.51 s | 10.8x | 5.49 s | 1.51 s | 1655 MB | 899 MB | 471 MB |
| discovery.inductive | bpic2019x6 | 11.60 s | 1.03 s | 11.3x | 11.59 s | 2.75 s | 2562 MB | 1292 MB | 622 MB |
| discovery.inductive | sepsis | 0.03 s | 0.02 s | 1.5x | 0.03 s | 0.04 s | 180 MB | 184 MB | 181 MB |
| discovery.inductive_imf | bpic2018 | 1.58 s | 0.24 s | 6.5x | 1.58 s | 0.38 s | 550 MB | 356 MB | 210 MB |
| discovery.inductive_imf | bpic2019 | 1.32 s | 0.20 s | 6.7x | 1.32 s | 0.38 s | 567 MB | 369 MB | 241 MB |
| discovery.inductive_imf | bpic2019x4 | 5.64 s | 0.54 s | 10.4x | 5.64 s | 1.48 s | 1705 MB | 915 MB | 478 MB |
| discovery.inductive_imf | bpic2019x6 | 11.58 s | 0.99 s | 11.7x | 11.58 s | 2.69 s | 2590 MB | 1279 MB | 618 MB |
| discovery.inductive_imf | sepsis | 0.02 s | 0.01 s | 1.7x | 0.02 s | 0.02 s | 186 MB | 185 MB | 183 MB |
| process_tree.imf | bpic2018 | 0.87 s | 0.16 s | 5.3x | 0.87 s | 0.28 s | 622 MB | 315 MB | 218 MB |
| process_tree.imf | bpic2019 | 0.62 s | 0.14 s | 4.5x | 0.62 s | 0.31 s | 650 MB | 342 MB | 242 MB |
| process_tree.imf | bpic2019x4 | 2.34 s | 0.26 s | 9.2x | 2.34 s | 1.12 s | 1829 MB | 807 MB | 478 MB |
| process_tree.imf | bpic2019x6 | 3.58 s | 0.35 s | 10.2x | 3.58 s | 1.66 s | 2737 MB | 1112 MB | 619 MB |
| process_tree.imf | sepsis | 0.01 s | 0.01 s | 2.0x | 0.01 s | 0.01 s | 179 MB | 178 MB | 177 MB |
| process_tree.pnml | bpic2018 | 0.81 s | 0.17 s | 4.7x | 0.81 s | 0.36 s | 618 MB | 312 MB | 213 MB |
| process_tree.pnml | bpic2019 | 0.57 s | 0.16 s | 3.4x | 0.57 s | 0.53 s | 633 MB | 344 MB | 240 MB |
| process_tree.pnml | bpic2019x4 | 2.03 s | 0.37 s | 5.4x | 2.03 s | 2.01 s | 1844 MB | 859 MB | 469 MB |
| process_tree.pnml | bpic2019x6 | 3.07 s | 0.49 s | 6.2x | 3.07 s | 2.97 s | 2778 MB | 1209 MB | 625 MB |
| process_tree.pnml | sepsis | 0.03 s | 0.01 s | 1.8x | 0.03 s | 0.02 s | 186 MB | 185 MB | 182 MB |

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
| conformance.footprints | bpic2018 | 1.15 s | 0.26 s | 4.5x | 1.15 s | 0.38 s | 589 MB | 378 MB | 211 MB |
| conformance.footprints | bpic2019 | 0.87 s | 0.16 s | 5.5x | 0.87 s | 0.33 s | 644 MB | 362 MB | 238 MB |
| conformance.footprints | bpic2019x4 | 3.69 s | 0.38 s | 9.8x | 3.69 s | 1.30 s | 1675 MB | 859 MB | 477 MB |
| conformance.footprints | bpic2019x6 | 5.83 s | 0.68 s | 8.5x | 5.83 s | 2.37 s | 2602 MB | 1214 MB | 624 MB |
| conformance.footprints | sepsis | 0.02 s | 0.01 s | 1.8x | 0.02 s | 0.02 s | 181 MB | 179 MB | 176 MB |
| conformance.token_replay | bpic2018 | 6.52 s | 0.62 s | 10.5x | 6.52 s | 3.27 s | 1175 MB | 662 MB | 216 MB |
| conformance.token_replay | bpic2019 | 4.55 s | 0.50 s | 9.2x | 4.55 s | 4.02 s | 670 MB | 492 MB | 244 MB |
| conformance.token_replay | bpic2019x4 | 8.43 s | 0.75 s | 11.3x | 8.42 s | 4.86 s | 1974 MB | 905 MB | 470 MB |
| conformance.token_replay | bpic2019x6 | 12.10 s | 1.05 s | 11.5x | 12.10 s | 5.82 s | 2864 MB | 1260 MB | 628 MB |
| conformance.token_replay | sepsis | 0.12 s | 0.02 s | 6.7x | 0.12 s | 0.14 s | 185 MB | 196 MB | 174 MB |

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
| conformance.alignment | sepsis | 14.43 s | 4.86 s | 3.0x | 115 s | 38.46 s | 254 MB | 257 MB | 180 MB |
| conformance.alignment_inline | bpic2018 | 5.99 s | 5.20 s | 1.2x | 40.99 s | 40.32 s | 677 MB | 501 MB | 223 MB |
| conformance.alignment_inline | bpic2019 | 5.70 s | 5.21 s | 1.1x | 40.46 s | 40.15 s | 726 MB | 539 MB | 242 MB |
| conformance.alignment_inline | bpic2019x4 | 7.67 s | 5.58 s | 1.4x | 42.45 s | 41.29 s | 1605 MB | 1085 MB | 479 MB |
| conformance.alignment_inline | bpic2019x6 | 9.58 s | 6.03 s | 1.6x | 44.38 s | 42.52 s | 2544 MB | 1461 MB | 625 MB |
| conformance.alignment_inline | sepsis | 5.01 s | 5.01 s | 1.0x | 39.87 s | 39.80 s | 249 MB | 260 MB | 183 MB |

### 4. XES writing streams to disk (`4003bbf`)

`write_xes` built a reordered copy of the frame, a Python list and then a Rust String for
every text cell, the whole document as one String, and that again as bytes. The writer now
takes the row order as an array, reads text cells from the frame's own str objects and
writes the file a megabyte at a time. The bytes written are the same.

The same commit stops `discover_sna` from copying the frame to turn the resource column
into str, and `working_together` from walking every resource of the log for every case.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| org.handover | bpic2019 | 0.39 s | 0.09 s | 4.5x | 0.39 s | 0.31 s | 616 MB | 359 MB | 260 MB |
| org.handover | bpic2019x4 | 1.43 s | 0.24 s | 5.9x | 1.43 s | 1.31 s | 1843 MB | 834 MB | 489 MB |
| org.handover | bpic2019x6 | 3.15 s | 0.47 s | 6.6x | 3.14 s | 2.34 s | 2701 MB | 1203 MB | 637 MB |
| org.handover | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.01 s | 201 MB | 199 MB | 199 MB |
| org.roles | bpic2019 | 0.12 s | 0.02 s | 5.8x | 0.12 s | 0.11 s | 519 MB | 339 MB | 260 MB |
| org.roles | bpic2019x4 | 0.38 s | 0.06 s | 6.4x | 0.38 s | 0.41 s | 1417 MB | 619 MB | 490 MB |
| org.roles | bpic2019x6 | 0.57 s | 0.09 s | 6.1x | 0.57 s | 0.62 s | 2129 MB | 786 MB | 637 MB |
| org.roles | sepsis | 0.00 s | 0.00 s |  | 0.00 s | 0.00 s | 194 MB | 201 MB | 201 MB |
| org.working_together | bpic2019 | 0.51 s | 0.09 s | 5.9x | 0.51 s | 0.30 s | 650 MB | 356 MB | 259 MB |
| org.working_together | bpic2019x4 | 1.92 s | 0.31 s | 6.1x | 1.92 s | 1.37 s | 1803 MB | 841 MB | 495 MB |
| org.working_together | bpic2019x6 | 3.70 s | 0.59 s | 6.2x | 3.70 s | 2.50 s | 2696 MB | 1196 MB | 631 MB |
| org.working_together | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.01 s | 203 MB | 193 MB | 193 MB |
| xes.write | bpic2017 | 5.40 s | 0.43 s | 12.5x | 4.99 s | 1.94 s | 2398 MB | 650 MB | 594 MB |
| xes.write | bpic2018 | 13.96 s | 1.15 s | 12.1x | 13.95 s | 6.06 s | 9254 MB | 2203 MB | 2029 MB |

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
| xes.read | bpic2017 | 5.75 s | 0.66 s | 8.7x | 5.75 s | 4.09 s | 1426 MB | 407 MB | 104 MB |
| xes.read | bpic2018 | 21.83 s | 2.18 s | 10.0x | 21.83 s | 11.49 s | 5156 MB | 1322 MB | 104 MB |

### 6. ILP miner on all cores, OCEL attribute tables (`c413f06`)

The ILP miner solves one integer program per causal pair, each independent of the others.
They now run on all cores and are kept in pair order, so the net is the same.

Reading an OCEL turned the long (owner, attribute, value) rows into one column per
attribute with `drop_duplicates` and `pivot`, half of the Python side of a read. That is
now a grouping by attribute code and one assignment per column.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.ilp | bpic2018 | 20.03 s | 2.41 s | 8.3x | 20.03 s | 31.03 s | 648 MB | 550 MB | 232 MB |
| advanced.ilp | bpic2019 | 7.92 s | 1.14 s | 6.9x | 7.92 s | 15.08 s | 516 MB | 409 MB | 259 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | 1.03 s | 7.2x | 7.38 s | 13.75 s | 1364 MB | 697 MB | 490 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | 1.42 s | 6.2x | 8.87 s | 15.96 s | 2088 MB | 944 MB | 637 MB |
| advanced.ilp | sepsis | 0.60 s | 0.09 s | 6.4x | 0.60 s | 1.29 s | 204 MB | 249 MB | 197 MB |

### 7. Cluster and feature summaries (`6095fc8`)

`cluster_log` summarised each cluster with a `groupby.apply` and a `sort_values` per case,
and `get_features` tested every cell of the feature table on its own. Both work on whole
columns now. What is left of clustering is mostly scikit-learn's KMeans.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.cluster | bpic2018 | 6.74 s | 2.65 s | 2.5x | 25.41 s | 21.52 s | 795 MB | 636 MB | 228 MB |
| advanced.cluster | bpic2019 | 5.38 s | 1.54 s | 3.5x | 19.64 s | 15.58 s | 807 MB | 588 MB | 253 MB |
| advanced.cluster | bpic2019x4 | 5.67 s | 1.69 s | 3.4x | 20.24 s | 16.39 s | 1545 MB | 917 MB | 495 MB |
| advanced.cluster | bpic2019x6 | 6.60 s | 1.75 s | 3.8x | 19.90 s | 17.30 s | 2251 MB | 1157 MB | 642 MB |
| advanced.cluster | sepsis | 0.70 s | 0.50 s | 1.4x | 2.00 s | 1.71 s | 283 MB | 287 MB | 201 MB |
| advanced.correlation | bpic2018 | 0.44 s | 0.24 s | 1.8x | 0.44 s | 0.28 s | 519 MB | 349 MB | 229 MB |
| advanced.correlation | bpic2019 | 0.21 s | 0.06 s | 3.4x | 0.21 s | 0.18 s | 503 MB | 331 MB | 257 MB |
| advanced.correlation | bpic2019x4 | 0.76 s | 0.17 s | 4.5x | 0.76 s | 0.87 s | 1350 MB | 712 MB | 505 MB |
| advanced.correlation | bpic2019x6 | 1.29 s | 0.20 s | 6.4x | 1.29 s | 1.24 s | 2094 MB | 944 MB | 635 MB |
| advanced.correlation | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 197 MB | 198 MB | 197 MB |
| advanced.features | bpic2018 | 0.70 s | 0.26 s | 2.7x | 0.70 s | 0.30 s | 519 MB | 330 MB | 229 MB |
| advanced.features | bpic2019 | 0.54 s | 0.15 s | 3.5x | 0.54 s | 0.28 s | 537 MB | 354 MB | 259 MB |
| advanced.features | bpic2019x4 | 1.09 s | 0.25 s | 4.4x | 1.09 s | 0.94 s | 1361 MB | 692 MB | 484 MB |
| advanced.features | bpic2019x6 | 1.56 s | 0.31 s | 5.0x | 1.56 s | 1.35 s | 2073 MB | 958 MB | 648 MB |
| advanced.features | sepsis | 0.04 s | 0.03 s | 1.2x | 0.04 s | 0.03 s | 198 MB | 198 MB | 194 MB |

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
| ocel.read | aoe2 | 17.13 s | 2.18 s | 7.9x | 16.74 s | 9.99 s | 4260 MB | 1267 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.08 s | 3.6x | 3.84 s | 3.51 s | 1142 MB | 581 MB | 104 MB |
| ocel.read | container-logistics | 0.17 s | 0.08 s | 2.2x | 0.17 s | 0.12 s | 151 MB | 137 MB | 104 MB |
| ocel.read | order-management | 0.01 s | 0.01 s | 1.3x | 0.01 s | 0.01 s | 106 MB | 106 MB | 104 MB |
| ocel.read | windows-events | 0.52 s | 0.13 s | 4.1x | 0.52 s | 0.36 s | 275 MB | 218 MB | 104 MB |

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
| xes.read | bpic2017 | 5.75 s | 0.66 s | 8.7x | 5.75 s | 4.09 s | 1426 MB | 407 MB | 104 MB |
| xes.read | bpic2018 | 21.83 s | 2.18 s | 10.0x | 21.83 s | 11.49 s | 5156 MB | 1322 MB | 104 MB |
| xes.write | bpic2017 | 5.40 s | 0.43 s | 12.5x | 4.99 s | 1.94 s | 2398 MB | 650 MB | 594 MB |
| xes.write | bpic2018 | 13.96 s | 1.15 s | 12.1x | 13.95 s | 6.06 s | 9254 MB | 2203 MB | 2029 MB |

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
| ocel.read | aoe2 | 17.13 s | 2.18 s | 7.9x | 16.74 s | 9.99 s | 4260 MB | 1267 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.08 s | 3.6x | 3.84 s | 3.51 s | 1142 MB | 581 MB | 104 MB |
| ocel.read | container-logistics | 0.17 s | 0.08 s | 2.2x | 0.17 s | 0.12 s | 151 MB | 137 MB | 104 MB |
| ocel.read | order-management | 0.01 s | 0.01 s | 1.3x | 0.01 s | 0.01 s | 106 MB | 106 MB | 104 MB |
| ocel.read | windows-events | 0.52 s | 0.13 s | 4.1x | 0.52 s | 0.36 s | 275 MB | 218 MB | 104 MB |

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
| advanced.ilp | bpic2018 | 20.03 s | 2.41 s | 8.3x | 20.03 s | 31.03 s | 648 MB | 550 MB | 232 MB |
| advanced.ilp | bpic2019 | 7.92 s | 1.14 s | 6.9x | 7.92 s | 15.08 s | 516 MB | 409 MB | 259 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | 1.03 s | 7.2x | 7.38 s | 13.75 s | 1364 MB | 697 MB | 490 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | 1.42 s | 6.2x | 8.87 s | 15.96 s | 2088 MB | 944 MB | 637 MB |
| advanced.ilp | sepsis | 0.60 s | 0.09 s | 6.4x | 0.60 s | 1.29 s | 204 MB | 249 MB | 197 MB |
| xes.write | bpic2017 | 5.40 s | 0.43 s | 12.5x | 4.99 s | 1.94 s | 2398 MB | 650 MB | 594 MB |
| xes.write | bpic2018 | 13.96 s | 1.15 s | 12.1x | 13.95 s | 6.06 s | 9254 MB | 2203 MB | 2029 MB |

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
| ocel.read | aoe2 | 17.13 s | 2.18 s | 7.9x | 16.74 s | 9.99 s | 4260 MB | 1267 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.08 s | 3.6x | 3.84 s | 3.51 s | 1142 MB | 581 MB | 104 MB |
| ocel.read | container-logistics | 0.17 s | 0.08 s | 2.2x | 0.17 s | 0.12 s | 151 MB | 137 MB | 104 MB |
| ocel.read | order-management | 0.01 s | 0.01 s | 1.3x | 0.01 s | 0.01 s | 106 MB | 106 MB | 104 MB |
| ocel.read | windows-events | 0.52 s | 0.13 s | 4.1x | 0.52 s | 0.36 s | 275 MB | 218 MB | 104 MB |

### 17. First N cases from the case codes (`f6eb33d`)

Clustering, features, ILP and correlation mining run on the first 20,000 cases of a bigger
log. Finding them took `nunique`, `unique` and `isin` over the case column. With the
column coded in order of first appearance they are the codes below 20,000.

| task | log | wall before | wall now | speedup | CPU before | CPU now | peak RSS before | peak RSS now | RSS at start |
|---|---|---|---|---|---|---|---|---|---|
| advanced.cluster | bpic2018 | 6.74 s | 2.65 s | 2.5x | 25.41 s | 21.52 s | 795 MB | 636 MB | 228 MB |
| advanced.cluster | bpic2019 | 5.38 s | 1.54 s | 3.5x | 19.64 s | 15.58 s | 807 MB | 588 MB | 253 MB |
| advanced.cluster | bpic2019x4 | 5.67 s | 1.69 s | 3.4x | 20.24 s | 16.39 s | 1545 MB | 917 MB | 495 MB |
| advanced.cluster | bpic2019x6 | 6.60 s | 1.75 s | 3.8x | 19.90 s | 17.30 s | 2251 MB | 1157 MB | 642 MB |
| advanced.cluster | sepsis | 0.70 s | 0.50 s | 1.4x | 2.00 s | 1.71 s | 283 MB | 287 MB | 201 MB |
| advanced.correlation | bpic2018 | 0.44 s | 0.24 s | 1.8x | 0.44 s | 0.28 s | 519 MB | 349 MB | 229 MB |
| advanced.correlation | bpic2019 | 0.21 s | 0.06 s | 3.4x | 0.21 s | 0.18 s | 503 MB | 331 MB | 257 MB |
| advanced.correlation | bpic2019x4 | 0.76 s | 0.17 s | 4.5x | 0.76 s | 0.87 s | 1350 MB | 712 MB | 505 MB |
| advanced.correlation | bpic2019x6 | 1.29 s | 0.20 s | 6.4x | 1.29 s | 1.24 s | 2094 MB | 944 MB | 635 MB |
| advanced.correlation | sepsis | 0.01 s | 0.00 s |  | 0.01 s | 0.00 s | 197 MB | 198 MB | 197 MB |
| advanced.features | bpic2018 | 0.70 s | 0.26 s | 2.7x | 0.70 s | 0.30 s | 519 MB | 330 MB | 229 MB |
| advanced.features | bpic2019 | 0.54 s | 0.15 s | 3.5x | 0.54 s | 0.28 s | 537 MB | 354 MB | 259 MB |
| advanced.features | bpic2019x4 | 1.09 s | 0.25 s | 4.4x | 1.09 s | 0.94 s | 1361 MB | 692 MB | 484 MB |
| advanced.features | bpic2019x6 | 1.56 s | 0.31 s | 5.0x | 1.56 s | 1.35 s | 2073 MB | 958 MB | 648 MB |
| advanced.features | sepsis | 0.04 s | 0.03 s | 1.2x | 0.04 s | 0.03 s | 198 MB | 198 MB | 194 MB |
| advanced.ilp | bpic2018 | 20.03 s | 2.41 s | 8.3x | 20.03 s | 31.03 s | 648 MB | 550 MB | 232 MB |
| advanced.ilp | bpic2019 | 7.92 s | 1.14 s | 6.9x | 7.92 s | 15.08 s | 516 MB | 409 MB | 259 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | 1.03 s | 7.2x | 7.38 s | 13.75 s | 1364 MB | 697 MB | 490 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | 1.42 s | 6.2x | 8.87 s | 15.96 s | 2088 MB | 944 MB | 637 MB |
| advanced.ilp | sepsis | 0.60 s | 0.09 s | 6.4x | 0.60 s | 1.29 s | 204 MB | 249 MB | 197 MB |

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
| xes.read | bpic2017 | 5.75 s | 0.66 s | 8.7x | 5.75 s | 4.09 s | 1426 MB | 407 MB | 104 MB |
| xes.read | bpic2018 | 21.83 s | 2.18 s | 10.0x | 21.83 s | 11.49 s | 5156 MB | 1322 MB | 104 MB |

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
| conformance.token_replay | bpic2018 | 6.52 s | 0.62 s | 10.5x | 6.52 s | 3.27 s | 1175 MB | 662 MB | 216 MB |
| conformance.token_replay | bpic2019 | 4.55 s | 0.50 s | 9.2x | 4.55 s | 4.02 s | 670 MB | 492 MB | 244 MB |
| conformance.token_replay | bpic2019x4 | 8.43 s | 0.75 s | 11.3x | 8.42 s | 4.86 s | 1974 MB | 905 MB | 470 MB |
| conformance.token_replay | bpic2019x6 | 12.10 s | 1.05 s | 11.5x | 12.10 s | 5.82 s | 2864 MB | 1260 MB | 628 MB |
| conformance.token_replay | sepsis | 0.12 s | 0.02 s | 6.7x | 0.12 s | 0.14 s | 185 MB | 196 MB | 174 MB |
| discovery.inductive | bpic2018 | 1.63 s | 0.26 s | 6.2x | 1.63 s | 0.40 s | 558 MB | 362 MB | 210 MB |
| discovery.inductive | bpic2019 | 1.39 s | 0.18 s | 7.8x | 1.39 s | 0.37 s | 585 MB | 365 MB | 244 MB |
| discovery.inductive | bpic2019x4 | 5.49 s | 0.51 s | 10.8x | 5.49 s | 1.51 s | 1655 MB | 899 MB | 471 MB |
| discovery.inductive | bpic2019x6 | 11.60 s | 1.03 s | 11.3x | 11.59 s | 2.75 s | 2562 MB | 1292 MB | 622 MB |
| discovery.inductive | sepsis | 0.03 s | 0.02 s | 1.5x | 0.03 s | 0.04 s | 180 MB | 184 MB | 181 MB |
| discovery.inductive_imf | bpic2018 | 1.58 s | 0.24 s | 6.5x | 1.58 s | 0.38 s | 550 MB | 356 MB | 210 MB |
| discovery.inductive_imf | bpic2019 | 1.32 s | 0.20 s | 6.7x | 1.32 s | 0.38 s | 567 MB | 369 MB | 241 MB |
| discovery.inductive_imf | bpic2019x4 | 5.64 s | 0.54 s | 10.4x | 5.64 s | 1.48 s | 1705 MB | 915 MB | 478 MB |
| discovery.inductive_imf | bpic2019x6 | 11.58 s | 0.99 s | 11.7x | 11.58 s | 2.69 s | 2590 MB | 1279 MB | 618 MB |
| discovery.inductive_imf | sepsis | 0.02 s | 0.01 s | 1.7x | 0.02 s | 0.02 s | 186 MB | 185 MB | 183 MB |
| process_tree.imf | bpic2018 | 0.87 s | 0.16 s | 5.3x | 0.87 s | 0.28 s | 622 MB | 315 MB | 218 MB |
| process_tree.imf | bpic2019 | 0.62 s | 0.14 s | 4.5x | 0.62 s | 0.31 s | 650 MB | 342 MB | 242 MB |
| process_tree.imf | bpic2019x4 | 2.34 s | 0.26 s | 9.2x | 2.34 s | 1.12 s | 1829 MB | 807 MB | 478 MB |
| process_tree.imf | bpic2019x6 | 3.58 s | 0.35 s | 10.2x | 3.58 s | 1.66 s | 2737 MB | 1112 MB | 619 MB |
| process_tree.imf | sepsis | 0.01 s | 0.01 s | 2.0x | 0.01 s | 0.01 s | 179 MB | 178 MB | 177 MB |
| process_tree.pnml | bpic2018 | 0.81 s | 0.17 s | 4.7x | 0.81 s | 0.36 s | 618 MB | 312 MB | 213 MB |
| process_tree.pnml | bpic2019 | 0.57 s | 0.16 s | 3.4x | 0.57 s | 0.53 s | 633 MB | 344 MB | 240 MB |
| process_tree.pnml | bpic2019x4 | 2.03 s | 0.37 s | 5.4x | 2.03 s | 2.01 s | 1844 MB | 859 MB | 469 MB |
| process_tree.pnml | bpic2019x6 | 3.07 s | 0.49 s | 6.2x | 3.07 s | 2.97 s | 2778 MB | 1209 MB | 625 MB |
| process_tree.pnml | sepsis | 0.03 s | 0.01 s | 1.8x | 0.03 s | 0.02 s | 186 MB | 185 MB | 182 MB |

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
| ocel.write | aoe2 | 5.21 s | 1.52 s | 3.4x | 5.21 s | 9.28 s | 4260 MB | 2144 MB | 1057 MB |
| ocel.write | boston-food-inspections | 1.44 s | 0.65 s | 2.2x | 1.44 s | 1.99 s | 1142 MB | 687 MB | 509 MB |
| ocel.write | container-logistics | not run | 0.03 s |  | not run | 0.08 s | not run | 150 MB | 137 MB |
| ocel.write | order-management | not run | 0.00 s |  | not run | 0.00 s | not run | 107 MB | 107 MB |
| ocel.write | windows-events | 0.17 s | 0.07 s | 2.5x | 0.17 s | 0.27 s | 275 MB | 232 MB | 182 MB |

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
| ocel.read | aoe2 | 17.13 s | 2.18 s | 7.9x | 16.74 s | 9.99 s | 4260 MB | 1267 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.08 s | 3.6x | 3.84 s | 3.51 s | 1142 MB | 581 MB | 104 MB |
| ocel.read | container-logistics | 0.17 s | 0.08 s | 2.2x | 0.17 s | 0.12 s | 151 MB | 137 MB | 104 MB |
| ocel.read | order-management | 0.01 s | 0.01 s | 1.3x | 0.01 s | 0.01 s | 106 MB | 106 MB | 104 MB |
| ocel.read | windows-events | 0.52 s | 0.13 s | 4.1x | 0.52 s | 0.36 s | 275 MB | 218 MB | 104 MB |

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
| load.sidecar | bpic2018 | 0.11 s | 0.13 s | 0.8x | 0.21 s | 0.20 s | 387 MB | 287 MB | 107 MB |
| load.sidecar | bpic2019 | 0.13 s | 0.14 s | 0.9x | 0.33 s | 0.23 s | 463 MB | 326 MB | 107 MB |
| load.sidecar | bpic2019x4 | 0.46 s | 0.55 s | 0.8x | 1.08 s | 0.90 s | 1251 MB | 623 MB | 107 MB |
| load.sidecar | bpic2019x6 | 0.74 s | 0.84 s | 0.9x | 1.58 s | 1.39 s | 1917 MB | 786 MB | 107 MB |
| load.sidecar | sepsis | 0.03 s | 0.02 s | 1.3x | 0.08 s | 0.07 s | 176 MB | 179 MB | 107 MB |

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
| advanced.ilp | bpic2018 | 20.03 s | 2.41 s | 8.3x | 20.03 s | 31.03 s | 648 MB | 550 MB | 232 MB |
| advanced.ilp | bpic2019 | 7.92 s | 1.14 s | 6.9x | 7.92 s | 15.08 s | 516 MB | 409 MB | 259 MB |
| advanced.ilp | bpic2019x4 | 7.38 s | 1.03 s | 7.2x | 7.38 s | 13.75 s | 1364 MB | 697 MB | 490 MB |
| advanced.ilp | bpic2019x6 | 8.87 s | 1.42 s | 6.2x | 8.87 s | 15.96 s | 2088 MB | 944 MB | 637 MB |
| advanced.ilp | sepsis | 0.60 s | 0.09 s | 6.4x | 0.60 s | 1.29 s | 204 MB | 249 MB | 197 MB |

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
| xes.read | bpic2017 | 5.75 s | 0.66 s | 8.7x | 5.75 s | 4.09 s | 1426 MB | 407 MB | 104 MB |
| xes.read | bpic2018 | 21.83 s | 2.18 s | 10.0x | 21.83 s | 11.49 s | 5156 MB | 1322 MB | 104 MB |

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
| ocel.read | aoe2 | 17.13 s | 2.18 s | 7.9x | 16.74 s | 9.99 s | 4260 MB | 1267 MB | 104 MB |
| ocel.read | boston-food-inspections | 3.84 s | 1.08 s | 3.6x | 3.84 s | 3.51 s | 1142 MB | 581 MB | 104 MB |
| ocel.read | container-logistics | 0.17 s | 0.08 s | 2.2x | 0.17 s | 0.12 s | 151 MB | 137 MB | 104 MB |
| ocel.read | order-management | 0.01 s | 0.01 s | 1.3x | 0.01 s | 0.01 s | 106 MB | 106 MB | 104 MB |
| ocel.read | windows-events | 0.52 s | 0.13 s | 4.1x | 0.52 s | 0.36 s | 275 MB | 218 MB | 104 MB |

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
| xes.write | bpic2017 | 5.40 s | 0.43 s | 12.5x | 4.99 s | 1.94 s | 2398 MB | 650 MB | 594 MB |
| xes.write | bpic2018 | 13.96 s | 1.15 s | 12.1x | 13.95 s | 6.06 s | 9254 MB | 2203 MB | 2029 MB |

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
| ocel.write | aoe2 | 5.21 s | 1.52 s | 3.4x | 5.21 s | 9.28 s | 4260 MB | 2144 MB | 1057 MB |
| ocel.write | boston-food-inspections | 1.44 s | 0.65 s | 2.2x | 1.44 s | 1.99 s | 1142 MB | 687 MB | 509 MB |
| ocel.write | container-logistics | not run | 0.03 s |  | not run | 0.08 s | not run | 150 MB | 137 MB |
| ocel.write | order-management | not run | 0.00 s |  | not run | 0.00 s | not run | 107 MB | 107 MB |
| ocel.write | windows-events | 0.17 s | 0.07 s | 2.5x | 0.17 s | 0.27 s | 275 MB | 232 MB | 182 MB |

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
| mining.batches | bpic2018 | 0.00 s | 0.00 s |  | 0.00 s | 0.00 s | 408 MB | 277 MB | 223 MB |
| mining.batches | bpic2019 | 1.71 s | 0.31 s | 5.5x | 1.71 s | 0.52 s | 723 MB | 464 MB | 261 MB |
| mining.batches | bpic2019x4 | 6.87 s | 1.30 s | 5.3x | 6.87 s | 2.37 s | 2134 MB | 1221 MB | 483 MB |
| mining.batches | bpic2019x6 | 8.03 s | 1.11 s | 7.2x | 8.03 s | 2.95 s | 2809 MB | 1324 MB | 638 MB |
| mining.batches | sepsis | 0.02 s | 0.01 s | 2.9x | 0.02 s | 0.01 s | 204 MB | 204 MB | 200 MB |
| mining.dcr | bpic2018 | 2.09 s | 0.71 s | 2.9x | 2.09 s | 0.95 s | 618 MB | 443 MB | 230 MB |
| mining.dcr | bpic2019 | 0.45 s | 0.20 s | 2.3x | 0.45 s | 0.43 s | 579 MB | 369 MB | 260 MB |
| mining.dcr | bpic2019x4 | 1.18 s | 0.33 s | 3.5x | 1.18 s | 1.29 s | 1516 MB | 814 MB | 494 MB |
| mining.dcr | bpic2019x6 | 2.65 s | 0.62 s | 4.3x | 2.65 s | 2.31 s | 2226 MB | 1136 MB | 645 MB |
| mining.dcr | sepsis | 0.02 s | 0.01 s | 3.2x | 0.02 s | 0.01 s | 204 MB | 202 MB | 200 MB |
| mining.declare | bpic2018 | 8.21 s | 0.75 s | 11.0x | 8.20 s | 0.99 s | 618 MB | 441 MB | 226 MB |
| mining.declare | bpic2019 | 1.06 s | 0.19 s | 5.7x | 1.06 s | 0.38 s | 598 MB | 367 MB | 255 MB |
| mining.declare | bpic2019x4 | 1.75 s | 0.37 s | 4.7x | 1.75 s | 1.29 s | 1502 MB | 814 MB | 493 MB |
| mining.declare | bpic2019x6 | 3.24 s | 0.63 s | 5.2x | 3.24 s | 2.27 s | 2216 MB | 1128 MB | 637 MB |
| mining.declare | sepsis | 0.10 s | 0.01 s | 10.6x | 0.10 s | 0.02 s | 204 MB | 202 MB | 199 MB |
| mining.insights | bpic2018 | 15.77 s | 5.11 s | 3.1x | 15.76 s | 5.19 s | 1422 MB | 1122 MB | 277 MB |
| mining.insights | bpic2019 | 10.80 s | 5.39 s | 2.0x | 11.87 s | 6.70 s | 1142 MB | 1030 MB | 315 MB |
| mining.insights | bpic2019x4 | 46.63 s | 23.45 s | 2.0x | 47.77 s | 25.56 s | 3549 MB | 3171 MB | 544 MB |
| mining.insights | bpic2019x6 | 83.86 s | 40.14 s | 2.1x | 84.98 s | 43.22 s | 4933 MB | 4206 MB | 689 MB |
| mining.insights | sepsis | 0.34 s | 0.19 s | 1.7x | 0.34 s | 0.30 s | 262 MB | 282 MB | 248 MB |
| mining.log_skeleton | bpic2018 | 5.22 s | 0.04 s | 125.9x | 5.22 s | 0.22 s | 537 MB | 313 MB | 227 MB |
| mining.log_skeleton | bpic2019 | 2.88 s | 0.08 s | 36.1x | 2.88 s | 0.37 s | 622 MB | 350 MB | 262 MB |
| mining.log_skeleton | bpic2019x4 | 9.74 s | 0.22 s | 43.6x | 9.74 s | 1.34 s | 1681 MB | 843 MB | 493 MB |
| mining.log_skeleton | bpic2019x6 | 14.80 s | 0.42 s | 35.0x | 14.80 s | 2.40 s | 2519 MB | 1197 MB | 633 MB |
| mining.log_skeleton | sepsis | 0.06 s | 0.00 s |  | 0.06 s | 0.01 s | 196 MB | 204 MB | 203 MB |
| mining.ltl | bpic2018 | 1.39 s | 0.68 s | 2.1x | 1.39 s | 0.68 s | 671 MB | 370 MB | 224 MB |
| mining.ltl | bpic2019 | 5.72 s | 0.44 s | 13.0x | 5.72 s | 0.44 s | 697 MB | 343 MB | 259 MB |
| mining.ltl | bpic2019x4 | 23.43 s | 1.91 s | 12.3x | 23.43 s | 1.91 s | 2054 MB | 805 MB | 499 MB |
| mining.ltl | bpic2019x6 | 35.41 s | 3.14 s | 11.3x | 35.40 s | 3.14 s | 3113 MB | 1100 MB | 644 MB |
| mining.ltl | sepsis | 0.03 s | 0.00 s |  | 0.03 s | 0.00 s | 209 MB | 199 MB | 199 MB |
| mining.rework | bpic2018 | 6.09 s | 1.29 s | 4.7x | 6.08 s | 1.49 s | 1119 MB | 598 MB | 227 MB |
| mining.rework | bpic2019 | 1.02 s | 0.34 s | 3.0x | 1.02 s | 0.71 s | 671 MB | 414 MB | 261 MB |
| mining.rework | bpic2019x4 | 4.60 s | 1.28 s | 3.6x | 4.60 s | 3.00 s | 2006 MB | 1067 MB | 491 MB |
| mining.rework | bpic2019x6 | 8.66 s | 2.14 s | 4.0x | 8.66 s | 5.34 s | 3132 MB | 1484 MB | 635 MB |
| mining.rework | sepsis | 0.03 s | 0.01 s | 2.8x | 0.03 s | 0.02 s | 205 MB | 203 MB | 200 MB |
| mining.temporal_profile | bpic2018 | 2.90 s | 0.46 s | 6.3x | 2.90 s | 0.60 s | 1002 MB | 396 MB | 233 MB |
| mining.temporal_profile | bpic2019 | 0.69 s | 0.35 s | 2.0x | 0.69 s | 0.72 s | 649 MB | 417 MB | 257 MB |
| mining.temporal_profile | bpic2019x4 | 2.79 s | 1.33 s | 2.1x | 2.79 s | 2.92 s | 1808 MB | 1021 MB | 500 MB |
| mining.temporal_profile | bpic2019x6 | 6.06 s | 2.74 s | 2.2x | 6.05 s | 5.67 s | 2762 MB | 1435 MB | 633 MB |
| mining.temporal_profile | sepsis | 0.01 s | 0.01 s | 1.1x | 0.01 s | 0.01 s | 203 MB | 203 MB | 200 MB |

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
- Full backend suite at the tip (after round 7): 3606 passed, 14 skipped (3298 before this work, plus the tests added here).
- Differential goldens, old build against new: about 60 steps per log (service results,
  `app.services.pm` functions, `rust_accel` wrappers, XES round trip) on 21 logs, from
  generated logs of a few hundred events to BPIC 2019 x6. 1,311 steps compared, all equal, checked again after each round.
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
- Mining request paths: 25 calls (findings, rework, Declare, DCR, log skeleton, LTL,
  batches, temporal profile, case explorer, organisational checks, statistics, variants,
  bottlenecks, simulation summary) on 19 logs, 475 results recorded from the unchanged
  build, all equal.

## Bug fixed on the way

Every `rust_accel` wrapper, SNA, case overlap and the ILP miner panicked on a frame with a
missing case id or activity (the category code -1 was used as an index). Those rows are now
left out (`bfc8a6a`, `tests/test_pm_missing_values.py`). The feature tables wrote such an
event into the last case's row; they skip it now.

## Next

What is left, biggest first, as of round 7. For the next round, in this order:

- Findings (`generate_insights`) on big logs: 5 s on BPIC 2018, about 40 s on the
  9.6M-event log, the slowest request there is, and 4 GB at the peak there (the results of
  the sub-analyses and what pandas allocates for each group-by are never handed back). A profile on 6.4M events shows no single culprit any
  more: pandas factorizes string columns 34 times (5.2 s), mostly `groupby(case)` and
  `groupby(activity)` inside bottlenecks, root cause, case overlap and the findings code
  itself, and sorts 113 times (3.9 s). The fix is the one of section 1 applied to pandas:
  inside `shared(df)`, group by the integer codes (or a Categorical built from them, which
  costs nothing) and put the case ids back on the result. One helper, about 30 call sites
  in `bottleneck.py`, `root_cause.py`, `mining/insights.py`, `mining/performance.py`,
  `transition_cache.py`. Each site needs its result compared; the recorded outputs of the
  mining paths (`mine0/`) cover them.
- Temporal profile on the 9.6M-event log: 2.7 s, now mostly the two passes over the
  eventually-follows pairs of every case, on one core.
- Batches on the 9.6M-event log: 1.1 s, 0.7 s of it the native detection on one core.
- Other mining paths not yet looked at, on BPIC 2018: dotted chart 1.3 s, timeline 1.0 s,
  simulation summary 1.6 s, bottlenecks 1.1 s, rework 1.2 s (0.4 s of it the variant
  ranking), LTL 0.6 s (two pandas factorizes).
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

To resume: branch `feat/rust-core-opt`, build with `maturin develop --release` in
`backend/rust_accel`. Baseline tree and extension for "before" runs and for differential
checks are `basetree/` and `base_ext/` in the scratch folder named in the brief
(`.../scratchpad/opt`). The checks, all in that folder:

- `run_gold.sh <out>` then `gcmp.py gold0 <out>`: about 60 steps per flat log on 21 logs
  (`golden.py`); ILP places compared as sets.
- `run_gold_ocel.sh <out>` then `gcmp.py gold0 <out>`: 11 OCEL files.
- `run_mine.sh <out> [prefix]` then `gcmp.py mine0 <out>`: the 25 mining paths on 19 logs
  (`mine_t.py`; `mine_prof.py <log> <step>` profiles one).
- `ocel_edge3.py` and `ocel_write_fuzz.py` (generated OCEL documents: frames against
  `oe3_base.pkl`, written bytes against `owf_base.pkl`), `xes_fuzz.py` and `xes_bench.py`
  (XES parse digests, frame hashes, file SHA-1).

`snap.sh <name>` copies the app and the built extension so a long check is not disturbed
by the next build. Those files live on a RAM disk and are gone after a reboot. The
scripts are short, the baseline is commit `bfc8a6a`, and `bench_opt.py --tree ... --ext
...` rebuilds "before" numbers from it.
