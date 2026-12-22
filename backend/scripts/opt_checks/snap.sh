#!/bin/bash
# usage: snap.sh <name>   copy the working tree's app and built extension to $OPT_OUT/snap_<name>,
# so a long check is not disturbed by the next edit or build. Prints the GOLD_BACK / GOLD_EXT to use.
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
W=$REPO/backend
name=${1:-new}
rm -rf $OPT_OUT/snap_$name; mkdir -p $OPT_OUT/snap_$name/backend $OPT_OUT/snap_$name/ext
rsync -a --exclude __pycache__ $W/app $OPT_OUT/snap_$name/backend/
cp -r $W/venv/lib/python3.12/site-packages/flowminer_accel $OPT_OUT/snap_$name/ext/
echo "GOLD_BACK=$OPT_OUT/snap_$name/backend GOLD_EXT=$OPT_OUT/snap_$name/ext"
