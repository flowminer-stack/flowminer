# Checks for the Rust-core optimization work

These scripts compare the results of one build of the app with another, step by step.
They back the "Correctness checks" section of `docs/perf/rust-optimization/report.md`.
The baseline is commit `bfc8a6a`, the last one before the optimization work. Baselines
and outputs are hundreds of MB and stay out of the repo, in `$OPT_OUT`
(default `/tmp/flowminer-opt`, a RAM disk on most machines, so a reboot clears it).

## What you need

- The logs of `bench_switch.py` as parquet in `$BENCH_CACHE`
  (`python backend/scripts/bench_switch.py` prepares them; `bpic2019x6` is built in memory).
- The public test logs next to the repo in `flowminer-testlogs`, or `FLOWMINER_TESTLOGS`.
- `backend/venv` with the extension built: `cd backend/rust_accel && maturin develop --release`.

Every Python script takes the build to test from two variables: `GOLD_BACK` (a `backend`
directory holding `app/`) and `GOLD_EXT` (a directory holding the `flowminer_accel`
package). Unset, they mean this checkout and the extension installed in the venv.

## Regenerating the baselines

```bash
git worktree add /tmp/flowminer-opt/basetree bfc8a6a
cd /tmp/flowminer-opt/basetree/backend/rust_accel
maturin build --release -o /tmp/flowminer-opt/wheel
mkdir -p /tmp/flowminer-opt/base_ext
unzip -o /tmp/flowminer-opt/wheel/*.whl 'flowminer_accel/*' -d /tmp/flowminer-opt/base_ext

export GOLD_BACK=/tmp/flowminer-opt/basetree/backend GOLD_EXT=/tmp/flowminer-opt/base_ext
B=/tmp/flowminer-opt
backend/scripts/opt_checks/run_gold.sh $B/gold0          # 21 flat logs, about 25 minutes
backend/scripts/opt_checks/run_gold_ocel.sh $B/gold0     # 11 OCEL files
backend/scripts/opt_checks/run_mine.sh $B/mine0          # 25 mining paths on 19 logs
python backend/scripts/opt_checks/ocel_edge3.py $B/oe3_base.pkl
python backend/scripts/opt_checks/ocel_write_fuzz.py $B/owf_base.pkl
unset GOLD_BACK GOLD_EXT
```

Round 9 fixed four bugs that change results on purpose (drift tie order, the seed of
stochastic conformance, DBSCAN, timeline and dotted chart on missing values). The
baseline of those steps is the old build with only these fixes, so after recording the
above, record them once more from a patched copy and replace the entries:

```bash
cp -r $B/basetree/backend/app $B/basefix_app && mkdir -p $B/basefix/backend && mv $B/basefix_app $B/basefix/backend/app
(cd $B/basefix && patch -p1 < "$OLDPWD/backend/scripts/opt_checks/round9_bugfixes.patch")
export GOLD_BACK=$B/basefix/backend GOLD_EXT=$B/base_ext
backend/scripts/opt_checks/run_mine.sh $B/minefix cases.timeline,cases.dotted,drift.detect,adv.dbscan,conf.
unset GOLD_BACK GOLD_EXT
python backend/scripts/opt_checks/merge_gold.py $B/mine0 $B/minefix --replace
```

`mine_t.py` calls a few functions with arguments that did not exist at `bfc8a6a`. A step
that raises is recorded as an exception on both sides, so look at the "EXC" lines of the
baseline run before trusting it.

## Checking a build

```bash
backend/scripts/opt_checks/run_gold.sh $B/gold_new && python backend/scripts/opt_checks/gcmp.py $B/gold0 $B/gold_new
backend/scripts/opt_checks/run_gold_ocel.sh $B/gold_new_ocel && python backend/scripts/opt_checks/gcmp.py $B/gold0 $B/gold_new_ocel
backend/scripts/opt_checks/run_mine.sh $B/mine_new && python backend/scripts/opt_checks/gcmp.py $B/mine0 $B/mine_new
python backend/scripts/opt_checks/ocel_edge3.py $B/oe3_new.pkl && cmp $B/oe3_base.pkl $B/oe3_new.pkl
python backend/scripts/opt_checks/ocel_write_fuzz.py $B/owf_new.pkl && cmp $B/owf_base.pkl $B/owf_new.pkl
```

`gcmp.py` prints one `DIFF` line per step that differs and a count at the end. It compares
the ILP service result as sets, because that result lists places from a Python set and
its order changes from run to run on any build.

The rest:

- `golden.py <log> <outdir>`: the flat steps of one log. `golden_ocel.py` is its OCEL twin.
- `mine_t.py <log> [prefix] [--dump out.pkl]`: times the mining paths of one log, and
  pickles their results with `--dump`. `mine_prof.py <log> <step>` profiles one of them.
- `xes_fuzz.py <lo> <hi>`: parse digests of generated XES documents, to diff between builds.
- `xes_bench.py <file.xes.gz> [read|write <out>]`: frame hashes and the SHA-1 of a written file.
- `snap.sh <name>`: freeze the app and the built extension for a long check.
- `run_gold.sh` and `run_mine.sh` wait until 14 GB of memory are free before each log.
