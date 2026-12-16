"""Agent mining — classify resources as human/bot/system and analyze the handoff network.

A resource is scored on three signals:

- a bot-like name: a word such as "bot", "rpa", "svc" or "daemon" in it
  (2 points). Words that also name human teams ("service", "automation",
  "scheduler", "agent") don't count (A-510);
- speed: a median gap to the next event under 10 s over at least 5 events
  (2 points);
- consistency: gaps that vary by less than 30 % of the median over at least
  5 events (1 point).

3 points or more is "bot", 2 is "likely_bot", less is "human". The gap is
measured from an event to the next event in the same case, so it includes
waiting. A case's last event has no gap and is left out, so someone who
only does closing steps isn't fast by default (A-509).
"""

import logging
import re

import numpy as np
import pandas as pd

from app.services.ingestion import ACTIVITY_COL, CASE_COL, RESOURCE_COL, TIMESTAMP_COL

logger = logging.getLogger(__name__)


# Whole words (split on anything that isn't a letter or digit), so
# "invoice_bot" and "RPA-01" match but "Customer Service" and "Cronin" don't.
_BOT_WORDS = {"bot", "bots", "robot", "rpa", "svc", "daemon", "cron", "script", "system"}
_MIN_MEASURED = 5

METHOD = (
    "Bot: 3+ points, likely bot: 2. A bot-like name (bot, rpa, svc, daemon, cron, "
    "script, system) scores 2, a median gap to the next event under 10 s scores 2, "
    "and very even gaps score 1. Gaps include waiting, and a case's last event has "
    "no gap. Speed and evenness need 5 measured events."
)


def _name_looks_like_bot(name: str) -> bool:
    if not name:
        return False
    words = re.split(r"[^a-z0-9]+", str(name).lower())
    return any(w in _BOT_WORDS for w in words)


def _gaps(df: pd.DataFrame) -> pd.Series:
    """Seconds from each event to the next one in its case, NaN for the last
    event. Indexed like ``df``; ``df`` is not modified."""
    from app.services.transition_cache import get_transitions

    _t = get_transitions(df)
    if _t is not None:
        gaps = _t.duration_secs.astype(np.float64, copy=True)
        gaps[_t.is_last] = np.nan
        return pd.Series(np.clip(gaps, 0, None), index=df.index)
    order = df.sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
    nxt = order.groupby(CASE_COL)[TIMESTAMP_COL].shift(-1)
    gaps = (nxt - order[TIMESTAMP_COL]).dt.total_seconds().clip(lower=0)
    return gaps.reindex(df.index)


def analyze_agents(df: pd.DataFrame) -> dict:
    """Classify resources and surface agent-oriented insights.

    Returns:
        dict with 'resources', 'handoffs', 'automation_ratio', 'summary'
    """
    if RESOURCE_COL not in df.columns:
        return {
            "resources": [],
            "handoffs": [],
            "automation_ratio": 0.0,
            "summary": "No resource column available",
            "method": METHOD,
        }

    work = pd.DataFrame({
        "res": df[RESOURCE_COL],
        "act": df[ACTIVITY_COL],
        "case": df[CASE_COL],
        "gap": _gaps(df),
    })

    # ── Per-resource classification ───────────────────────────────────────
    stats = work.dropna(subset=["res"]).groupby("res").agg(
        events=("act", "size"),
        activities=("act", "nunique"),
        cases=("case", "nunique"),
        measured=("gap", "count"),
        median_gap=("gap", "median"),
        std_gap=("gap", "std"),
    )
    resources = []
    for name, row in stats.iterrows():
        measured = int(row["measured"])
        median = float(row["median_gap"]) if measured else None
        std = float(row["std_gap"]) if measured > 1 else (0.0 if measured else None)
        enough = measured >= _MIN_MEASURED
        name_hit = _name_looks_like_bot(name)
        speed_hit = enough and median < 10
        consistency_hit = enough and median > 0 and std < median * 0.3

        score = int(name_hit) * 2 + int(speed_hit) * 2 + int(consistency_hit) * 1
        if score >= 3:
            kind = "bot"
        elif score >= 2:
            kind = "likely_bot"
        else:
            kind = "human"

        resources.append({
            "resource": str(name),
            "kind": kind,
            "events": int(row["events"]),
            "unique_activities": int(row["activities"]),
            "measured_events": measured,
            "median_duration_sec": round(median, 2) if median is not None else None,
            "stddev_duration_sec": round(std, 2) if std is not None else None,
            "unique_cases": int(row["cases"]),
            "score": score,
        })

    # ── Handoffs: the next event in the case is done by someone else ─────
    kind_by_name = {r["resource"]: r["kind"] for r in resources}
    order = work.assign(ts=df[TIMESTAMP_COL]).sort_values(["case", "ts"], kind="stable")
    nxt = order.groupby("case")["res"].shift(-1)
    changed = order["res"].notna() & nxt.notna() & (order["res"] != nxt)
    from_kind = order.loc[changed, "res"].astype(str).map(kind_by_name).fillna("human")
    to_kind = nxt[changed].astype(str).map(kind_by_name).fillna("human")
    counts = (from_kind + "→" + to_kind).value_counts()
    handoffs = [{"transition": str(k), "count": int(v)} for k, v in counts.items()]

    # ── Overall automation ratio ──────────────────────────────────────────
    bot_events = sum(r["events"] for r in resources if r["kind"] in ("bot", "likely_bot"))
    human_events = sum(r["events"] for r in resources if r["kind"] == "human")
    total = bot_events + human_events
    automation_ratio = bot_events / total if total else 0.0

    bots = [r for r in resources if r["kind"] in ("bot", "likely_bot")]
    humans_only = [r for r in resources if r["kind"] == "human"]
    summary = (
        f"{len(bots)} automated resource(s) processed {bot_events:,} events "
        f"({automation_ratio*100:.1f}% of work). {len(humans_only)} human resource(s)."
    )

    resources.sort(key=lambda r: -r["events"])
    return {
        "resources": resources[:200],
        "handoffs": handoffs,
        "automation_ratio": round(automation_ratio, 3),
        "bot_events": bot_events,
        "human_events": human_events,
        "summary": summary,
        "method": METHOD,
    }
