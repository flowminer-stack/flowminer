"""GET /mining/process-tree and /mining/export-pnml.

The BPMN model view draws its diagram from the inductive-miner process tree.
These check the JSON shape against pm4py on the running example, the noise
parameter, sampling of large logs, and that another user's log is refused.
"""

from __future__ import annotations

import pytest

pm4py = pytest.importorskip("pm4py")

from tests.audit.analytics_discovery_helpers import pm4py_frame
from tests.audit.analytics_support import running_example_df


def _labels(node: dict) -> list[str]:
    if node["operator"] is None:
        return [node["label"]] if node["label"] is not None else []
    out: list[str] = []
    for c in node["children"]:
        out.extend(_labels(c))
    return out


def _to_pm4py_string(node: dict) -> str:
    ops = {"sequence": "->", "xor": "X", "parallel": "+", "loop": "*"}
    if node["operator"] is None:
        return f"'{node['label']}'" if node["label"] is not None else "tau"
    return f"{ops[node['operator']]}( " + ", ".join(_to_pm4py_string(c) for c in node["children"]) + " )"


@pytest.mark.asyncio
async def test_process_tree_matches_pm4py(audit):
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/process-tree/{log_id}", noise_threshold=0.2)
    expected = pm4py.discover_process_tree_inductive(pm4py_frame(running_example_df()), noise_threshold=0.2)
    assert body["algorithm"] == "inductive"
    assert body["noise_threshold"] == 0.2
    assert body["sampled_cases"] is None
    assert body["total_cases"] == 6
    assert _to_pm4py_string(body["tree"]) == str(expected)


@pytest.mark.asyncio
async def test_process_tree_without_noise_keeps_every_activity(audit):
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/process-tree/{log_id}", noise_threshold=0)
    acts = set(running_example_df()["activity"].astype(str))
    assert set(_labels(body["tree"])) == acts


@pytest.mark.asyncio
async def test_process_tree_rejects_bad_noise(audit):
    log_id = await audit.add_running_example()
    await audit.get(f"/mining/process-tree/{log_id}", expect=422, noise_threshold=1.5)


@pytest.mark.asyncio
async def test_process_tree_samples_large_logs(audit, monkeypatch):
    from app.services.mining import process_tree

    monkeypatch.setattr(process_tree, "MAX_CASES", 3)
    monkeypatch.setattr(process_tree.discover_tree, "__defaults__", (0.2, 3))
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/process-tree/{log_id}", noise_threshold=0.3)
    assert body["sampled_cases"] == 3
    assert body["total_cases"] == 6


@pytest.mark.asyncio
async def test_export_pnml_is_a_petri_net(audit):
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/export-pnml/{log_id}")
    assert "<pnml" in body["pnml"]
    for act in set(running_example_df()["activity"].astype(str)):
        assert act in body["pnml"]


@pytest.mark.asyncio
async def test_process_tree_refuses_another_users_log(audit, make_user, client):
    log_id = await audit.add_running_example()
    _other, token = await make_user()
    r = await client.get(
        f"/api/v1/mining/process-tree/{log_id}", headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code in (403, 404)
