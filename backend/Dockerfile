# syntax=docker/dockerfile:1.6
#
# FlowMiner backend image.
#
# Multi-stage build:
#   * Stage 1 (builder) installs all build-time system packages +
#     Python dependencies into a venv at /opt/venv.
#   * Stage 2 (runtime) copies the venv into a slim image with only
#     the *runtime* system packages (libpq, graphviz), and runs as a
#     non-root user.
#
# Only requirements.lock is installed. requirements-dev.lock (pm4py, the
# test oracle) never goes into the image.
#
# Both stages pin the base image to a patch tag AND its digest, so a
# rebuild months from now gets the same bytes. The tag says which
# release the digest is. Dependabot (.github/dependabot.yml) proposes
# new digests, and Makefile's LOCK_PYTHON follows the Python version.

# ─── Stage 1: builder ──────────────────────────────────────────────
FROM python:3.11.18-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Build-time system deps for compiling native Python wheels that have no
# prebuilt wheel for this platform, and the Rust acceleration module.
# curl is needed for the Rust toolchain installer.
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        gcc \
        g++ \
        libpq-dev \
        curl \
    && rm -rf /var/lib/apt/lists/*

# Install Rust toolchain (needed to compile flowminer-accel via maturin).
# Pinned to the release that built the image the end-to-end tests passed on;
# a floating "stable" would change the compiler under every rebuild.
ARG RUST_VERSION=1.100.1
RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain ${RUST_VERSION} --profile minimal
ENV PATH="/root/.cargo/bin:$PATH"

# Isolate the Python environment in /opt/venv so it's easy to
# COPY --from=builder in the next stage and so the runtime image
# doesn't carry pip itself.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /app
# Install exactly what requirements.lock pins, checked against its hashes.
# The lock lists every transitive dependency, so --no-deps stops pip from
# resolving anything on its own, and `pip check` fails the build if the lock
# ever misses a dependency. Nothing arrives at whatever version PyPI has
# today. requirements.txt only feeds `make lock-backend`.
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes --no-deps -r requirements.lock \
    && pip check

# Build and install the Rust extension. The backend doesn't start without it:
# process discovery, conformance, OCEL and the other mining algorithms run in
# it. maturin comes from the lock; --locked makes cargo use
# rust_accel/Cargo.lock as is.
COPY rust_accel/ ./rust_accel/
RUN cd rust_accel \
    && maturin build --release --locked --interpreter python \
    && pip install --no-cache-dir --no-deps target/wheels/*.whl \
    && cd .. \
    && rm -rf rust_accel/target


# ─── Stage 2: runtime ──────────────────────────────────────────────
FROM python:3.11.18-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS runtime

# Image version — threaded from the build context (release.yml passes
# --build-arg VERSION=<tag>). Surfaced as FLOWMINER_VERSION so the app
# config (app/config.py → APP_VERSION) reports the real release on
# /health instead of a hardcoded constant. Defaults to "dev" for
# source/compose builds that don't pass the arg.
ARG VERSION=dev
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PORT=8000 \
    FLOWMINER_VERSION=${VERSION}

# Runtime-only system packages. libpq5 is the client library
# psycopg2-binary links against. graphviz ships the `dot` binary the MCP
# server uses for get_dfg(format="png") (app/mcp/render.py). procps ships pgrep which
# the worker/beat compose healthchecks shell out to — without it,
# the slim Python image misses pgrep entirely and the healthcheck
# exits 127, which Docker reports as "unhealthy" even though the
# celery process is running fine.
#
# postgresql-client-16 ships pg_dump / pg_restore for the nightly
# backup_database Celery task. It MUST match the Postgres *server*
# major (16) — Debian bookworm's stock postgresql-client is 15, and
# a v15 pg_dump aborts against a v16 server ("server version
# mismatch"). So we add the official PGDG apt repo to pull the 16
# client, then purge the repo-fetch tools to keep the runtime lean.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq5 \
        graphviz \
        procps \
        ca-certificates \
        curl \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
        -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] http://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
    && apt-get purge -y --auto-remove curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 1000 flowminer \
    && useradd --system --gid flowminer --uid 1000 \
        --create-home --home-dir /home/flowminer \
        --shell /usr/sbin/nologin flowminer \
    && mkdir -p /data/uploads /data/backups \
    && chown -R flowminer:flowminer /data/uploads /data/backups

# Copy the installed venv from the builder stage.
COPY --from=builder /opt/venv /opt/venv

WORKDIR /app

# Copy application code LAST so edits to source don't bust the
# (large) dependency layer above.
COPY --chown=flowminer:flowminer . /app

# Bake the sample event logs into the image so the demo seeder can
# find them at /app/docs/examples without any runtime bind mount.
# The `examples` context is a named additional_context declared in
# docker-compose.yml (backend/worker/beat services) and points at
# the repo-root `docs/examples/` folder. Because the Dockerfile
# references it via COPY --from=examples, builds that go through
# `docker compose build` work out of the box; direct
# `docker build backend/` builds MUST pass
#   --build-context examples=./docs/examples
# or the COPY will fail with "invalid reference".
COPY --from=examples --chown=flowminer:flowminer . /app/docs/examples

# Drop privileges before the process starts. The audit caught
# the previous Dockerfile running as root — fixing it here.
USER flowminer

EXPOSE 8000

# Simple HTTP healthcheck hitting the app's /health endpoint.
# Uses Python stdlib (no curl/wget pulled in) to keep the runtime
# image small.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request, sys; \
sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).status == 200 else 1)" \
    || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
