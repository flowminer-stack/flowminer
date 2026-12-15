"""Helpers for the discovery and conformance audit tests (Track 1, fork A).

``call`` takes query params as a dict, so a param named ``method`` (the
conformance endpoint has one) does not collide with the HTTP verb argument
of ``AuditApi.raw``.
"""

from __future__ import annotations

import json
from collections import Counter

import pandas as pd

from tests.audit.analytics_support import API


class ServerError:
    """Stands in for the 500 a real server returns when the app raises.

    The ASGI test transport re-raises unhandled exceptions (for example a
    response-model validation error) instead of returning 500, so ``call``
    converts them, which keeps assertions on ``status_code`` uniform.
    """

    def __init__(self, exc: Exception):
        self.status_code = 500
        self.exc = exc
        self.text = f"{type(exc).__name__}: {exc}"
        self.content = self.text.encode()
        self.headers = {}

    def json(self):
        return {"detail": self.text}


async def call(audit, verb: str, path: str, params: dict | None = None, body=None):
    try:
        return await audit.client.request(
            verb, f"{API}{path}", params=params, json=body, headers=audit.headers,
        )
    except Exception as exc:  # noqa: BLE001 - mirror the server's 500
        return ServerError(exc)


async def get_json(audit, path: str, params: dict | None = None, expect: int = 200):
    r = await call(audit, "GET", path, params=params)
    assert r.status_code == expect, f"GET {path} {params} -> {r.status_code}: {r.text[:400]}"
    return r.json()


def pm4py_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Plain synthetic columns -> pm4py column names, sorted stably."""
    out = pd.DataFrame({
        "case:concept:name": df["case"].astype(str),
        "concept:name": df["activity"].astype(str),
        "time:timestamp": pd.to_datetime(df["timestamp"], utc=True, format="mixed"),
    })
    if "resource" in df.columns:
        out["org:resource"] = df["resource"]
    out["_o"] = range(len(out))
    out = out.sort_values(["case:concept:name", "time:timestamp", "_o"], kind="stable")
    return out.drop(columns="_o").reset_index(drop=True)


def edge_label_map(discovery: dict) -> dict[str, str]:
    """Node id -> label from a /mining/discover response."""
    return {n["id"]: n["label"] for n in discovery["nodes"]}


def discovered_dfg(discovery: dict) -> Counter:
    labels = edge_label_map(discovery)
    return Counter({(labels[e["source"]], labels[e["target"]]): e["frequency"] for e in discovery["edges"]})


def petri_net_json(transitions: list[tuple[str, str | None]], arcs: list[tuple[str, str]],
                   places: list[str], im: list[str], fm: list[str]) -> str:
    """Serialise a Petri net in the reference_model query format."""
    return json.dumps({
        "transitions": [{"name": n, "label": lab} for n, lab in transitions],
        "places": [{"name": p} for p in places],
        "arcs": [{"source": s, "target": t} for s, t in arcs],
        "initial_marking": im,
        "final_marking": fm,
    })


def sequence_net(acts: list[str]) -> str:
    """A strict sequence net that accepts exactly one trace: acts in order."""
    places = [f"p{i}" for i in range(len(acts) + 1)]
    transitions = [(f"t{i}", a) for i, a in enumerate(acts)]
    arcs = []
    for i in range(len(acts)):
        arcs.append((f"p{i}", f"t{i}"))
        arcs.append((f"t{i}", f"p{i + 1}"))
    return petri_net_json(transitions, arcs, places, [places[0]], [places[-1]])
