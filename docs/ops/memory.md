# Memory limits and OOM kills

Every service in `docker-compose.yml` has a memory limit. When a container goes past
its limit, the Linux kernel kills it with SIGKILL. The process gets no chance to log
anything. Docker then restarts it (`restart: unless-stopped`), and the restart clears
the `OOMKilled` flag. Every request that was in flight fails with a 502 from nginx,
and for a few seconds so does everything else.

FlowMiner leaves three traces, and you can read a fourth from Docker.

## Limits

| Service | Limit | Notes |
|---|---|---|
| backend | 4 GiB | Two API processes by default. One process peaked at 1.6 GiB in the load tests, and each keeps its own cache of loaded logs (300 to 600 MB). Raise the limit together with `WEB_CONCURRENCY`. |
| worker (uploads and stats) | 2 GiB | Two jobs at a time. |
| worker-scheduled | 2 GiB | Reports, alerts, drift, backups, connector syncs. |
| worker-heavy | 3 GiB | One long analysis at a time. |
| db | 2 GiB | |
| redis | 1 GiB | |
| beat | 512 MiB | |
| frontend | 512 MiB | |

These are caps, not reservations. Change one with `mem_limit` in `docker-compose.yml`
and `docker compose up -d`. In Helm, change `resources.*.limits.memory` in
`values.yaml`.

`/tmp` and the home directory of the Python services are tmpfs mounts, so what they
hold counts against the service's limit.

## What FlowMiner logs

**Memory pressure.** Every 15 seconds each API process and worker reads the
container's memory from the cgroup. It uses the working set (the figure `docker stats`
shows), not the file cache. At 85 percent of the limit it logs a warning, at 95 percent
an error, and repeats at most every 5 minutes while memory stays up:

```
Memory pressure in the api container: 2610 MiB of 3072 MiB used (85 percent). At the
limit the kernel kills the container and every request in flight fails.
```

Search for it with `docker compose logs backend worker | grep "Memory pressure"`.

**Kernel kills inside the container.** When the kernel kills a process in the
container for memory (a worker child, for example) the cgroup's `oom_kill` counter
goes up, and the next sample logs `The kernel killed 1 process(es) ...`.

**An unclean stop.** Each service writes a small file to
`/data/uploads/.runtime/` with its last memory reading and whether the last run shut
down cleanly. A SIGKILL leaves it saying "not clean". The next start logs:

```
The previous run of this container (api) did not shut down cleanly. It was killed or
crashed. Its last memory reading, 12 s ago, was 2987 MiB of 3072 MiB (peak 2990 MiB).
```

A reading near the limit means the kernel killed it. A low reading means something
else did (a crash, `docker kill`, a host reboot).

`make doctor` lists any service with an unclean stop in the last 7 days.

## What Docker and the host show

```sh
# Restart count and the OOM flag for every container of this stack.
make doctor                       # runs scripts/container-health.sh
docker inspect -f '{{.Name}} restarts={{.RestartCount}} oom={{.State.OOMKilled}} exit={{.State.ExitCode}}' \
  $(docker compose ps -a -q)
```

* `RestartCount` above zero on a service nobody restarted is the signal that survives.
* `OOMKilled=true` with exit code 137 is an OOM kill that Docker has not restarted yet
  (a service that was stopped, or `restart: "no"`). After an automatic restart the
  flag is false again, so do not rely on it alone.
* Exit code 137 is SIGKILL. It is an OOM kill when the memory reading in the log is
  near the limit.

The host's kernel log has the definitive record:

```sh
sudo dmesg -T | grep -i -E "out of memory|oom-kill|killed process"
# or, on systemd hosts
sudo journalctl -k | grep -i -E "out of memory|oom-kill"
```

A line such as `Memory cgroup out of memory: Killed process 8123 (uvicorn)` with
`oom_memcg=/docker/<container id>` names the container. Compare the id with
`docker inspect -f '{{.Id}}' <container>`.

Live use, per container:

```sh
docker stats --no-stream
```

## What to do about it

1. Find what was running. The request log has the endpoint and log id. The usual
   causes are several analyses on a log with more than a million events at once, and
   an alignment on a large log.
2. Raise the limit of the service, if the host has the memory.
3. Split the load. `worker-heavy` runs one long analysis at a time on purpose.
4. In Helm, set requests close to limits so the scheduler does not overcommit a node.

To turn the watcher off, set `FLOWMINER_RUNTIME_WATCH=0` on the service.
