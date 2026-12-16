"""Install and upgrade scripts (stability audit S-006, S-008; security X-034).

These run the real shell scripts from scripts/ against a throwaway copy of
the repo layout, so they need bash and openssl. They skip where the repo
root isn't next to the backend (for example inside the backend image).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"

pytestmark = pytest.mark.skipif(
    not (SCRIPTS / "init-env.sh").exists() or shutil.which("bash") is None or shutil.which("openssl") is None,
    reason="needs the repo's scripts/ folder, bash and openssl",
)


def _fake_repo(tmp_path: Path, name: str = "My FlowMiner") -> Path:
    root = tmp_path / name
    (root / "scripts").mkdir(parents=True)
    for script in ("init-env.sh", "wait-ready.sh"):
        shutil.copy2(SCRIPTS / script, root / "scripts" / script)
    shutil.copy2(REPO / ".env.example", root / ".env.example")
    return root


def _env_lines(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in (root / ".env").read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            out[key] = value
    return out


def _run(root: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    full_env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "FLOWMINER_"))}
    full_env.update(env or {})
    return subprocess.run(
        ["bash", *args], cwd=root, env=full_env, capture_output=True, text=True, timeout=60
    )


def test_init_env_writes_production_and_the_localhost_compose_files(tmp_path):
    root = _fake_repo(tmp_path)
    result = _run(root, "scripts/init-env.sh")
    assert result.returncode == 0, result.stderr

    env = _env_lines(root)
    assert env["ENV"] == "production"
    # Plain `docker compose pull && docker compose up -d` must keep the port.
    assert env["COMPOSE_FILE"] == "docker-compose.yml:docker-compose.localhost.yml"
    assert env["COMPOSE_PATH_SEPARATOR"] == ":"
    # Folder "My FlowMiner" -> the name compose derives from it.
    assert env["COMPOSE_PROJECT_NAME"] == "myflowminer"
    for secret in ("SECRET_KEY", "POSTGRES_PASSWORD", "REDIS_PASSWORD", "FLOWMINER_ENCRYPTION_KEY"):
        assert len(env[secret]) >= 32, secret
    assert oct((root / ".env").stat().st_mode & 0o777) == "0o600"


def test_init_env_behind_proxy_publishes_no_port(tmp_path):
    root = _fake_repo(tmp_path)
    result = _run(root, "scripts/init-env.sh", "--behind-proxy")
    assert result.returncode == 0, result.stderr
    assert _env_lines(root)["COMPOSE_FILE"] == "docker-compose.yml"


def test_wait_ready_polls_the_port_from_env_file(tmp_path):
    root = _fake_repo(tmp_path)
    assert _run(root, "scripts/init-env.sh").returncode == 0
    env_path = root / ".env"
    env_path.write_text(env_path.read_text().replace("FLOWMINER_FRONTEND_PORT=3000", "FLOWMINER_FRONTEND_PORT=39517"))

    # Nothing listens there, so one attempt and a timeout. The URL it polled
    # is the point: before S-008 it was always :3000.
    result = _run(root, "scripts/wait-ready.sh", env={"TIMEOUT": "0"})
    assert result.returncode == 1
    assert "http://localhost:39517/health/ready" in result.stdout

    # A value exported in the shell still wins, as it does for compose.
    result = _run(root, "scripts/wait-ready.sh", env={"TIMEOUT": "0", "FLOWMINER_FRONTEND_PORT": "39518"})
    assert "http://localhost:39518/health/ready" in result.stdout
