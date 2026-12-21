.PHONY: init-env dev prod setup migrate seed clean test test-quick test-backend test-frontend localhost wait up upgrade backup restore-test doctor

# First-run helper: generate .env with strong secrets and the compose
# settings plain `docker compose` commands need. `proxy=1` is for hosts
# where a reverse proxy serves the UI (no host port is published).
init-env:
	./scripts/init-env.sh $(if $(force),--force,) $(if $(proxy),--behind-proxy,)

# Dev: full stack with hot-reload bind mounts. Foregrounded so logs
# are visible. The legacy `make dev` target that backgrounded uvicorn
# / vite / celery with `&` was removed — those processes were reaped
# the moment make exited, so the target had been quietly broken.
dev:
	docker compose -f docker-compose.yml -f docker-compose.build.yml -f docker-compose.dev.yml up --build

# Localhost — direct self-host without a reverse proxy. Publishes
# the SPA on host port 3000 (or $$FLOWMINER_FRONTEND_PORT). Don't
# use this on Dokploy / Traefik / production hosts where another
# stack already owns port 3000.
localhost:
	docker compose -f docker-compose.yml -f docker-compose.localhost.yml up -d

# Block until /health/ready returns 200 — eg. after `make localhost`
# so a new operator doesn't have to keep poking `docker compose ps`.
wait:
	./scripts/wait-ready.sh

# One-shot: start the stack on localhost AND wait for it to be ready.
up: localhost wait

# Upgrade in place: back up, pull the images docker-compose.yml names
# (build=1 builds them from this checkout instead), recreate the
# containers, wait until healthy, run the doctor. backup=0 skips the
# backup. See README.md, "Upgrading".
upgrade:
	./scripts/upgrade.sh $(if $(build),--build,) $(if $(filter 0 no false,$(backup)),--no-backup,)

# Build from this checkout and start without a host port, for hosts
# where a reverse proxy serves the UI. (docker-compose.yml has no
# "production" profile; the base file alone is the proxied setup.)
# docker-compose.build.yml tags the images :local (or $$FLOWMINER_VERSION),
# so the build doesn't overwrite a release image pulled on this host.
prod:
	docker compose -f docker-compose.yml -f docker-compose.build.yml up --build -d

# Local (non-Docker) setup. Installs the same pinned, hash-checked
# packages as the backend image plus the test-only ones (requirements.lock
# and requirements-dev.lock target Linux and Python 3.11; on other systems
# use `make dev`), builds the Rust extension the backend needs (rustup
# toolchain required), and the frontend packages from package-lock.json.
setup:
	cd backend && pip install --require-hashes --no-deps -r requirements.lock -r requirements-dev.lock && pip check
	cd backend/rust_accel && rm -rf target/wheels && maturin build --release --locked --interpreter python \
		&& pip install --no-deps --force-reinstall target/wheels/*.whl
	cd frontend && npm ci

# Database
migrate:
	cd backend && alembic upgrade head

migrate-create:
	cd backend && alembic revision --autogenerate -m "$(msg)"

# Seed templates
seed:
	curl -X POST http://localhost:8000/api/v1/templates/seed -H "Authorization: Bearer $(token)"

# ── Backups & DR ─────────────────────────────────────────────────────
# backup        pg_dump (custom format, pg_restore-able) + tar of the
#                 uploads volume into ./backups. Stack must be running.
#                 NOTE: does NOT capture FLOWMINER_ENCRYPTION_KEY (only its fingerprint); store
#                 that (and .env) separately; see docs/BACKUP.md.
# restore-test  verify the newest dump restores into a throwaway PG 16 and
#                 that its uploads archive holds every event-log file.
backup:
	./scripts/backup.sh

restore-test:
	./scripts/restore-test.sh

# Preflight / health check — validate config, secrets, DB, Redis, storage,
# and migration state. Runs inside the backend container so it sees the
# real runtime env. Then lists containers that restarted or were killed
# for memory (scripts/container-health.sh). Exits non-zero if anything
# is broken.
doctor:
	docker compose run --rm backend python -m app.cli doctor
	./scripts/container-health.sh

# Clean
clean:
	docker compose down -v
	rm -rf frontend/node_modules frontend/dist
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

# Test — regression gate. `make test` runs backend pytest + frontend
# typecheck + build (see scripts/run-tests.sh). Run it after making changes.
test:
	./scripts/run-tests.sh

# Faster inner loop: skip the vite build, keep backend tests + tsc.
test-quick:
	./scripts/run-tests.sh --quick

# Granular targets. test-backend prefers the backend venv interpreter, falling
# back to python3, so it works whether or not a venv is set up.
test-backend:
	cd backend && PY=$$([ -x venv/bin/python ] && echo venv/bin/python || command -v python3 || echo python); $$PY -m pytest tests/ -q -W ignore

# `npm test` is wired to `tsc --noEmit` (type regressions). A unit-test runner
# (vitest) needs a network install; tsc + the vite build are the offline gate.
test-frontend:
	cd frontend && npm test

# ── Backend dependency lock ──────────────────────────────────────────
# backend/requirements.txt names the direct dependencies with loose ranges.
# backend/requirements.lock pins every package to one version with hashes,
# and the Dockerfile installs only from it. backend/requirements-dev.txt adds
# the test-only packages (pm4py, the parity oracle), constrained to the prod
# pins, and locks to backend/requirements-dev.lock; CI and `make setup`
# install both locks. Needs uv (https://docs.astral.sh/uv/).
#
#   make lock-backend                  re-resolve both locks after editing a
#                                      requirements file; pins that still
#                                      satisfy it don't move
#   make lock-backend upgrade=1        move every package to its newest allowed version
#   make lock-backend package=fastapi  move one package
#   make lock-check                    fail if a lock is stale, or if arm64
#                                      would resolve differently from amd64
#
# The lock targets Python 3.11.18 on manylinux, the same as the base image in
# backend/Dockerfile. Bump LOCK_PYTHON together with that image. maturin (the
# build tool for backend/rust_accel) is fed in on stdin so it is locked too.
LOCK_PYTHON ?= 3.11.18
LOCK_FLAGS = --python-version $(LOCK_PYTHON) --generate-hashes --quiet \
	--custom-compile-command "make lock-backend"

.PHONY: lock-backend lock-check
lock-backend:
	cd backend && printf 'maturin\n' | uv pip compile requirements.txt - $(LOCK_FLAGS) \
		--python-platform x86_64-manylinux_2_28 \
		$(if $(upgrade),--upgrade,) $(if $(package),--upgrade-package $(package),) \
		-o requirements.lock
	cd backend && uv pip compile requirements-dev.txt $(LOCK_FLAGS) \
		--python-platform x86_64-manylinux_2_28 \
		$(if $(upgrade),--upgrade,) $(if $(package),--upgrade-package $(package),) \
		-o requirements-dev.lock

lock-check:
	@tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
	cd backend; \
	for plat in x86_64-manylinux_2_28 aarch64-manylinux_2_28; do \
		cp requirements.lock "$$tmp/$$plat.lock"; \
		printf 'maturin\n' | uv pip compile requirements.txt - $(LOCK_FLAGS) \
			--python-platform $$plat -o "$$tmp/$$plat.lock" || exit 1; \
		if ! diff -u requirements.lock "$$tmp/$$plat.lock"; then \
			echo "requirements.lock is out of date for $$plat. Run 'make lock-backend' and commit it."; \
			exit 1; \
		fi; \
		cp requirements-dev.lock "$$tmp/$$plat-dev.lock"; \
		uv pip compile requirements-dev.txt $(LOCK_FLAGS) \
			--python-platform $$plat -o "$$tmp/$$plat-dev.lock" || exit 1; \
		if ! diff -u requirements-dev.lock "$$tmp/$$plat-dev.lock"; then \
			echo "requirements-dev.lock is out of date for $$plat. Run 'make lock-backend' and commit it."; \
			exit 1; \
		fi; \
	done; \
	echo "requirements.lock and requirements-dev.lock are up to date for amd64 and arm64."
