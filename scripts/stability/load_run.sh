#!/usr/bin/env bash
# Run one locust load step against a compose stack and sample per-container
# memory and CPU every 5 s while it runs.
#
#   scripts/stability/load_run.sh <compose-project> <base-url> <env.json> <users> <duration> <out-dir> [locust args...]
#   scripts/stability/load_run.sh fmstab http://localhost:3100 /tmp/env.json 25 3m /tmp/load
#
# Writes <out-dir>/u<users>_stats.csv (locust) and <out-dir>/stats-u<users>.tsv
# (docker stats samples). env.json comes from seed_stack.py. Needs locust on PATH
# or in $LOCUST.
set -euo pipefail

project="$1"; base="$2"; env_json="$3"; users="$4"; duration="$5"; out="$6"; shift 6
here="$(cd "$(dirname "$0")" && pwd)"
locust_bin="${LOCUST:-locust}"
mkdir -p "$out"

sample() {
    while true; do
        docker stats --no-stream \
            --format "$(date +%H:%M:%S)\t{{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}" \
            $(docker ps --format '{{.Names}}' | grep "^${project}-") >> "$out/stats-u${users}.tsv" 2>/dev/null || true
        sleep 5
    done
}
sample &
sampler=$!
trap 'kill "$sampler" 2>/dev/null || true' EXIT

STAB_ENV="$env_json" "$locust_bin" -f "$here/locustfile.py" --host "$base" --headless \
    -u "$users" -r "$(( users < 10 ? users : 10 ))" -t "$duration" \
    --csv "$out/u${users}" --only-summary "$@"

# Peak memory per container during the run.
awk -F'\t' '{
    split($3, m, " / "); v = m[1]
    if (v ~ /GiB/) { sub(/GiB/, "", v); v *= 1024 } else if (v ~ /MiB/) { sub(/MiB/, "", v) } else if (v ~ /KiB/) { sub(/KiB/, "", v); v /= 1024 }
    if (v > peak[$2]) peak[$2] = v
} END { for (c in peak) printf "peak %-22s %8.0f MiB\n", c, peak[c] }' "$out/stats-u${users}.tsv" | sort
