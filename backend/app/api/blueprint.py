"""
Blueprint: what to fix or automate first, ranked by what it could save a year.

GET /mining/blueprint/{event_log_id}       the ranked list as JSON
GET /mining/blueprint/{event_log_id}/pdf   the same list as a client report

The maths lives in app.services.blueprint. This router checks access, loads
the (filtered) log, caches the measured candidates per log and filter, and
prices them with the request's factors and rates.

There is no project cost setting in FlowMiner. Every money view (Automation
ROI, the bottleneck what-if, scorecards) takes the rate as an input. So
Blueprint shows money only when the request gives a rate or the log maps a
cost column, and never fills one in.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from uuid import UUID
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api._mining_deps import (
    _assert_event_log_access,
    _filter_cache_params,
    _get_cached,
    _load_event_log_and_df,
    _run_in_thread,
    _set_cached,
    process_filter_query,
)
from app.api.deps import get_current_active_user
from app.database import get_db
from app.models import User
from app.schemas.mining import ProcessFilter
from app.services import blueprint as bp

logger = logging.getLogger(__name__)
router = APIRouter()

# Bump when measure() changes what it returns.
CACHE_KIND = "blueprint_v5"


def _measure(df, event_log_id: UUID, risk_kinds: list[str]) -> dict:
    from app.api.process_analytics import _automation_base

    auto = _automation_base(df)
    base = bp.measure(df, auto["activities"], auto["work_time_source"])
    try:
        base["cases_at_risk"] = bp.cases_at_risk(df, event_log_id, risk_kinds)
    except Exception as e:  # noqa: BLE001 - a bad saved model must not sink the list
        logger.warning("blueprint: cases at risk failed for %s: %s", event_log_id, e)
        base["cases_at_risk"] = None
    return base


async def _blueprint(
    event_log_id: UUID,
    filters: ProcessFilter | None,
    db: AsyncSession,
    user: User,
    *,
    factors: dict[str, float | None],
    hourly_cost: float | None,
    delay_cost_per_day: float | None,
    minutes_per_run: float | None,
    currency: str | None,
    include_return_visits: bool = False,
    include_routine_repeats: bool = False,
    include_case_endings: bool = False,
) -> tuple[dict, object]:
    await _assert_event_log_access(event_log_id, db, user)
    risk = bp.trained_outcome_models(event_log_id)
    params = _filter_cache_params(filters, {"risk_models": risk} if risk else None)
    base = _get_cached(event_log_id, CACHE_KIND, params)
    event_log = None
    if base is None:
        event_log, df = await _load_event_log_and_df(event_log_id, db, user, filters=filters)
        try:
            base = await _run_in_thread(_measure, df, event_log_id, [k for k, _ in risk])
        except Exception as e:
            logger.error("Blueprint failed: %s", e, exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Blueprint failed: {e}",
            ) from e
        _set_cached(event_log_id, CACHE_KIND, base, params)

    result = bp.price(
        base,
        event_log_id=str(event_log_id),
        factors=factors,
        hourly_cost=hourly_cost,
        delay_cost_per_day=delay_cost_per_day,
        minutes_per_run=minutes_per_run,
        currency=(currency or "").strip()[:8],
        include_return_visits=include_return_visits,
        include_routine_repeats=include_routine_repeats,
        include_case_endings=include_case_endings,
    )
    risk_block = base.get("cases_at_risk")
    result["cases_at_risk"] = (
        {**risk_block, "evidence": {"label": "Cases at risk", "route": f"/cases-at-risk/{event_log_id}", "query": {}}}
        if risk_block
        else None
    )
    result["filtered"] = filters is not None
    return result, event_log


async def blueprint_for_df(event_log_id: UUID, df, user: User | None = None) -> dict:
    """Blueprint with the default factors and no rates, for a log already
    loaded and access-checked (Ask AI). Shares the page's cache entry."""
    from app.api._mining_deps import _current_user_ctx

    if user is not None:
        _current_user_ctx.set(user)
    risk = bp.trained_outcome_models(event_log_id)
    params = _filter_cache_params(None, {"risk_models": risk} if risk else None)
    base = _get_cached(event_log_id, CACHE_KIND, params)
    if base is None:
        base = await _run_in_thread(_measure, df, event_log_id, [k for k, _ in risk])
        _set_cached(event_log_id, CACHE_KIND, base, params)
    result = bp.price(base, event_log_id=str(event_log_id))
    result["cases_at_risk"] = base.get("cases_at_risk")
    return result


def _factor_query(name: str, label: str):
    return Query(None, ge=0, le=1, description=f"{label}, 0 to 1. Default {bp.DEFAULT_FACTORS[name]}.")


_LOG_EXTENSIONS = re.compile(
    r"(\.(csv|tsv|txt|xes|xlsx?|json|jsonocel|xmlocel|sqlite|parquet))+(\.(gz|zip))?$", re.I,
)


def _file_stem(name: str) -> str:
    """The log name without its file extension: "sepsis.csv" gives "sepsis"."""
    return _LOG_EXTENSIONS.sub("", name) or name


@router.get("/blueprint/{event_log_id}")
async def get_blueprint(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    wait_reduction: float | None = _factor_query("wait_reduction", "Share of the wait removed"),
    rework_reduction: float | None = _factor_query("rework_reduction", "Share of the repeats removed"),
    automation_share: float | None = _factor_query("automation_share", "Share of a step's hands-on work automated"),
    conformance_reduction: float | None = _factor_query(
        "conformance_reduction", "Share of the deviating cases brought in line",
    ),
    hourly_cost: float | None = Query(
        None, ge=0, description="Staff cost per hour. Prices staff hours (automation). No default.",
    ),
    delay_cost_per_day: float | None = Query(
        None, ge=0,
        description="Cost of one case waiting one day. Prices case hours (waits, repeats, policy). No default.",
    ),
    minutes_per_run: float | None = Query(
        None, ge=0, le=60 * 24,
        description="Hands-on minutes one run takes, for steps whose work time the log doesn't record.",
    ),
    currency: str | None = Query(None, max_length=8, description="Label for money, for example EUR. Display only."),
    include_return_visits: bool = Query(
        False,
        description=(
            "Rank waits that start after the case had ended (time between visits, for example a patient "
            "coming back) like other waits. Off by default: they are listed under return_visits instead."
        ),
    ),
    include_routine_repeats: bool = Query(
        False,
        description=(
            "Rank steps repeated by design (regular lab tests, recurring checks) as rework. Off by default: "
            "they are listed under routine_repeats instead."
        ),
    ),
    include_case_endings: bool = Query(
        False,
        description=(
            "Rank the long waits before the step that ends most cases (a hospital stay before release) like "
            "other waits. Off by default: they are listed under case_endings instead."
        ),
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """What to fix or automate first, ranked by the time or money it could
    save in a year.

    Items come from four sources: waits between two steps (process_fix),
    repeated steps (process_fix), automation candidates (automation) and
    cases that leave the usual path (policy_conformance). Each item has the
    cases it touches, hours a year with the formula, money a year when a
    matching rate is known (``saving_per_year``, else null with
    ``saving_missing`` saying which rate to set), an effort tag and its
    assumptions as ``{label, value, source}``.

    Totals are scaled to a year with 365 / the days the log covers
    (``span``). Items are ranked by money when any item has money, else by
    hours. ``cases_at_risk`` is set only when an SLA model for this log is
    already trained; this endpoint never trains one.
    """
    result, _ = await _blueprint(
        event_log_id, filters, db, current_user,
        factors={
            "wait_reduction": wait_reduction,
            "rework_reduction": rework_reduction,
            "automation_share": automation_share,
            "conformance_reduction": conformance_reduction,
        },
        hourly_cost=hourly_cost,
        delay_cost_per_day=delay_cost_per_day,
        minutes_per_run=minutes_per_run,
        currency=currency,
        include_return_visits=include_return_visits,
        include_routine_repeats=include_routine_repeats,
        include_case_endings=include_case_endings,
    )
    return result


@router.get("/blueprint/{event_log_id}/pdf")
async def get_blueprint_pdf(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    wait_reduction: float | None = _factor_query("wait_reduction", "Share of the wait removed"),
    rework_reduction: float | None = _factor_query("rework_reduction", "Share of the repeats removed"),
    automation_share: float | None = _factor_query("automation_share", "Share of a step's hands-on work automated"),
    conformance_reduction: float | None = _factor_query(
        "conformance_reduction", "Share of the deviating cases brought in line",
    ),
    hourly_cost: float | None = Query(None, ge=0),
    delay_cost_per_day: float | None = Query(None, ge=0),
    minutes_per_run: float | None = Query(None, ge=0, le=60 * 24),
    currency: str | None = Query(None, max_length=8),
    include_return_visits: bool = Query(False),
    include_routine_repeats: bool = Query(False),
    include_case_endings: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """The Blueprint as a PDF for a client: the ranked table, the date span,
    the factors and rates used, and every item's maths and assumptions.
    Takes the same parameters as GET /mining/blueprint."""
    from io import BytesIO

    from fastapi.responses import StreamingResponse

    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="reportlab is not installed. Add it to the backend dependencies and rebuild.",
        ) from None

    result, event_log = await _blueprint(
        event_log_id, filters, db, current_user,
        factors={
            "wait_reduction": wait_reduction,
            "rework_reduction": rework_reduction,
            "automation_share": automation_share,
            "conformance_reduction": conformance_reduction,
        },
        hourly_cost=hourly_cost,
        delay_cost_per_day=delay_cost_per_day,
        minutes_per_run=minutes_per_run,
        currency=currency,
        include_return_visits=include_return_visits,
        include_routine_repeats=include_routine_repeats,
        include_case_endings=include_case_endings,
    )
    if event_log is None:
        from sqlalchemy import select

        from app.models import EventLog

        event_log = (await db.execute(select(EventLog).where(EventLog.id == event_log_id))).scalar_one()

    ink = colors.HexColor("#111312")
    muted = colors.HexColor("#5A5F5C")
    rule = colors.HexColor("#E3E4E0")
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("H1", parent=styles["Heading1"], fontSize=18, spaceAfter=4, textColor=ink)
    h2 = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=12, spaceBefore=10, spaceAfter=4, textColor=ink)
    body = ParagraphStyle("Body", parent=styles["BodyText"], fontSize=9, leading=12, textColor=ink)
    small = ParagraphStyle("Small", parent=body, fontSize=8, leading=10, textColor=muted)
    cell = ParagraphStyle("Cell", parent=body, fontSize=8, leading=10)

    cur = result["rates"].get("currency") or ""
    money = lambda v: "" if v is None else f"{cur + ' ' if cur else ''}{v:,.0f}"  # noqa: E731
    span = result["span"]
    summary = result["summary"]
    esc = lambda s: xml_escape(str(s or ""))  # noqa: E731
    type_label = {"process_fix": "Process fix", "automation": "Automation", "policy_conformance": "Policy"}

    story: list = [
        Paragraph("Blueprint: what to fix or automate first", h1),
        Paragraph(
            f"Event log <b>{esc(event_log.name)}</b>. Generated "
            f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}.",
            body,
        ),
        Paragraph(
            f"The log runs from {esc((span.get('start') or '')[:10])} to {esc((span.get('end') or '')[:10])} "
            f"({span['days']:,.0f} days, {result['total_cases']:,} cases). {esc(span['note'])}",
            body,
        ),
    ]
    if result.get("filtered"):
        story.append(Paragraph("Filtered: the numbers cover only the cases that match the active filters.", body))
    total_money = summary.get("total_saving_per_year")
    story.append(Spacer(1, 4))
    story.append(Paragraph(
        f"{summary['items']} items, {summary['total_hours_per_year']:,.0f} hours a year "
        f"({summary['case_hours_per_year']:,.0f} case hours, {summary['staff_hours_per_year']:,.0f} staff hours)"
        + (f", {money(total_money)} a year across the {summary['priced_items']} priced items" if total_money is not None else "")
        + ". Ranked by " + ("money" if summary["ranked_by"] == "money" else "hours") + ".",
        body,
    ))

    rows = [["#", "Item", "Type", "Cases", "Hours a year", "Saving a year", "Effort"]]
    for it in result["items"]:
        rows.append([
            str(it["rank"]),
            Paragraph(esc(it["title"]), cell),
            type_label.get(it["type"], it["type"]),
            f"{it['cases_affected']:,} ({it['case_share'] * 100:.0f}%)",
            f"{it['hours_per_year']:,.0f} {'staff' if it['hours_kind'] == 'staff' else 'case'}",
            money(it["saving_per_year"]) or "no rate",
            it["effort"],
        ])
    table = Table(rows, colWidths=[8 * mm, 105 * mm, 24 * mm, 28 * mm, 32 * mm, 30 * mm, 16 * mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("TEXTCOLOR", (0, 0), (-1, 0), muted),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, ink),
        ("LINEBELOW", (0, 1), (-1, -1), 0.25, rule),
        ("ALIGN", (3, 1), (5, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story += [Paragraph("Ranked items", h2), table]

    story.append(Paragraph("Factors and rates", h2))
    for f in result["factors"]:
        story.append(Paragraph(f"{esc(f['label'])}: {f['value'] * 100:.0f}% ({esc(f['source'])}).", body))
    rates = result["rates"]
    story.append(Paragraph(
        "Staff cost per hour: " + (money(rates["hourly_cost"]) if rates.get("hourly_cost") else "not set") + ". "
        "Cost of delay per case per day: " + (money(rates["delay_cost_per_day"]) if rates.get("delay_cost_per_day") else "not set") + ". "
        + ("The log has a cost column, used for the cost of one run." if rates.get("has_cost_column") else "The log has no cost column."),
        body,
    ))
    for note in result["notes"]:
        story.append(Paragraph(esc(note), small))

    story.append(Paragraph("The maths for each item", h2))
    for it in result["items"]:
        block = [
            Paragraph(f"<b>{it['rank']}. {esc(it['title'])}</b>", body),
            Paragraph(esc(it["why"]) + (f" {esc(it['sample_label'])}" if it.get("sample_label") else ""), body),
            Paragraph("Hours: " + esc(it["hours_formula"]), small),
            Paragraph("Money: " + esc(it["saving_formula"] or it["saving_missing"] or ""), small),
            Paragraph("Effort: " + esc(f"{it['effort']}. {it['effort_reason']}"), small),
            Paragraph("Assumptions: " + "; ".join(
                esc(f"{a['label']} {a['value']} ({a['source']})") for a in it["assumptions"]
            ) + ".", small),
            Spacer(1, 6),
        ]
        story.append(KeepTogether(block))
    visits = result.get("return_visits") or []
    if visits:
        story.append(Paragraph("Time between visits, not a queue", h2))
        story.append(Paragraph(
            esc(result.get("return_visit_note") or "")
            + (
                " These hand-offs are included in the ranking above because the report was made with them switched on."
                if result.get("include_return_visits")
                else " These hand-offs are not in the ranking or the totals above."
            ),
            body,
        ))
        for v in visits:
            story.append(Paragraph(
                esc(f'"{v["source_activity"]}" to "{v["activity"]}". {v["why"]}')
                + (f" <i>{esc(v['reason'])}.</i>" if v.get("reason") else ""),
                small,
            ))
    endings = result.get("case_endings") or []
    if endings:
        story.append(Paragraph(esc(result.get("case_ending_label") or "Time until the case ends"), h2))
        story.append(Paragraph(
            esc(result.get("case_ending_note") or "")
            + (
                " These waits are included in the ranking above because the report was made with them switched on."
                if result.get("include_case_endings")
                else " These waits are not in the ranking or the totals above."
            ),
            body,
        ))
        for v in endings:
            story.append(Paragraph(esc(f'"{v["source_activity"]}" to "{v["activity"]}". {v["why"]}'), small))
    routine = result.get("routine_repeats") or []
    if routine:
        story.append(Paragraph("Repeated by design, not rework", h2))
        story.append(Paragraph(
            esc(result.get("routine_repeat_note") or "")
            + (
                " They are counted as rework above because the report was made with them switched on."
                if result.get("include_routine_repeats")
                else " They are not in the ranking or the totals above."
            ),
            body,
        ))
        for r in routine:
            story.append(Paragraph(
                esc(f'"{r["activity"]}". {r["why"]}') + (f" <i>{esc(r['reason'])}</i>" if r.get("reason") else ""),
                small,
            ))
    if result["skipped"]:
        story.append(Paragraph("Left out", h2))
        for s in result["skipped"]:
            story.append(Paragraph(esc(s["reason"]), body))

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=landscape(A4),
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
        title=f"Blueprint, {event_log.name}", author="FlowMiner",
    )
    await _run_in_thread(doc.build, story)
    buf.seek(0)
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in _file_stem(event_log.name or "log"))[:60]
    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="blueprint_{safe}.pdf"'},
    )
