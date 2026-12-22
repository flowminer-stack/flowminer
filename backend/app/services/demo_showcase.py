"""Showcase content for the public demo.

``demo_seeder`` loads the example logs. This module fills the pages around
them: automations, alerts, the Inbox, initiatives, KPIs, dashboards,
governance, saved log versions and a scheduled report, all about the seeded
logs (farm payments, the running example, BPIC 2019 P2P, TPC-H order to cash and
the container logistics OCEL).

Every number comes from the logs. KPI and alert values are computed the way
their pages compute them, rule run history comes from running the rule's
condition and action against its log, and the trend lines are the metric
measured on the log as it stood at each date. Activity dates (when a task
was opened, when an alert fired) are set relative to the seeding time.

Runs on every boot in DEMO_MODE and only adds what is missing, keyed by name
per project (tasks by ``context.seed_key``). It never deletes or changes a
row that is already there. The first run reads every log once; later runs
read nothing.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Callable

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Alert, AlertCondition, EventLog, NotificationChannel, Project, User
from app.models.action_rule import ActionRule, ActionRuleExecution
from app.models.custom_kpi import CustomKPI
from app.models.dashboard import Dashboard
from app.models.governance import (
    Capability,
    GovernanceEntry,
    GovernanceStatus,
    GovernanceTransition,
    LogVersion,
)
from app.models.initiative import Initiative
from app.models.scheduled_report import ReportFormat, ReportFrequency, ScheduledReport
from app.models.task import Task
from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL

logger = logging.getLogger(__name__)

# Project names from demo_seeder.DEMO_PROJECTS.
RUNNING = "Demo · Running example"
FARM = "Demo · Farm payments (BPI Challenge 2018)"
TPCH = "Demo · TPC-H Order-to-Cash (multi-table join)"
BPIC = "Demo · SAP P2P (BPI Challenge 2019)"
OCEL = "Demo · Container logistics (OCEL)"

DAY = 86400.0


# ─── log access and metrics ─────────────────────────────────────────────


class _Logs:
    """The demo's projects and logs, with each log's frame loaded on first use."""

    def __init__(self, projects: dict[str, Project], logs: dict[str, EventLog]):
        self.projects = projects
        self.logs = logs
        self._frames: dict[str, pd.DataFrame] = {}

    def has(self, name: str) -> bool:
        log = self.logs.get(name)
        return log is not None and bool(log.file_path) and os.path.exists(log.file_path)

    def df(self, name: str) -> pd.DataFrame:
        if name not in self._frames:
            from app.services.mining_engine import mining_engine

            log = self.logs[name]
            self._frames[name] = mining_engine.load_event_log(
                file_path=log.file_path,
                case_id_col=log.case_id_column,
                activity_col=log.activity_column,
                timestamp_col=log.timestamp_column,
                resource_col=log.resource_column,
                cost_col=log.cost_column,
            )
        return self._frames[name]


def _naive(ts: pd.Series) -> pd.Series:
    return ts.dt.tz_convert(None) if getattr(ts.dt, "tz", None) is not None else ts


def _avg_days(df: pd.DataFrame) -> float:
    g = df.groupby(CASE_COL)[TIMESTAMP_COL]
    d = (g.max() - g.min()).dt.total_seconds()
    return float(d.mean()) / DAY if len(d) else 0.0


def _rework_pct(df: pd.DataFrame) -> float:
    from app.services.mining_engine import mining_engine

    return float(mining_engine.get_rework(df).get("overall_rework_rate", 0))


def _filter_count(df: pd.DataFrame, expr: str) -> float:
    from app.services.filter_engine import _evaluate_filter

    ids = {str(c) for c in df[CASE_COL].unique()}
    matched, _warnings = _evaluate_filter(expr, df, ids)
    return float(len(matched))


def _as_of_history(df: pd.DataFrame, fn: Callable[[pd.DataFrame], float], points: int = 8) -> list[dict]:
    """The metric over the cases finished by each of ``points`` dates. The last
    date is the log's last event, so the last value equals the metric on the
    whole log. Counting finished cases only keeps half-done cases from
    dragging the early durations down."""
    ts = df[TIMESTAMP_COL]
    case_end = df.groupby(CASE_COL)[TIMESTAMP_COL].transform("max")
    # Spread the dates over the middle 96% of events: a few stray early or
    # late timestamps (BPIC has both) would leave most points flat.
    first, last, end = ts.quantile(0.02), ts.quantile(0.98), ts.max()
    # Not before the first few percent of cases have finished: until then the
    # metric is measured on nothing. In a yearly process that is months.
    first = max(first, df.groupby(CASE_COL)[TIMESTAMP_COL].max().quantile(0.05))
    out = []
    for i in range(points):
        at = end if i == points - 1 else first + (last - first) * (i / (points - 2))
        part = df[case_end <= at]
        out.append({"at": _naive(pd.Series([at])).iloc[0].strftime("%Y-%m-%d"), "value": round(fn(part), 3)})
    return out


def _first_times(df: pd.DataFrame, activity: str) -> pd.Series:
    rows = df[df[ACTIVITY_COL] == activity]
    return _naive(rows.groupby(CASE_COL)[TIMESTAMP_COL].min())


def _monthly(values: pd.Series, when: pd.Series, min_cases: int, freq: str = "M") -> list[dict]:
    """Mean of ``values`` per period of ``when`` (both indexed by case)."""
    frame = pd.DataFrame({"v": values, "p": when.reindex(values.index).dt.to_period(freq)}).dropna()
    grouped = frame.groupby("p")["v"].agg(["mean", "size"])
    grouped = grouped[grouped["size"] >= min_cases]
    return [
        {"at": p.end_time.strftime("%Y-%m-%d"), "value": round(float(row["mean"]), 3)}
        for p, row in grouped.iterrows()
    ]


def _aborted_payment_pct(df: pd.DataFrame) -> float:
    aborted = df.loc[df[ACTIVITY_COL] == "Abort payment", CASE_COL].nunique()
    return 100.0 * aborted / max(1, df[CASE_COL].nunique())


def _decision_to_payment_days(df: pd.DataFrame) -> float:
    gap = _first_times(df, "Finish payment") - _first_times(df, "Decide")
    return float((gap.dt.total_seconds() / DAY).dropna().mean())


def _invoice_before_gr(df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Per purchase order item with both steps: invoice booked before goods
    receipt (0/100), and the month the invoice was booked."""
    inv = _first_times(df, "Record Invoice Receipt")
    gr = _first_times(df, "Record Goods Receipt")
    both = pd.concat([inv.rename("inv"), gr.rename("gr")], axis=1).dropna()
    return (both["inv"] < both["gr"]).astype(float) * 100, both["inv"]


def _late_shipments(df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    shipped = _first_times(df, "Shipped")
    committed = _first_times(df, "Committed")
    placed = _first_times(df, "Order Placed")
    both = pd.concat([shipped.rename("s"), committed.rename("c")], axis=1).dropna()
    return (both["s"] > both["c"]).astype(float) * 100, placed


# ─── seeding helpers ────────────────────────────────────────────────────


async def _existing_names(db: AsyncSession, model, project_id) -> set[str]:
    rows = await db.execute(select(model.name).where(model.project_id == project_id))
    return {r[0] for r in rows.all()}


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ─── automations ────────────────────────────────────────────────────────


def _rule_specs() -> list[dict]:
    return [
        {
            "project": FARM,
            "name": "Application reopened after payment",
            "description": "Opens an Inbox task when a paid application is reopened with a change.",
            "condition": {"metric": "current_activity", "operator": "eq", "value": "Change: initialize"},
            "action": {
                "type": "create_task",
                "params": {
                    "title": "Application reopened after payment",
                    "description": "Check what changed and whether the payment has to be corrected.",
                    "priority": "high",
                    "assignee": "Payments desk",
                },
            },
            "run": 2,
        },
        {
            "project": FARM,
            "name": "Eight or more repeated steps",
            "description": "Tags applications with eight or more repeated steps, mostly edits and new decisions, for review.",
            "condition": {"metric": "rework_count", "operator": "gte", "value": 8},
            "action": {"type": "tag_case", "params": {"tag": "heavy-rework", "color": "#d97706"}},
            "run": 8,
        },
        {
            "project": FARM,
            "name": "Objection filed",
            "description": "Posts to the legal team's webhook when a farmer objects to the decision.",
            "condition": {"metric": "current_activity", "operator": "eq", "value": "Objection: initialize"},
            "action": {
                "type": "notify_webhook",
                "params": {"url": "https://hooks.example.com/objections"},
            },
            "run": 0,
        },
        {
            "project": BPIC,
            "name": "Invoice waiting more than 30 days",
            "description": "Sends accounts payable an in-app task when an invoice has sat for 30 days with nothing after it.",
            "condition": {
                "metric": "time_on_activity",
                "operator": "gt",
                "value": 30 * 86400,
                "current_activity": "Record Invoice Receipt",
            },
            "action": {
                "type": "notify_in_app",
                "params": {
                    "title": "Invoice waiting more than 30 days",
                    "description": "Nothing has happened on this item since the invoice was booked. Check the goods receipt.",
                    "priority": "medium",
                },
            },
            "run": 2,
        },
        {
            "project": TPCH,
            "name": "Order open more than 120 days",
            "description": "Escalates orders that take more than 120 days from order to receipt. Paused while sales ops reviews the threshold.",
            "condition": {"metric": "case_duration", "operator": "gt", "value": 120 * 86400},
            "action": {"type": "escalate", "params": {"level": "manager"}},
            "enabled": False,
            "run": 0,
        },
        {
            "project": RUNNING,
            "name": "Request reinitiated",
            "description": "Tags requests that went back for another examination.",
            "condition": {"metric": "rework_count", "operator": "gte", "value": 1},
            "action": {"type": "tag_case", "params": {"tag": "reinitiated"}},
            "run": 3,
        },
    ]


async def _seed_rules(db: AsyncSession, user: User, logs: _Logs) -> dict[str, ActionRule]:
    from app.services.action_engine import dispatch_action, evaluate_rule

    rules: dict[str, ActionRule] = {}
    for spec in _rule_specs():
        name = spec["project"]
        if not logs.has(name):
            continue
        project, log = logs.projects[name], logs.logs[name]
        existing = (
            await db.execute(
                select(ActionRule).where(ActionRule.project_id == project.id, ActionRule.name == spec["name"])
            )
        ).scalar_one_or_none()
        if existing is not None:
            rules[spec["name"]] = existing
            continue
        rule = ActionRule(
            project_id=project.id,
            event_log_id=log.id,
            name=spec["name"],
            description=spec["description"],
            enabled=spec.get("enabled", True),
            condition=spec["condition"],
            action=spec["action"],
            cooldown_seconds=3600,
            created_by=user.id,
        )
        db.add(rule)
        await db.flush()
        rules[spec["name"]] = rule
        if not spec["run"]:
            continue

        # Run the rule once, like the "Run now" button, on the cases whose
        # last step is most recent. This makes the run history and any tasks
        # or tags it creates real.
        matches = evaluate_rule(logs.df(name), rule.condition)
        matches.sort(key=lambda c: c["time_on_activity"])
        action = {**rule.action, "params": {**(rule.action.get("params") or {}), "rule_id": str(rule.id)}}
        for case in matches[: spec["run"]]:
            detail = await dispatch_action(
                action, case, dry_run=False, notifier=None, db=db,
                event_log_id=log.id, created_by=user.id, project_id=project.id,
            )
            db.add(ActionRuleExecution(
                rule_id=rule.id, case_id=case["case_id"],
                success=bool(detail.get("success", False)), details=detail,
            ))
        rule.trigger_count = min(spec["run"], len(matches))
        rule.last_triggered_at = _now()
        rule.description = f"{spec['description']} {len(matches):,} cases in the log match today."
    await db.flush()
    return rules


# ─── alerts ─────────────────────────────────────────────────────────────


def _alert_specs() -> list[dict]:
    return [
        {"project": FARM, "name": "Application to payment over nine months", "metric": "avg_cycle_time",
         "condition": AlertCondition.gt, "threshold": 270 * 24, "channel": NotificationChannel.in_app},
        {"project": FARM, "name": "Rework in more than 80% of applications", "metric": "rework_rate",
         "condition": AlertCondition.gt, "threshold": 80, "channel": NotificationChannel.email},
        {"project": BPIC, "name": "Purchase order cycle over 60 days", "metric": "avg_cycle_time",
         "condition": AlertCondition.gt, "threshold": 60 * 24, "channel": NotificationChannel.in_app},
        {"project": TPCH, "name": "Order volume below 1,000", "metric": "case_count",
         "condition": AlertCondition.lt, "threshold": 1000, "channel": NotificationChannel.in_app},
        {"project": RUNNING, "name": "More than five ways through", "metric": "variant_count",
         "condition": AlertCondition.gt, "threshold": 5, "channel": NotificationChannel.in_app},
    ]


async def _seed_alerts(db: AsyncSession, user: User, logs: _Logs) -> None:
    from app.services.alert_evaluator import AlertEvaluator

    evaluator = AlertEvaluator()
    for i, spec in enumerate(_alert_specs()):
        name = spec["project"]
        if not logs.has(name):
            continue
        project, log = logs.projects[name], logs.logs[name]
        if spec["name"] in await _existing_names(db, Alert, project.id):
            continue
        alert = Alert(
            project_id=project.id,
            event_log_id=log.id,
            name=spec["name"],
            metric=spec["metric"],
            condition=spec["condition"],
            threshold=float(spec["threshold"]),
            is_active=True,
            notification_channel=spec["channel"],
            email_recipients=[settings.DEMO_USER_EMAIL] if spec["channel"] == NotificationChannel.email else [],
            created_by=user.id,
        )
        result = evaluator.evaluate(alert, logs.df(name))
        alert.last_value = float(result["current_value"])
        if result["triggered"]:
            alert.last_triggered = _now() - timedelta(hours=3 + 7 * i)
        db.add(alert)
    await db.flush()


# ─── KPIs ───────────────────────────────────────────────────────────────


def _kpi_specs() -> list[dict]:
    days = lambda df: _avg_days(df)  # noqa: E731
    return [
        {"project": FARM, "name": "Application to last step", "metric": "custom_expression",
         "expression": "avg_case_duration / 86400", "unit": "days", "fn": days,
         "target": 250, "warn": 275, "crit": 330,
         "description": "Application received to last recorded step, averaged over all applications. Reopened ones run for years."},
        {"project": FARM, "name": "Applications with a repeated step", "metric": "rework_rate",
         "unit": "%", "fn": _rework_pct, "target": 70, "warn": 80, "crit": 95,
         "description": "Share of applications with any step done more than once. Mostly repeat edits and second decisions."},
        {"project": FARM, "name": "Applications with an objection", "metric": "custom_expression",
         "expression": 'activity = "Objection: initialize"', "unit": "applications",
         "fn": lambda df: _filter_count(df, 'activity = "Objection: initialize"'),
         "description": "Applications where the farmer objected to the decision."},
        {"project": BPIC, "name": "Purchase order cycle time", "metric": "custom_expression",
         "expression": "avg_case_duration / 86400", "unit": "days", "fn": days,
         "target": 60, "warn": 65, "crit": 90,
         "description": "First to last step per purchase order item, averaged."},
        {"project": BPIC, "name": "Purchase order items", "metric": "case_count", "unit": "items",
         "fn": lambda df: float(df[CASE_COL].nunique()),
         "description": "Purchase order items in the log."},
        {"project": TPCH, "name": "Order to cash", "metric": "custom_expression",
         "expression": "avg_case_duration / 86400", "unit": "days", "fn": days,
         "target": 90, "warn": 100, "crit": 120,
         "description": "Order placed to goods received, averaged over all orders."},
        {"project": RUNNING, "name": "Requests with rework", "metric": "rework_rate", "unit": "%",
         "fn": _rework_pct, "target": 25, "warn": 40, "crit": 60,
         "description": "Requests that went through an examination more than once."},
    ]


async def _seed_kpis(db: AsyncSession, user: User, logs: _Logs) -> None:
    for spec in _kpi_specs():
        name = spec["project"]
        if not logs.has(name):
            continue
        project = logs.projects[name]
        if spec["name"] in await _existing_names(db, CustomKPI, project.id):
            continue
        df = logs.df(name)
        history = _as_of_history(df, spec["fn"], points=8)
        db.add(CustomKPI(
            project_id=project.id,
            name=spec["name"],
            description=spec["description"],
            metric=spec["metric"],
            expression=spec.get("expression"),
            # The KPI page draws its trend from filters.history. Nothing else
            # reads custom_kpis.filters.
            filters={"history": history},
            unit=spec["unit"],
            target_value=spec.get("target"),
            warning_threshold=spec.get("warn"),
            critical_threshold=spec.get("crit"),
            last_value=history[-1]["value"],
            last_computed_at=_now() - timedelta(hours=2),
            created_by=user.id,
        ))
    await db.flush()


# ─── initiatives ────────────────────────────────────────────────────────


def _initiative_specs(logs: _Logs) -> list[dict]:
    specs = []
    if logs.has(BPIC):
        def p2p():
            flags, when = _invoice_before_gr(logs.df(BPIC))
            hist = _monthly(flags, when, min_cases=1000)
            return [h for h in hist if "2018-01-01" <= h["at"] <= "2018-12-31"]
        specs.append({
            "project": BPIC, "name": "Book invoices only after goods receipt",
            "description": (
                "Invoices booked before the goods receipt break the three-way match and "
                "end up in a payment block. Measured each month on the items whose invoice "
                "was booked that month. Savings assume $25 of handling per invoice, about "
                "$52,500 per percentage point a year."
            ),
            "metric": "invoice_before_goods_receipt_pct", "unit": "%",
            "history": p2p, "target": 3.0, "vpu": 52500.0, "status": "active",
        })
    if logs.has(FARM):
        def aborted():
            return _as_of_history(logs.df(FARM), _aborted_payment_pct, points=8)
        specs.append({
            "project": FARM, "name": "Fewer aborted payments",
            "description": (
                "Share of applications with a payment that was started and then aborted, over "
                "the applications finished by each date. Nearly every 2015 application had "
                "one, about one in eight in 2017."
            ),
            "metric": "aborted_payment_pct", "unit": "%",
            "history": aborted, "target": 10.0, "vpu": None, "status": "active",
        })

        def decision_to_payment():
            return _as_of_history(logs.df(FARM), _decision_to_payment_days, points=8)
        specs.append({
            "project": FARM, "name": "Pay within 30 days of the decision",
            "description": (
                "Mean days from the first decision to the finished payment, over the "
                "applications finished by each date. It took about 74 days for 2015 "
                "applications and 25 for 2017."
            ),
            "metric": "decision_to_payment_days", "unit": "days",
            "history": decision_to_payment, "target": 30.0, "vpu": None, "status": "active",
        })
    if logs.has(TPCH):
        def late():
            flags, placed = _late_shipments(logs.df(TPCH))
            return _monthly(flags, placed, min_cases=50, freq="Y")
        specs.append({
            "project": TPCH, "name": "Ship by the committed date",
            "description": (
                "Share of orders shipped after the date committed to the customer, per "
                "order year. Savings assume $180 in expediting and credits per late order, "
                "about $2,700 per percentage point a year."
            ),
            "metric": "late_shipment_pct", "unit": "%",
            "history": late, "target": 10.0, "vpu": 2700.0, "status": "active",
        })
    return specs


async def _seed_initiatives(db: AsyncSession, user: User, logs: _Logs) -> None:
    for spec in _initiative_specs(logs):
        project, log = logs.projects[spec["project"]], logs.logs[spec["project"]]
        if spec["name"] in await _existing_names(db, Initiative, project.id):
            continue
        history = spec["history"]()
        if len(history) < 2:
            continue
        baseline, current = history[0]["value"], history[-1]["value"]
        init = Initiative(
            project_id=project.id,
            event_log_id=log.id,
            name=spec["name"],
            description=spec["description"],
            metric=spec["metric"],
            unit=spec["unit"],
            baseline_value=baseline,
            baseline_at=datetime.fromisoformat(history[0]["at"]).replace(tzinfo=timezone.utc),
            target_value=spec["target"],
            current_value=current,
            last_measured_at=_now() - timedelta(days=1),
            value_per_unit_improvement=spec["vpu"],
            status=spec["status"],
            # The initiatives page draws its trend from scope.history.
            scope={"history": history},
            owner_id=user.id,
            created_by=user.id,
        )
        if spec["vpu"] is not None:
            from app.api.initiatives import _savings

            init.estimated_annual_savings = round(_savings(init), 2)
        db.add(init)
    await db.flush()


# ─── Inbox ──────────────────────────────────────────────────────────────


def _task_specs(logs: _Logs, demo_user: User) -> list[dict]:
    specs: list[dict] = []
    now = _now()

    if logs.has(FARM):
        f = logs.logs[FARM]
        df = logs.df(FARM)
        cases = df[CASE_COL].nunique()
        per_case = df.groupby([CASE_COL, ACTIVITY_COL]).size().unstack(fill_value=0)
        aborted = per_case["Abort payment"] > 0
        by_year = aborted.groupby(df.groupby(CASE_COL)["year"].first()).mean()
        edits = per_case["Finish editing"]
        reopened = pd.concat([
            _first_times(df, "Change: initialize"), _first_times(df, "Objection: initialize"),
        ]).groupby(level=0).min()
        paid = _first_times(df, "Finish payment").reindex(reopened.index)
        gap = ((reopened - paid).dt.total_seconds() / DAY).dropna()
        specs += [
            {"key": "farm-aborted-payments", "log": FARM, "status": "open", "priority": "high",
             "assignee": demo_user.id, "age_days": 2,
             "title": "Find out why payments are aborted",
             "description": (
                 f"{int(aborted.sum()):,} of {cases:,} applications ({aborted.mean():.0%}) had a payment aborted. "
                 f"It fell from {by_year.iloc[0]:.0%} of the {by_year.index[0]} applications to "
                 f"{by_year.iloc[-1]:.0%} in {by_year.index[-1]}. Check what changed and what is left."
             ),
             "context": {"analysis": "rework", "finding": "Payments are started and aborted",
                         "link": f"/rework/{f.id}?activity=Abort%20payment"}},
            {"key": "farm-repeat-edits", "log": FARM, "status": "in_progress", "priority": "medium",
             "assignee_name": "Application desk lead", "age_days": 9,
             "title": "Cut repeat edits before the decision",
             "description": (
                 f"{int((edits > 1).sum()):,} of {cases:,} applications were edited more than once, "
                 f"{edits.mean():.1f} times on average. Agree what has to be complete before the first edit."
             ),
             "context": {"analysis": "rework", "finding": "Applications are edited again and again",
                         "link": f"/rework/{f.id}?activity=Finish%20editing"}},
            {"key": "farm-reopened", "log": FARM, "status": "snoozed", "priority": "medium",
             "assignee_name": "Payments desk", "age_days": 14, "snooze_days": 5,
             "title": "Applications reopened long after payment",
             "description": (
                 f"{len(reopened):,} of {cases:,} applications ({len(reopened) / cases:.0%}) were reopened by a change or "
                 f"an objection, {gap.median():.0f} days after payment at the median. Snoozed until the yearly review."
             ),
             "context": {"analysis": "bottlenecks", "finding": "Applications come back after payment",
                         "link": f"/bottlenecks/{f.id}?activity=Change%3A%20initialize"}},
        ]

    if logs.has(BPIC):
        b = logs.logs[BPIC]
        df = logs.df(BPIC)
        flags, _when = _invoice_before_gr(df)
        price_items = df.loc[df[ACTIVITY_COL] == "Change Price", CASE_COL].nunique()
        block_items = df.loc[df[ACTIVITY_COL] == "Remove Payment Block", CASE_COL].nunique()
        items = df[CASE_COL].nunique()
        specs += [
            {"key": "p2p-invoice-before-gr", "log": BPIC, "status": "in_progress", "priority": "urgent",
             "assignee": demo_user.id, "age_days": 6,
             "title": "Invoices booked before goods receipt",
             "description": (
                 f"On {int((flags > 0).sum()):,} of {len(flags):,} items with both steps "
                 f"({flags.mean():.1f}%), the invoice was booked before the goods receipt. "
                 "Those skip the three-way match. Work with the vendors that do this most."
             ),
             "context": {"analysis": "conformance", "finding": "Invoice before goods receipt",
                         "link": f"/conformance/{b.id}"}},
            {"key": "p2p-price-change", "log": BPIC, "status": "open", "priority": "medium",
             "assignee_name": "Purchasing team", "age_days": 4,
             "title": "Review price changes after the order",
             "description": (
                 f"The price changed after ordering on {price_items:,} of {items:,} purchase order items. "
                 "Find which vendors and material groups drive it."
             ),
             "context": {"analysis": "root-cause", "finding": "Price changed after the order",
                         "link": f"/root-cause/{b.id}"}},
            {"key": "p2p-payment-block", "log": BPIC, "status": "resolved", "priority": "low",
             "assignee_name": "Accounts payable", "age_days": 20, "resolved_days": 3,
             "title": "Check why payment blocks are removed by hand",
             "description": (
                 f"{block_items:,} items needed a payment block removed by hand. Accounts payable "
                 "confirmed these are price and quantity holds released after the match."
             ),
             "context": {"analysis": "variants", "finding": "Manual payment block removal",
                         "link": f"/variants/{b.id}"}},
        ]

    if logs.has(TPCH):
        t = logs.logs[TPCH]
        flags, _placed = _late_shipments(logs.df(TPCH))
        specs += [
            {"key": "tpch-late-shipments", "log": TPCH, "status": "open", "priority": "high",
             "assignee_name": "Sales operations", "age_days": 3,
             "title": "Orders shipped after the committed date",
             "description": (
                 f"{int((flags > 0).sum()):,} of {len(flags):,} orders ({flags.mean():.0f}%) shipped after "
                 "the date committed to the customer. Check where they wait before shipping."
             ),
             "context": {"analysis": "bottlenecks", "finding": "Late shipments",
                         "link": f"/bottlenecks/{t.id}?activity=Shipped"}},
        ]

    if logs.has(RUNNING):
        r = logs.logs[RUNNING]
        df = logs.df(RUNNING)
        requests = df[CASE_COL].nunique()
        repeated = round(_rework_pct(df) * requests / 100)
        specs += [
            {"key": "running-reinitiated", "log": RUNNING, "status": "resolved", "priority": "low",
             "assignee": demo_user.id, "age_days": 25, "resolved_days": 12,
             "title": "Requests sent back for another examination",
             "description": (
                 f"{repeated} of {requests} requests went through a step more than once after being "
                 "reinitiated. The checklist for the first examination now covers the missing documents."
             ),
             "context": {"analysis": "rework", "finding": "Requests reinitiated",
                         "link": f"/rework/{r.id}?activity=reinitiate%20request"}},
        ]

    ocel = logs.logs.get(OCEL)
    if ocel is not None and ocel.file_path and os.path.exists(ocel.file_path):
        try:
            with open(ocel.file_path) as fh:
                events = json.load(fh).get("events", [])
            stocked = sum(1 for e in events if e.get("type") == "Place in Stock")
            bay = sum(1 for e in events if e.get("type") == "Bring to Loading Bay")
            rescheduled = sum(1 for e in events if e.get("type") == "Reschedule Container")
        except (OSError, ValueError):
            stocked = 0
        if stocked:
            specs.append(
                {"key": "ocel-stock-before-loading", "log": OCEL, "status": "open", "priority": "medium",
                 "assignee_name": "Terminal planner", "age_days": 1,
                 "title": "Containers parked in stock before loading",
                 "description": (
                     f"{stocked:,} containers were placed in stock against {bay:,} brought to the loading bay, "
                     f"and {rescheduled} had to be rescheduled. Check truck and forklift availability."
                 ),
                 "context": {"analysis": "ocpm", "finding": "Containers wait in stock",
                             "link": f"/ocpm/{ocel.id}"}})
    for spec in specs:
        spec["now"] = now
    return specs


async def _seed_tasks(db: AsyncSession, user: User, logs: _Logs) -> None:
    project_ids = [p.id for p in logs.projects.values()]
    rows = await db.execute(select(Task.context).where(Task.project_id.in_(project_ids)))
    seeded = {(c or {}).get("seed_key") for (c,) in rows.all() if isinstance(c, dict)}
    for spec in _task_specs(logs, user):
        if spec["key"] in seeded:
            continue
        log = logs.logs[spec["log"]]
        now = spec["now"]
        context = {"seed_key": spec["key"], **spec["context"]}
        if spec.get("assignee_name"):
            context["assignee_email"] = spec["assignee_name"]
        task = Task(
            project_id=log.project_id,
            event_log_id=log.id,
            title=spec["title"],
            description=spec["description"],
            priority=spec["priority"],
            status=spec["status"],
            assignee_id=spec.get("assignee"),
            context=context,
            created_by=user.id,
            created_at=now - timedelta(days=spec["age_days"]),
            updated_at=now - timedelta(days=max(spec["age_days"] - 1, 0)),
        )
        if spec.get("snooze_days"):
            task.snoozed_until = now + timedelta(days=spec["snooze_days"])
        if spec.get("resolved_days"):
            task.resolved_at = now - timedelta(days=spec["resolved_days"])
            task.updated_at = task.resolved_at
        db.add(task)
    await db.flush()


async def _refresh_drift_tasks(db: AsyncSession, user: User, logs: _Logs) -> None:
    """Rewrite or close drift tasks an older nightly job made. They said
    "max JSD 0.513" and "around 2011-01-06T08:02:00+00:00", and some came
    from a looser rule. Each one is checked against today's rule: closed when
    the log no longer passes, otherwise rewritten in plain words. Idempotent,
    and tasks a person or a rule made are never touched."""
    from app.services.drift import drift_task_decision, is_job_drift_task, refresh_drift_task
    from app.services.mining_engine import mining_engine

    by_id = {log.id: name for name, log in logs.logs.items()}
    if not by_id:
        return
    rows = (await db.execute(
        select(Task).where(Task.event_log_id.in_(list(by_id)), Task.status.in_(("open", "in_progress", "snoozed")))
    )).scalars().all()
    decisions: dict = {}
    for task in rows:
        if not is_job_drift_task(task):
            continue
        name = by_id.get(task.event_log_id)
        if name is None or not logs.has(name):
            continue
        if name not in decisions:
            decisions[name] = drift_task_decision(mining_engine.detect_drifts(logs.df(name)))
        refresh_drift_task(task, decisions[name])
    await db.flush()


# ─── dashboards, governance, log versions, reports ─────────────────────


async def _seed_dashboards(db: AsyncSession, user: User, logs: _Logs) -> None:
    import uuid as uuid_mod

    from app.api.dashboards import DEFAULT_LAYOUT
    from app.services.dashboard_templates import get_template, instantiate_widgets

    specs = [
        (FARM, "process-overview", "Farm payments",
         "Application volume, time to payment, rework and the process map for the farm payments log."),
        (TPCH, "order-to-cash", "Order to cash: TPC-H",
         "Order volume, order-to-cash time, late orders and where orders wait."),
    ]
    for name, template_id, title, description in specs:
        if not logs.has(name):
            continue
        project, log = logs.projects[name], logs.logs[name]
        template = get_template(template_id)
        if template is None or title in await _existing_names(db, Dashboard, project.id):
            continue
        db.add(Dashboard(
            project_id=project.id, name=title, description=description,
            layout=dict(DEFAULT_LAYOUT), widgets=instantiate_widgets(template, str(log.id)),
            created_by=user.id, share_token=uuid_mod.uuid4().hex,
        ))
    await db.flush()


def _governance_specs() -> list[dict]:
    G = GovernanceStatus
    return [
        {"project": FARM, "name": "Farm payment application", "version": "2.0", "path": [G.draft, G.review, G.approved, G.published],
         "notes": "Reference path from application to payment. Version 2 decides once, after all edits are done.",
         "comments": ["First draft from the discovered map", "Sent to the payments board", "Approved by the payments board", "Published to the case workers' handbook"]},
        {"project": BPIC, "name": "Three-way match purchasing", "version": "1.1", "path": [G.draft, G.review],
         "notes": "Order, goods receipt, invoice, then clear. Under review because invoices booked before the receipt still pass.",
         "comments": ["Drafted from the 2018 variants", "Waiting on accounts payable"]},
        {"project": TPCH, "name": "Order to cash", "version": "1.0", "path": [G.draft, G.review, G.approved],
         "notes": "Order placed, committed, shipped, received. Ship date must not pass the committed date.",
         "comments": ["Drafted", "Reviewed with sales ops", "Approved"]},
        {"project": RUNNING, "name": "Compensation request handling", "version": "0.3", "path": [G.draft],
         "notes": "Register, examine, check ticket, decide, then pay or reject.",
         "comments": ["Started from the running example"]},
    ]


async def _seed_governance(db: AsyncSession, user: User, logs: _Logs) -> None:
    now = _now()
    for spec in _governance_specs():
        name = spec["project"]
        if name not in logs.projects:
            continue
        project = logs.projects[name]
        if spec["name"] in await _existing_names(db, GovernanceEntry, project.id):
            continue
        entry = GovernanceEntry(
            project_id=project.id, name=spec["name"], owner_id=user.id,
            event_log_id=logs.logs[name].id if name in logs.logs else None,
            version=spec["version"], status=spec["path"][-1], notes=spec["notes"],
            created_by=user.id,
        )
        db.add(entry)
        await db.flush()
        steps = len(spec["path"])
        previous = None
        for i, (to_status, comment) in enumerate(zip(spec["path"], spec["comments"])):
            db.add(GovernanceTransition(
                entry_id=entry.id, from_status=previous, to_status=to_status,
                actor_id=user.id, comment=comment,
                created_at=now - timedelta(days=4 * (steps - i)),
            ))
            previous = to_status

    caps = [
        ("Public services", None, None), ("Farm subsidies", "Public services", FARM),
        ("Procurement", None, None), ("Purchase to pay", "Procurement", BPIC),
        ("Sales", None, None), ("Order to cash", "Sales", TPCH),
        ("Logistics", None, None), ("Container handling", "Logistics", OCEL),
        ("Customer service", None, None), ("Compensation requests", "Customer service", RUNNING),
    ]
    home = logs.projects.get(FARM) or next(iter(logs.projects.values()), None)
    if home is None:
        return
    existing = (await db.execute(
        select(Capability).where(Capability.project_id.in_([p.id for p in logs.projects.values()]))
    )).scalars().all()
    by_name = {c.name: c for c in existing}
    for cap_name, parent, log_name in caps:
        if cap_name in by_name:
            continue
        project = logs.projects.get(log_name) if log_name else home
        if project is None:
            continue
        cap = Capability(
            project_id=project.id, name=cap_name,
            parent_id=by_name[parent].id if parent in by_name else None,
            linked_event_log_ids=[str(logs.logs[log_name].id)] if log_name in logs.logs else [],
            owner_id=user.id,
        )
        db.add(cap)
        await db.flush()
        by_name[cap_name] = cap


async def _seed_log_versions(db: AsyncSession, user: User, logs: _Logs) -> None:
    if not logs.has(FARM):
        return
    log = logs.logs[FARM]
    have = {r[0] for r in (await db.execute(
        select(LogVersion.name).where(LogVersion.event_log_id == log.id)
    )).all()}
    df = logs.df(FARM)
    has = lambda a: set(df.loc[df[ACTIVITY_COL] == a, CASE_COL].astype(str))  # noqa: E731

    def chip(i, activity):
        return {"id": f"seed-chip-{i}", "type": "activity", "label": f"activity: {activity}",
                "payload": {"activity": activity}}

    parent = None
    for name, activities, description in [
        ("Payment aborted", ["Abort payment"], "Applications with a payment that was started and aborted."),
        ("Payment aborted and decision revoked", ["Abort payment", "Revoke decision"],
         "Applications with an aborted payment whose decision was also revoked."),
    ]:
        if name in have:
            parent = (await db.execute(
                select(LogVersion).where(LogVersion.event_log_id == log.id, LogVersion.name == name)
            )).scalar_one_or_none()
            continue
        cases = set.intersection(*(has(a) for a in activities))
        version = LogVersion(
            event_log_id=log.id, parent_id=parent.id if parent else None, name=name,
            description=description,
            filter_payload={"eventLogId": str(log.id),
                            "chips": [chip(i, a) for i, a in enumerate(activities)], "disabled": {}},
            case_count=str(len(cases)), created_by=user.id,
        )
        db.add(version)
        await db.flush()
        parent = version


async def _seed_reports(db: AsyncSession, user: User, logs: _Logs) -> None:
    if FARM not in logs.projects:
        return
    project = logs.projects[FARM]
    name = "Weekly farm payments summary"
    if name in await _existing_names(db, ScheduledReport, project.id):
        return
    db.add(ScheduledReport(
        project_id=project.id, event_log_id=logs.logs[FARM].id if FARM in logs.logs else None,
        name=name, frequency=ReportFrequency.weekly, report_format=ReportFormat.html,
        email_recipients=[settings.DEMO_USER_EMAIL],
        include_sections=["summary", "bottlenecks", "variants", "insights"],
        # Paused, so the demo never sends email.
        is_active=False, created_by=user.id,
    ))


async def _seed_templates(db: AsyncSession, user: User, logs: _Logs) -> None:
    """Two saved templates for the Templates page, built from the seeded
    logs' activities. Templates are not tied to a project."""
    from app.models.process_template import ProcessTemplate

    specs = [
        {
            "name": "Subsidy application to payment", "category": "public sector",
            "description": "A yearly farm payment from application to payout, as in the farm payments demo log.",
            "expected_activities": [
                "Mail income", "Mail valid", "Finish editing", "Decide", "Begin payment", "Finish payment",
            ],
            "kpis": [
                {"name": "Decision to payment", "metric": "avg_waiting_time", "target": 720, "unit": "hours"},
                {"name": "Application to payment", "metric": "avg_cycle_time", "target": 6000, "unit": "hours"},
            ],
            "anti_patterns": [
                {"name": "Aborted payment", "pattern": "repeated_activity", "activity": "Abort payment",
                 "description": "A payment is started and then aborted"},
                {"name": "Second decision", "pattern": "repeated_activity", "activity": "Decide",
                 "description": "The application is decided again after the decision was revoked"},
            ],
        },
        {
            "name": "Three-way match purchasing", "category": "finance",
            "description": "SAP purchase to pay with goods receipt before invoice, as in the BPI Challenge 2019 demo log.",
            "expected_activities": [
                "Create Purchase Order Item", "Record Goods Receipt", "Vendor creates invoice",
                "Record Invoice Receipt", "Clear Invoice",
            ],
            "kpis": [
                {"name": "Purchase order cycle time", "metric": "avg_cycle_time", "target": 1440, "unit": "hours"},
                {"name": "Invoices before goods receipt", "metric": "custom", "target": 3, "unit": "percent"},
            ],
            "anti_patterns": [
                {"name": "Invoice before goods receipt", "pattern": "wrong_order",
                 "activity": "Record Invoice Receipt",
                 "description": "Invoice booked before the goods arrive, so the three-way match is skipped"},
                {"name": "Price change after order", "pattern": "unexpected_activity", "activity": "Change Price",
                 "description": "Price edited after the purchase order went out"},
            ],
        },
    ]
    have = {r[0] for r in (await db.execute(select(ProcessTemplate.name))).all()}
    for spec in specs:
        if spec["name"] not in have:
            db.add(ProcessTemplate(reference_model={}, is_builtin=False, **spec))


async def _seed_flattened(db: AsyncSession, user: User, logs: _Logs) -> None:
    """Flatten the OCEL once per object type, so visitors can open each
    type's process view. The flatten POST is closed in the demo; the OCPM
    page finds these through GET /ocel/{id}/flattened."""
    if not logs.has(OCEL):
        return
    from app.api.ocel import _get_ocel_or_404, flattened_log_name, save_flattened_log
    from app.services.pm import ocel as pm_ocel

    parent = logs.logs[OCEL]
    have = {r[0] for r in (await db.execute(
        select(EventLog.name).where(EventLog.project_id == parent.project_id, EventLog.hidden.is_(True))
    )).all()}
    ocel_obj = None
    for object_type in sorted(pm_ocel.ocel_get_object_types(_get_ocel_or_404(str(parent.id)))):
        if flattened_log_name(parent.name, object_type) in have:
            continue
        ocel_obj = ocel_obj or _get_ocel_or_404(str(parent.id))
        flat_df = pm_ocel.ocel_flattening(ocel_obj, object_type)
        if flat_df is not None and not flat_df.empty:
            await save_flattened_log(db, parent, object_type, flat_df)


# ─── entry point ────────────────────────────────────────────────────────


async def seed_showcase(db: AsyncSession, user: User) -> None:
    """Add whatever showcase content is missing. Each section commits on its
    own, so one failing section leaves the others in place."""
    # Plain copies, not ORM rows: a section that fails rolls back, and a
    # rollback expires every loaded row, which async code can't reload lazily.
    user = SimpleNamespace(id=user.id)
    projects = {
        p.name: SimpleNamespace(id=p.id, name=p.name)
        for p in (await db.execute(select(Project).where(Project.created_by == user.id))).scalars()
    }
    logs: dict[str, SimpleNamespace] = {}
    for name, project in projects.items():
        log = (await db.execute(
            select(EventLog).where(EventLog.project_id == project.id).order_by(EventLog.created_at)
        )).scalars().first()
        if log is not None and getattr(log.status, "value", log.status) == "ready":
            logs[name] = SimpleNamespace(**{
                k: getattr(log, k) for k in (
                    "id", "project_id", "name", "file_path", "case_id_column", "activity_column",
                    "timestamp_column", "resource_column", "cost_column",
                )
            })
    source = _Logs(projects, logs)

    for section in (_seed_rules, _seed_alerts, _seed_kpis, _seed_initiatives, _seed_tasks, _refresh_drift_tasks,
                    _seed_dashboards, _seed_governance, _seed_log_versions, _seed_reports,
                    _seed_templates, _seed_flattened):
        try:
            await section(db, user, source)
            await db.commit()
        except Exception:
            logger.exception("demo showcase: %s failed, continuing", section.__name__)
            await db.rollback()
