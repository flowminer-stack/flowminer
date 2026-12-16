"""Services that chown an existing data volume need the capabilities to read it.

With ``cap_drop: [ALL]``, root in a container can't enter a directory it
doesn't own. Redis and Postgres entrypoints walk their data volume as root
to fix ownership. On an upgraded install that volume already holds 0700
directories owned by the service user, so without DAC_OVERRIDE and FOWNER
the entrypoint fails and the service never starts. A fresh volume hides
this, so only an upgrade test caught it.
"""
from pathlib import Path

import yaml

COMPOSE = Path(__file__).resolve().parents[2] / "docker-compose.yml"


def test_db_and_redis_can_walk_an_existing_volume():
    services = yaml.safe_load(COMPOSE.read_text())["services"]
    for name in ("db", "redis"):
        caps = set(services[name].get("cap_add") or [])
        assert {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"} <= caps, (name, caps)
