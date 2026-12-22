#!/bin/bash
# usage: run_gold.sh <outdir> [logs...]   about 60 steps per flat log, pickled for gcmp.py
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
out=$1; shift
logs="$@"
[ -z "$logs" ] && logs="running-example rand1 rand2 rand3 rand4 rand5 rand6 rand7 rand8 rand9 sepsis-dirty sepsis-intcase sepsis-cat unicode sepsis sepsis-shuffled bpic2019-bytime bpic2019 bpic2018 bpic2019x4 bpic2019x6"
for l in $logs; do
  wait_mem
  python -u $S/golden.py $l $out 2>&1
done
echo ALLDONE
