# Background workers and queues

Celery runs background work on three queues. Each has its own worker, so a long job
in one queue can't hold up the others (S-020).

| Queue | Worker (compose) | Helm key | Jobs | Slots |
|---|---|---|---|---|
| `interactive` | `worker` | `workers.interactive` | Upload processing and event log stats. What a person waits for after an upload. | 2 |
| `celery` | `worker-scheduled` | `workers.scheduled` | Everything beat starts (reports, alerts, drift, backups, connector syncs, stuck-upload cleanup) and the jobs those start. | 2 |
| `heavy` | `worker-heavy` | `workers.heavy` | Long analyses. Today the conformance alignment job. | 1 |

The default queue keeps the name `celery`, so a message queued before an upgrade still
has a consumer. Routing is in `backend/app/workers/celery_app.py` (`task_routes`). A
task with no route goes to `celery`. To send a new task to another queue, add it there.

All jobs have a one-hour limit. Every beat entry also has an `expires` value (its own
interval, six hours for the nightly jobs). A run that waited that long for a free worker
is dropped, so a stalled worker doesn't come back to a pile of stale runs.

## Custom compose files

A worker started without `--queues` reads only `celery`. If you keep your own compose
file, start one worker for each queue as `docker-compose.yml` does, or uploads wait in
`interactive` and nothing reads them. `fail_stuck_event_logs` marks such uploads as
failed after a while.

## Looking at the queues

```sh
# Jobs waiting in each queue (set REDIS_PASSWORD from .env)
for q in interactive celery heavy; do
  echo "$q $(docker compose exec -T redis redis-cli -a "$REDIS_PASSWORD" --no-auth-warning llen $q)"
done

# Which worker reads which queue
docker compose exec -T worker celery -A app.workers.celery_app inspect active_queues
```
