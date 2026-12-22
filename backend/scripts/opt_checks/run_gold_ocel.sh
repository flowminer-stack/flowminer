#!/bin/bash
# usage: run_gold_ocel.sh <outdir>   (the 11 files of the OCEL golden pass)
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
source $S/ocel_specs.sh
python $S/golden_ocel.py $1 $OCEL_SPECS \
  win-xml=$TL/ocel2-collection-xml-7logs/7_windows_events/7_windows_events.xml \
  o2c-xml=$(ls $TL/ocel2-collection-xml-7logs/3_o2c/*.xml | head -1) \
  boston=$TL/ocel2-boston-food-inspections/boston-inspections-history.json 2>&1
