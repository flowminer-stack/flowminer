"""
Access rules for reading dashboard data without a logged-in viewer.

Public share links and scheduled dashboard emails render widgets for people
who are not FlowMiner users. Both use these two helpers so they follow the
same rules:

- ``dashboard_may_read_log``: a widget may only read an event log from the
  dashboard's own project, or, for a cross-project dashboard, from a project
  the dashboard's creator can access.
- ``redact_for_public``: the project's privacy config is applied with the
  viewer role's rules, the most restricted role.
"""

from __future__ import annotations

import pandas as pd


def dashboard_may_read_log(dashboard, event_log, log_project, creator) -> bool:
    """True when a widget on ``dashboard`` may show data from ``event_log``.

    ``log_project`` is the log's project row and ``creator`` the dashboard's
    creator (only used for cross-project dashboards). Missing rows deny.
    """
    from app.api.deps import _user_can_access_project

    if event_log is None or log_project is None:
        return False
    if event_log.project_id != log_project.id:
        return False
    if dashboard.project_id is not None:
        return event_log.project_id == dashboard.project_id
    if creator is None or not creator.is_active:
        return False
    return _user_can_access_project(creator, log_project)


def redact_for_public(df: pd.DataFrame, privacy_config) -> pd.DataFrame:
    """Apply a project's privacy config the way it applies to the viewer role.

    Mirrors the redaction in ``_load_event_log_and_df`` with role = viewer.
    Returns ``df`` unchanged when the project has no privacy config.
    """
    if privacy_config is None:
        return df
    from app.services.anonymizer import anonymize_df

    pc = privacy_config
    sees_raw = bool(pc.viewer_sees_raw)
    if sees_raw and not (pc.anonymize_resources or pc.anonymize_case_ids or pc.masked_columns):
        return df
    return anonymize_df(
        df,
        anonymize_resources=bool(pc.anonymize_resources) or not sees_raw,
        anonymize_case_ids=bool(pc.anonymize_case_ids) or not sees_raw,
        masked_columns=pc.masked_columns or [],
    )
