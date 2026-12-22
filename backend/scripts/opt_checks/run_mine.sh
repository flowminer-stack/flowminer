#!/bin/bash
# usage: run_mine.sh <outdir> [prefix]   the mining request paths on 19 logs, pickled for gcmp.py
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
mkdir -p $1
for l in running-example rand1 rand2 rand3 rand4 rand5 rand6 rand7 rand8 rand9 sepsis-dirty sepsis-intcase sepsis-cat unicode sepsis sepsis-shuffled bpic2019-bytime bpic2019 bpic2018; do
  wait_mem
  python $S/mine_t.py $l $2 --dump $1/$l.pkl
done
