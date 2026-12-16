"""Platform hardening (wave 3): queues, base images, compose, disk full, memory trace.

Findings S-003, S-020, S-022, S-024, X-037 and X-038. The compose and Docker
checks read the files in the repository, so a later edit that drops a pin, a
queue or a hardening option fails here.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]


def _compose() -> dict:
    return yaml.safe_load((REPO / "docker-compose.yml").read_text())


# ─── S-020: queues ───────────────────────────────────────────────────────────


def test_uploads_and_stats_use_the_interactive_queue():
    from app.workers.celery_app import celery_app

    routes = celery_app.conf.task_routes
    for name in ("process_uploaded_file", "compute_event_log_stats"):
        assert routes[f"app.workers.tasks.{name}"]["queue"] == "interactive"


def test_the_alignment_job_uses_the_heavy_queue():
    from app.workers.celery_app import celery_app
    from app.workers.conformance_tasks import TASK_NAME

    assert celery_app.conf.task_routes[TASK_NAME]["queue"] == "heavy"
    queue = celery_app.amqp.router.route({}, TASK_NAME)["queue"].name
    assert queue == "heavy"


def test_everything_else_stays_on_the_default_queue():
    from app.workers.celery_app import celery_app

    router = celery_app.amqp.router
    for entry in celery_app.conf.beat_schedule.values():
        assert router.route({}, entry["task"])["queue"].name == "celery", entry["task"]
    for task in ("sync_connector", "send_scheduled_report", "evaluate_alerts"):
        assert router.route({}, f"app.workers.tasks.{task}")["queue"].name == "celery"


def test_every_beat_entry_expires():
    from app.workers.celery_app import celery_app

    for name, entry in celery_app.conf.beat_schedule.items():
        assert entry["options"]["expires"] > 0, name


def _queues_read_by(command: str) -> set[str]:
    match = re.search(r"--queues=(\S+)", command)
    return set(match.group(1).split(",")) if match else {"celery"}


def test_compose_runs_a_worker_for_every_queue():
    from app.workers.celery_app import QUEUE_DEFAULT, QUEUE_HEAVY, QUEUE_INTERACTIVE

    services = _compose()["services"]
    read: dict[str, list[str]] = {}
    for name, svc in services.items():
        command = svc.get("command")
        if isinstance(command, str) and "celery" in command and " worker " in command:
            for queue in _queues_read_by(command):
                read.setdefault(queue, []).append(name)
    assert set(read) == {QUEUE_INTERACTIVE, QUEUE_DEFAULT, QUEUE_HEAVY}
    # One worker per queue: that is what keeps a long job from blocking the rest.
    assert all(len(names) == 1 for names in read.values()), read


def test_helm_runs_a_worker_for_every_queue():
    values = yaml.safe_load((REPO / "deploy/helm/flowminer/values.yaml").read_text())
    queues = {w["queues"] for w in values["workers"].values()}
    assert queues == {"interactive", "celery", "heavy"}
    template = (REPO / "deploy/helm/flowminer/templates/worker-deployment.yaml").read_text()
    assert '"--queues=' in template or "--queues=" in template


# ─── X-037: compose hardening ────────────────────────────────────────────────


def test_every_compose_service_is_hardened():
    for name, svc in _compose()["services"].items():
        assert svc.get("cap_drop") == ["ALL"], f"{name}: cap_drop"
        assert "no-new-privileges:true" in svc.get("security_opt", []), f"{name}: no-new-privileges"
        assert svc.get("read_only") is True, f"{name}: read_only"
        assert int(svc.get("pids_limit", 0)) > 0, f"{name}: pids_limit"
        assert svc.get("mem_limit"), f"{name}: mem_limit"
        assert "privileged" not in svc, name


def test_only_db_and_redis_add_capabilities_back():
    added = {n: s["cap_add"] for n, s in _compose()["services"].items() if s.get("cap_add")}
    assert set(added) == {"db", "redis"}
    allowed = {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"}
    for name, caps in added.items():
        assert set(caps) <= allowed, (name, caps)


def test_frontend_listens_on_the_same_unprivileged_port_everywhere():
    nginx = (REPO / "frontend/nginx.conf").read_text()
    assert re.search(r"^\s*listen 8080;", nginx, re.M)
    assert not re.search(r"^\s*listen 80;", nginx, re.M)
    dockerfile = (REPO / "frontend/Dockerfile").read_text()
    assert "nginxinc/nginx-unprivileged" in dockerfile
    assert "EXPOSE 8080" in dockerfile and "127.0.0.1:8080" in dockerfile
    frontend = _compose()["services"]["frontend"]
    assert frontend["expose"] == ["8080"]
    assert "127.0.0.1:8080" in frontend["healthcheck"]["test"][1]
    for override in ("docker-compose.localhost.yml", "deploy/demo/docker-compose.demo.yml"):
        ports = yaml.safe_load((REPO / override).read_text())["services"]["frontend"]["ports"]
        assert all(p.endswith(":8080") for p in ports), (override, ports)


def test_nginx_keeps_its_security_headers_and_cache_rules():
    nginx = (REPO / "frontend/nginx.conf").read_text()
    for header in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options",
                   "Referrer-Policy", "Permissions-Policy"):
        assert header in nginx
    assert "gzip on;" in nginx
    assert "max-age=31536000, immutable" in nginx


def test_local_builds_get_their_own_tag():
    build = yaml.safe_load((REPO / "docker-compose.build.yml").read_text())["services"]
    base = _compose()["services"]
    # Only backend and frontend build. The workers and beat run the backend
    # image, so one build serves all of them (five at once crashed Docker).
    assert {n for n, s in base.items() if "build" in s} == {"backend", "frontend"}
    for name in build:
        assert build[name]["image"].endswith(":${FLOWMINER_VERSION:-local}")
        # The base file still names the release tag, so pull and up run releases.
        assert base[name]["image"].endswith(":${FLOWMINER_VERSION:-v0.3.0}")
    assert set(build) == {n for n, s in base.items() if s.get("image", "").startswith("ghcr.io/")}


# ─── S-003 / X-038: base images ──────────────────────────────────────────────


def test_every_base_image_is_pinned_by_digest():
    froms = []
    for rel in ("backend/Dockerfile", "frontend/Dockerfile"):
        for line in (REPO / rel).read_text().splitlines():
            if line.startswith("FROM "):
                froms.append(line.split()[1])
    images = [svc["image"] for svc in _compose()["services"].values() if not svc["image"].startswith("ghcr.io/")]
    assert froms and images
    for ref in [*froms, *images]:
        assert re.search(r"@sha256:[0-9a-f]{64}$", ref), f"{ref} is not pinned by digest"
        assert not re.search(r":(latest|\d+)(-|@|$)", ref.split("@")[0]), f"{ref}: tag is too loose"


def test_base_images_are_supported_releases():
    backend = (REPO / "backend/Dockerfile").read_text()
    frontend = (REPO / "frontend/Dockerfile").read_text()
    assert "python:3.11.18-slim-bookworm" in backend
    node = re.search(r"FROM node:(\d+)\.", frontend)
    assert node and int(node.group(1)) >= 22  # Node 20 reached end of life in April 2026
    assert "node:20" not in frontend and "nginx:1.27" not in frontend


def test_the_lock_python_matches_the_image():
    makefile = (REPO / "Makefile").read_text()
    lock_python = re.search(r"^LOCK_PYTHON \?= (\S+)", makefile, re.M).group(1)
    assert f"python:{lock_python}-slim-bookworm" in (REPO / "backend/Dockerfile").read_text()


def test_dependabot_covers_docker_pip_npm_and_actions():
    config = yaml.safe_load((REPO / ".github/dependabot.yml").read_text())
    seen = {(u["package-ecosystem"], u["directory"]) for u in config["updates"]}
    assert ("docker", "/backend") in seen
    assert ("docker", "/frontend") in seen
    assert ("pip", "/backend") in seen
    assert ("npm", "/frontend") in seen
    assert ("github-actions", "/") in seen


# ─── S-011 / S-024: defaults ─────────────────────────────────────────────────


def test_the_default_is_two_api_processes():
    backend = _compose()["services"]["backend"]
    assert backend["environment"]["WEB_CONCURRENCY"] == "${WEB_CONCURRENCY:-2}"
    values = yaml.safe_load((REPO / "deploy/helm/flowminer/values.yaml").read_text())
    assert values["webConcurrency"] == 2
    assert "WEB_CONCURRENCY=2" in (REPO / ".env.example").read_text()


def test_compose_gives_the_backend_headroom_and_documents_the_kill():
    backend = _compose()["services"]["backend"]
    assert backend["mem_limit"] == "4g"  # one process peaked at 1.6 GiB; two keep two caches
    assert (REPO / "docs/ops/memory.md").exists()
    assert (REPO / "scripts/container-health.sh").exists()
