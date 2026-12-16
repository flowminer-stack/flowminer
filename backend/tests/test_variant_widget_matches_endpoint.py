"""M-017: the dashboard's variant list and GET /mining/variants rank and
count variants the same way. The audit saw 35/25/21 cases in the widget and
35/24/22 from the endpoint on the sepsis log; wave 2 moved both onto
``ranked_variants``. This keeps them together."""

from __future__ import annotations

import pathlib
import shutil

from app.services.dashboard_metrics import compute_widget_data
from app.services.mining_engine import mining_engine

SEPSIS = pathlib.Path(__file__).resolve().parents[2] / "docs" / "examples" / "sepsis.csv"


def test_sepsis_variant_widget_matches_the_variants_endpoint(tmp_path):
    path = tmp_path / "sepsis.csv"  # a copy, so the parquet sidecar lands in tmp
    shutil.copy(SEPSIS, path)
    df = mining_engine.load_event_log(str(path), "case_id", "activity", "timestamp", "resource", None)

    widget = compute_widget_data(df, "variants", {"limit": 10})["items"]
    endpoint = mining_engine.run_variant_analysis(df)["variants"][:10]

    assert [i["count"] for i in widget] == [v["frequency"] for v in endpoint]
    assert [list(i["activities"]) for i in widget] == [list(v["activities"]) for v in endpoint]
    assert [i["count"] for i in widget[:3]] == [35, 24, 22]
