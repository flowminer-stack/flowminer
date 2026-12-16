#!/usr/bin/env bash
#
# Verify that a backup restores: the newest pg_dump in ./backups goes into a
# throwaway Postgres 16 container, pg_restore must succeed, the core tables
# must be there, and every event-log file the database points at must be in
# the uploads archive taken with it. Catches empty dumps, corruption, version
# drift and a database whose files went missing: the failure modes that turn
# "we have backups" into "we had backups".
#
# Usage:
#   ./scripts/restore-test.sh                 # newest dump in ./backups
#   ./scripts/restore-test.sh path/to.dump    # a specific dump
#
# The throwaway container talks only over `docker exec` (no host port), so it
# never collides with a running stack.
set -euo pipefail

cd "$(dirname "$0")/.."

OUT_DIR="${BACKUP_OUTPUT_DIR:-./backups}"
DUMP="${1:-$(ls -1t "$OUT_DIR"/flowminer-*.dump 2>/dev/null | head -1 || true)}"
if [ -z "${DUMP:-}" ] || [ ! -f "$DUMP" ]; then
  echo "error: no dump found in $OUT_DIR. Run 'make backup' first, or pass a path." >&2
  exit 1
fi
echo "==> Restore-testing: $DUMP"

# make backup names the files of one run flowminer-<stamp>.dump,
# uploads-<stamp>.tar.gz and flowminer-<stamp>.key-fingerprint.
dump_dir="$(dirname "$DUMP")"
stamp="$(basename "$DUMP" .dump)"
stamp="${stamp#flowminer-}"
UPLOADS="$dump_dir/uploads-$stamp.tar.gz"
FINGERPRINT_FILE="$dump_dir/flowminer-$stamp.key-fingerprint"

PG_IMAGE="${RESTORE_TEST_PG_IMAGE:-postgres:16.6-alpine}"
CONTAINER="flowminer-restore-test-$$"
PGPW="restoretest"
WORK="$(mktemp -d)"

cleanup() {
  docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

docker run -d --name "$CONTAINER" \
  -e POSTGRES_PASSWORD="$PGPW" -e POSTGRES_USER=flowminer -e POSTGRES_DB=flowminer \
  "$PG_IMAGE" >/dev/null

# psql/pg_restore in the throwaway container, over TCP. The image's init
# phase runs a temporary server that listens on the Unix socket only, then
# restarts. Waiting on the socket (as this script used to) could start the
# restore against that temporary server, which then went away mid-restore:
# 2 runs in 5 failed with every table "MISSING" (S-009). The final server
# is the first one to listen on TCP.
pg() { docker exec -e PGPASSWORD="$PGPW" "$CONTAINER" "$@"; }

echo "==> Waiting for throwaway Postgres..."
ok=
for _ in $(seq 1 60); do
  if pg pg_isready -h 127.0.0.1 -U flowminer -d flowminer >/dev/null 2>&1; then ok=1; break; fi
  sleep 1
done
[ "${ok:-}" = 1 ] || { echo "error: throwaway Postgres never became ready" >&2; exit 1; }

docker cp "$DUMP" "$CONTAINER:/tmp/test.dump"
echo "==> pg_restore..."
# Any error fails the test, and pg_restore's own messages are shown: a dump
# that restores with errors is not a backup to rely on.
if ! pg pg_restore -h 127.0.0.1 -U flowminer -d flowminer --no-owner --no-acl \
      /tmp/test.dump 2>"$WORK/pg_restore.err"; then
  echo "restore-test FAILED: pg_restore reported errors:" >&2
  sed 's/^/    /' "$WORK/pg_restore.err" >&2
  exit 1
fi
if [ -s "$WORK/pg_restore.err" ]; then
  echo "    pg_restore warnings:"
  sed 's/^/    /' "$WORK/pg_restore.err"
fi

sql() { pg psql -h 127.0.0.1 -U flowminer -d flowminer -v ON_ERROR_STOP=1 -tAc "$1"; }

echo "==> Verifying restored tables..."
fail=0
for table in users projects event_logs; do
  if count=$(sql "SELECT count(*) FROM $table" 2>"$WORK/psql.err"); then
    echo "    $table: $(echo "$count" | tr -d '[:space:]') row(s)"
  else
    echo "    $table: MISSING ($(tr -d '\n' < "$WORK/psql.err"))" >&2
    fail=1
  fi
done

echo "==> Checking the uploads archive..."
if [ ! -f "$UPLOADS" ]; then
  echo "    WARNING: no $UPLOADS next to the dump, so event-log files can't be checked."
  echo "    'make backup' writes one; without it a restore has no event-log files."
elif ! tar -tzf "$UPLOADS" > "$WORK/archive.txt" 2>"$WORK/tar.err"; then
  echo "    $UPLOADS can't be read: $(tr -d '\n' < "$WORK/tar.err")" >&2
  fail=1
else
  # event_logs.file_path is absolute inside the containers (/data/uploads/...);
  # the archive holds the same files relative to /data/uploads (./...).
  sed -e 's|^\./||' -e '/\/$/d' -e '/^$/d' "$WORK/archive.txt" | sort -u > "$WORK/archived.txt"
  if [ "$fail" = 0 ]; then
    sql "SELECT file_path FROM event_logs WHERE file_path IS NOT NULL ORDER BY 1" > "$WORK/paths.txt"
  else
    : > "$WORK/paths.txt"
  fi
  total=0; missing=0; outside=0
  while IFS= read -r path; do
    [ -n "$path" ] || continue
    total=$((total + 1))
    case "$path" in
      /data/uploads/*)
        rel="${path#/data/uploads/}"
        if ! grep -qxF -- "$rel" "$WORK/archived.txt"; then
          [ "$missing" -lt 10 ] && echo "    missing from the archive: $path" >&2
          missing=$((missing + 1))
        fi ;;
      *) outside=$((outside + 1)) ;;
    esac
  done < "$WORK/paths.txt"
  echo "    $(wc -l < "$WORK/archived.txt" | tr -d ' ') file(s) archived; $total event log(s) point at a file"
  if [ "$outside" -gt 0 ]; then
    echo "    WARNING: $outside event log(s) point outside /data/uploads, so the archive can't hold them."
  fi
  if [ "$missing" -gt 0 ]; then
    echo "    $missing event-log file(s) are not in the archive." >&2
    fail=1
  fi
fi

echo "==> Encryption key"
secrets=$(sql "SELECT (SELECT count(*) FROM system_settings WHERE value_encrypted LIKE 'fne::%')
                    + (SELECT count(*) FROM connectors WHERE config::text LIKE '%\"fne::%')" 2>/dev/null \
          | tr -d '[:space:]' || true)
if [ -f "$FINGERPRINT_FILE" ]; then
  echo "    This backup was taken with encryption key fingerprint $(tr -d '[:space:]' < "$FINGERPRINT_FILE")."
else
  echo "    No key fingerprint next to this dump (backups from before 'make backup' wrote one)."
fi
if [ -n "$secrets" ] && [ "$secrets" != "0" ]; then
  echo "    $secrets stored setting(s)/connector(s) hold encrypted secrets. Restore next to the"
  echo "    same FLOWMINER_ENCRYPTION_KEY, then check 'make doctor': it shows the key's"
  echo "    fingerprint and FAILs if any stored secret can't be decrypted."
fi

echo
if [ "$fail" = 0 ]; then
  echo "restore-test PASSED: the dump restores, core tables are present and every event-log file is archived."
else
  echo "restore-test FAILED: see above." >&2
  exit 1
fi
