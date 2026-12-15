"""Locust load profile for the mining API and dashboard widget data.

Each simulated user logs in once (or reuses STAB_TOKEN), then loops over the
calls a person makes when they open a process map, the analysis pages and a
"Process overview" dashboard. Half the users work on each log.

    STAB_ENV=/path/to/env.json locust -f scripts/stability/locustfile.py \\
        --host http://localhost:3100 --headless -u 25 -r 5 -t 3m \\
        --csv /tmp/run25

env.json is the file seed_stack.py writes (token, logs.sepsis, logs.bpic).
Set STAB_LOGS=sepsis or STAB_LOGS=bpic to pin every user to one log.
Requests are named by template ("GET /mining/bottlenecks/[log]") so the
stats group them per endpoint.
"""

from __future__ import annotations

import itertools
import json
import os
import random

from locust import HttpUser, between, task

ENV = json.load(open(os.environ["STAB_ENV"]))
TOKEN = os.environ.get("STAB_TOKEN") or ENV["token"]
LOGS = [n.strip() for n in os.environ.get("STAB_LOGS", "sepsis,bpic").split(",") if n.strip()]
_next_user = itertools.count()

WIDGETS = [
    ("kpi", {"metric": "total_cases"}),
    ("kpi", {"metric": "median_case_duration"}),
    ("kpi", {"metric": "throughput"}),
    ("kpi", {"metric": "rework_rate"}),
    ("trend", {"metric": "cases_completed", "bucket": "auto"}),
    ("case_duration_histogram", {"bins": 12}),
    ("process_map", {"max_nodes": 12, "max_edges": 20}),
    ("activity_frequency", {"limit": 8, "by": "events"}),
    ("variants", {"limit": 5}),
    ("bottlenecks", {"limit": 8}),
]


class Analyst(HttpUser):
    wait_time = between(1, 3)

    def on_start(self) -> None:
        self.client.headers["Authorization"] = f"Bearer {TOKEN}"
        name = LOGS[next(_next_user) % len(LOGS)]
        self.log_name = name
        self.log = ENV["logs"][name]

    def _get(self, path: str, label: str) -> None:
        self.client.get(f"/api/v1{path}", name=f"[{self.log_name}] GET {label}", timeout=300)

    @task(3)
    def process_map(self) -> None:
        self.client.post(
            "/api/v1/mining/discover",
            json={"event_log_id": self.log, "algorithm": "dfg"},
            name=f"[{self.log_name}] POST /mining/discover dfg",
            timeout=300,
        )
        self._get(f"/mining/statistics/{self.log}", "/mining/statistics/[log]")

    @task(2)
    def analyses(self) -> None:
        for path in ("variants", "bottlenecks", "rework", "performance-dfg"):
            self._get(f"/mining/{path}/{self.log}", f"/mining/{path}/[log]")

    @task(1)
    def insights(self) -> None:
        self._get(f"/mining/insights/{self.log}", "/mining/insights/[log]")

    @task(4)
    def dashboard(self) -> None:
        # The dashboard page fires all widget requests at once.
        for kind, params in WIDGETS:
            self.client.post(
                "/api/v1/dashboard-data/widget",
                json={"event_log_id": self.log, "kind": kind, "params": params},
                name=f"[{self.log_name}] POST widget {kind}",
                timeout=300,
            )

    @task(1)
    def filtered_dashboard(self) -> None:
        # A filter change makes every widget miss the cache. A random start
        # day inside the log's range gives a few hundred distinct filters.
        year = 2014 if self.log_name == "sepsis" else 2018
        start = f"{year}-{random.randint(1, 12):02d}-{random.randint(1, 28):02d}"
        filters = {"time_start": start}
        for kind, params in WIDGETS[:4]:
            self.client.post(
                "/api/v1/dashboard-data/widget",
                json={"event_log_id": self.log, "kind": kind, "params": params, "filters": filters},
                name=f"[{self.log_name}] POST widget {kind} (filtered)",
                timeout=300,
            )

    @task(1)
    def health(self) -> None:
        # Tells us whether heavy requests starve cheap ones.
        self.client.get("/health", name="GET /health", timeout=60)
