#!/usr/bin/env bash
#
# container-health.sh: list the stack's containers that restarted, were
# killed for memory, or are not running. `make doctor` runs it after the
# in-container doctor, which can't see other containers.
#
# Docker clears the OOMKilled flag when it restarts a container, so after
# an automatic restart the only trace left is RestartCount. A count above
# zero on a service nobody restarted by hand is worth a look. See
# docs/ops/memory.md for how to tell an OOM kill from a crash.
#
# Exit status: 1 if a container is down or was OOM-killed, otherwise 0.
set -uo pipefail

cd "$(dirname "$0")/.."

if ! docker compose version >/dev/null 2>&1; then
    echo "container-health: docker compose is not available, skipping." >&2
    exit 0
fi

ids=$(docker compose ps -a -q 2>/dev/null || true)
if [[ -z "$ids" ]]; then
    echo "container-health: no containers found for this compose project, skipping."
    exit 0
fi

status=0
echo "Containers:"
# shellcheck disable=SC2086
while IFS='|' read -r name state restarts oom exitcode started; do
    name="${name#/}"
    note=""
    level="ok  "
    if [[ "$state" != "running" ]]; then
        level="FAIL"
        note="state is ${state} (exit code ${exitcode})"
        status=1
    elif [[ "$oom" == "true" ]]; then
        level="FAIL"
        note="killed for memory (OOMKilled) and restarted"
        status=1
    elif [[ "$restarts" != "0" ]]; then
        level="warn"
        note="restarted ${restarts} time(s) since it was created, last start ${started}"
    fi
    printf '  [%s] %-34s %s\n' "$level" "$name" "$note"
done < <(docker inspect \
    --format '{{.Name}}|{{.State.Status}}|{{.RestartCount}}|{{.State.OOMKilled}}|{{.State.ExitCode}}|{{.State.StartedAt}}' \
    $ids)

if [[ $status -ne 0 ]]; then
    echo "A container is down or was killed for memory. See docs/ops/memory.md."
fi
exit $status
