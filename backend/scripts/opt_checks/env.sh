# Sourced by the run_*.sh scripts. Override any of these from the environment.
S=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=${REPO:-$(cd "$S/../../.." && pwd)}
TL=${FLOWMINER_TESTLOGS:-$(dirname "$REPO")/flowminer-testlogs}
# Where baselines, snapshots and outputs go. Not in the repo: they are hundreds of MB.
OPT_OUT=${OPT_OUT:-/tmp/flowminer-opt}
export BENCH_CACHE=${BENCH_CACHE:-/tmp/flowminer-bench-cache}
source "$REPO/backend/venv/bin/activate"
wait_mem() {
  while [ "$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)" -lt 14 ]; do echo "waiting for memory"; sleep 60; done
}
