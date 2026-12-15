"""Period-over-period numbers that the Overview and KPI widgets show for the sample logs.

Runs ``compute_log_summary`` (the Overview's code) on each sample log in
docs/examples and prints the current and previous period, the change and the
health score. Run from backend/ with the backend venv:

    python ../docs/audits/2026-12-15/scripts/analytics/period_noise.py
"""

import json
import os
import sys

sys.path.insert(0, os.getcwd())  # run from backend/

from app.services.dashboard_metrics import compute_log_summary
from app.services.mining_engine import mining_engine

EX = "../docs/examples/"
LOGS = {
    "sepsis": dict(file_path=EX + "sepsis.csv", case_id_col="case_id", activity_col="activity",
                   timestamp_col="timestamp", resource_col="resource"),
    "hr1": dict(file_path=EX + "HR_Onboarding.1.csv", case_id_col="Employee_ID", activity_col="Activity",
                timestamp_col="Timestamp", cost_col="Activity_Cost"),
    "tpch": dict(file_path=EX + "tpch_order_to_cash.csv", case_id_col="case_id", activity_col="activity",
                 timestamp_col="timestamp", resource_col="resource"),
    "running_example": dict(file_path=EX + "running-example.csv", case_id_col="case:concept:name",
                            activity_col="Activity", timestamp_col="time:timestamp",
                            resource_col="Resource", cost_col="Costs"),
}
KEYS = ("cases", "period_days", "throughput_previous", "throughput_current", "throughput_change_pct",
        "median_cycle_time_previous_s", "median_cycle_time_current_s", "cycle_time_change_pct",
        "health_score")

for name, kw in LOGS.items():
    summary = compute_log_summary(mining_engine.load_event_log(**kw))
    print(json.dumps({"log": name, **{k: summary[k] for k in KEYS}}))
