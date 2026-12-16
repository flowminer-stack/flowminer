# syntax=docker/dockerfile:1.6
#
# FlowMiner frontend image.
#
# Multi-stage:
#   * Stage 1 (builder) installs npm deps with `npm ci` (which
#     respects package-lock.json exactly — unlike `npm install`
#     which can pick up newer patch versions) and runs the Vite
#     build.
#   * Stage 2 (runtime) copies the static bundle into nginx.
#
# Base images are pinned by patch tag and digest, so rebuilds are reproducible.
# Dependabot (.github/dependabot.yml) proposes new digests.

# ─── Stage 1: builder ──────────────────────────────────────────────
FROM node:24.24.0-alpine@sha256:15a7b52d570fc0d3f2a7700d7d7cbaefb5817d388bc0c93a895678c402e965a8 AS builder

WORKDIR /app

# Copy only the manifest + lock first so the npm-ci layer caches
# independently of source edits.
COPY package.json package-lock.json ./

# npm ci is the reproducible installer — it refuses to run if
# package-lock.json is out of sync with package.json, and it
# never writes back to the lock. This is what you want in CI
# and image builds.
RUN npm ci --no-audit --no-fund --prefer-offline

COPY . .

# Image version — release.yml passes --build-arg VERSION=<tag>. Vite
# inlines VITE_-prefixed env vars at build time, so the SPA can show
# the running release (import.meta.env.VITE_APP_VERSION). Defaults to
# "dev" for source builds that don't pass the arg.
ARG VERSION=dev
ENV VITE_APP_VERSION=${VERSION}
RUN npm run build


# ─── Stage 2: runtime ──────────────────────────────────────────────
# nginx-unprivileged runs as uid 101 and listens on 8080, so the container
# needs no root and no extra capabilities (X-037). nginx.conf uses
# `server ... resolve` in an upstream block, which open-source nginx has
# only since 1.27.3; this image is 1.28.
FROM nginxinc/nginx-unprivileged:1.28.2-alpine@sha256:7377697a821c131a924a7105fafbe7414db4e9fcc77a6f08f776f33f141ec3f8 AS runtime

# Replaces the image's own default.conf with ours. nginx keeps its pid and
# temp files under /tmp, which is the only place it writes, so the compose
# file can run this container with a read-only root filesystem.
COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 8080

# Healthcheck: the static bundle is served from / — a 200 means
# nginx is up and has access to the html directory.
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget --quiet --tries=1 --spider http://127.0.0.1:8080/ || exit 1

CMD ["nginx", "-g", "daemon off;"]
