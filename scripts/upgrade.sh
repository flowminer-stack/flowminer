#!/usr/bin/env bash
#
# upgrade.sh: move a running FlowMiner install to the images named in
# docker-compose.yml (or to FLOWMINER_VERSION, if .env pins one).
#
#   1. Makes sure .env says which compose files to use. Installs from
#      before COMPOSE_FILE existed get the line added, matching how the
#      running stack was started (host port published or not).
#   2. Takes a backup with scripts/backup.sh while the old version runs.
#   3. Pulls the new images (or builds them from source with --build).
#   4. Recreates the containers and waits until every service is healthy.
#      The backend runs the database migrations when it starts.
#   5. Checks the UI port (localhost installs) and runs the doctor.
#
# Usage:
#   ./scripts/upgrade.sh [--build] [--no-backup]
#   make upgrade [build=1] [backup=0]
#
# For a git checkout, get the new release first:
#   git fetch --tags && git checkout v0.1.2 && make upgrade
set -euo pipefail

cd "$(dirname "$0")/.."

build=false
backup=true
for arg in "$@"; do
    case "$arg" in
        --build) build=true ;;
        --no-backup) backup=false ;;
        -h|--help)
            sed -n '2,21p' "$0" | sed 's/^# \{0,1\}//'
            exit 0 ;;
        *)
            echo "Unknown argument: $arg (try --help)" >&2
            exit 2 ;;
    esac
done

if [[ ! -f .env ]]; then
    echo "error: .env not found in $(pwd). Run this from the FlowMiner folder of an existing install." >&2
    exit 1
fi

LOCALHOST_FILES="docker-compose.yml:docker-compose.localhost.yml"

# Value of KEY from .env without sourcing it (last assignment wins).
env_file_value() {
    sed -n "s/^$1=//p" .env | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"
}

# ── 1. Compose files ────────────────────────────────────────────────
compose_file="${COMPOSE_FILE:-$(env_file_value COMPOSE_FILE)}"
if [[ -z "$compose_file" ]]; then
    # Older .env files have no COMPOSE_FILE line. Plain `docker compose`
    # commands then use docker-compose.yml alone, and an install started
    # with `make up` loses its host port. Look at the running frontend to
    # see which kind of install this is.
    frontend_id=$(docker compose ps -q frontend 2>/dev/null || true)
    if [[ -z "$frontend_id" ]]; then
        cat >&2 <<EOF
error: .env has no COMPOSE_FILE line, and the stack isn't running, so
this script can't tell whether the UI is published on a host port.
Add ONE of these lines to .env, then run 'make upgrade' again:

  COMPOSE_FILE=${LOCALHOST_FILES}    # you started it with 'make up'
  COMPOSE_FILE=docker-compose.yml    # a reverse proxy serves the UI
EOF
        exit 1
    fi
    published=$(docker inspect -f '{{range $p, $b := .HostConfig.PortBindings}}{{$p}} {{end}}' "$frontend_id")
    if [[ -n "$published" ]]; then
        compose_file="$LOCALHOST_FILES"
        why="the frontend publishes a host port (${published% })"
    else
        compose_file="docker-compose.yml"
        why="the frontend publishes no host port (reverse proxy install)"
    fi
    {
        echo ""
        echo "# Added by scripts/upgrade.sh: the compose files plain 'docker compose'"
        echo "# commands use. See .env.example, \"Compose files\"."
        echo "COMPOSE_PATH_SEPARATOR=:"
        echo "COMPOSE_FILE=${compose_file}"
    } >> .env
    echo "==> Added COMPOSE_FILE=${compose_file} to .env, because ${why}."
fi
export COMPOSE_PATH_SEPARATOR="${COMPOSE_PATH_SEPARATOR:-:}"
export COMPOSE_FILE="$compose_file"
publishes_port=false
[[ "$compose_file" == *docker-compose.localhost.yml* ]] && publishes_port=true

if [[ "$(env_file_value ENV)" == "development" ]]; then
    cat <<'EOF'
==> Note: .env sets ENV=development. Error responses then show exception
    text, and password-reset tokens go to the backend log. Unless this is
    a development machine, change that line to ENV=production.
EOF
fi

# ── 2. Backup ───────────────────────────────────────────────────────
if [[ "$backup" == "true" ]]; then
    if [[ -n "$(docker compose ps -q --status running db 2>/dev/null)" \
          && -n "$(docker compose ps -q --status running backend 2>/dev/null)" ]]; then
        echo "==> Backing up before the upgrade"
        ./scripts/backup.sh
    else
        echo "==> Skipping the backup: the db and backend services aren't both running."
        echo "    Start the stack and run 'make backup' first if you want one."
    fi
fi

# ── 3. Images ───────────────────────────────────────────────────────
if [[ "$build" == "true" ]]; then
    echo "==> Building images from this checkout"
    # docker-compose.build.yml tags the images :local (or FLOWMINER_VERSION),
    # so the build doesn't overwrite a release image pulled on this host.
    export COMPOSE_FILE="${COMPOSE_FILE}:docker-compose.build.yml"
    docker compose build
else
    echo "==> Pulling images"
    if ! docker compose pull; then
        cat >&2 <<'EOF'
error: docker compose pull failed. If FLOWMINER_VERSION in .env names an
image you built yourself, run 'make upgrade build=1' instead.
EOF
        exit 1
    fi
fi

# ── 4. Recreate ─────────────────────────────────────────────────────
echo "==> Recreating containers (the backend runs migrations on start)"
docker compose up -d --wait --wait-timeout "${TIMEOUT:-300}"

# ── 5. Check ────────────────────────────────────────────────────────
if [[ "$publishes_port" == "true" ]]; then
    ./scripts/wait-ready.sh
fi
echo "==> Running the doctor"
docker compose exec -T backend python -m app.cli doctor

echo
echo "Upgrade complete: $(docker compose exec -T backend python -c \
    'from app.config import settings; print("FlowMiner", settings.APP_VERSION)' 2>/dev/null || echo 'version unknown')"
