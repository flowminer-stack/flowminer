"""
Alert management router: CRUD operations and manual alert testing.
"""

import asyncio
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Alert, AlertCondition, NotificationChannel, User
from app.schemas.alert import AlertCreate, AlertResponse, AlertUpdate
from app.api.deps import assert_event_log_in_project, assert_project_access, get_current_active_user
from app.services.alert_evaluator import AlertEvaluator
from app.services.infra.notifier import Notifier
from app.services.infra.url_guard import UnsafeUrlError, validate_public_url
from app.services.mining_engine import mining_engine

logger = logging.getLogger(__name__)

router = APIRouter()

alert_evaluator = AlertEvaluator()
notifier = Notifier()


def _channel_value(alert) -> str:
    """Normalise the alert's notification channel to its string value."""
    ch = alert.notification_channel
    return ch.value if hasattr(ch, "value") else str(ch)


def _check_channel_ready(alert) -> tuple[bool, str | None]:
    """Verify the alert's channel is configured well enough to deliver.

    Returns ``(ready, reason)``. ``reason`` is a human message explaining why
    delivery cannot succeed when ``ready`` is ``False`` — used so the /test
    endpoint can report an honest failure instead of a silent no-op (the
    Notifier transports swallow their own exceptions and return ``None``).
    """
    from app.config import settings

    channel = _channel_value(alert)

    if channel == "email":
        smtp_host = (getattr(settings, "SMTP_HOST", "") or "").strip()
        if not smtp_host:
            return False, "SMTP is not configured on this server, so the email could not be sent."
        if not (alert.email_recipients or []):
            return False, "No email recipients are configured for this alert."
        return True, None

    if channel in ("webhook", "slack", "teams"):
        if not (alert.webhook_url or "").strip():
            return False, f"No {channel} URL is configured for this alert."
        return True, None

    if channel == "in_app":
        # In-app alerts have no outbound transport — the alert row itself is
        # the notification, so a test is always deliverable.
        return True, None

    return False, f"Unknown notification channel: {channel}."


async def _check_recipients(recipients: list[str] | None, db: AsyncSession) -> list[str]:
    """Return the normalised recipient list, or refuse addresses that are
    neither users of this instance nor in ALERT_EMAIL_ALLOWED_DOMAINS (X-045).

    The notifier checks again before each send, so alerts saved before this
    check existed can't mail arbitrary addresses either.
    """
    from sqlalchemy import func

    from app.services.infra.notifier import normalise_email, refused_recipients

    recipients = [r for r in (recipients or []) if isinstance(r, str) and r.strip()]
    if len(recipients) > 50:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="An alert can email at most 50 people.",
        )
    wanted = {a for a in (normalise_email(r) for r in recipients) if a}
    known: set[str] = set()
    if wanted:
        rows = await db.execute(
            select(func.lower(User.email)).where(
                func.lower(User.email).in_(wanted), User.is_active.is_(True)
            )
        )
        known = set(rows.scalars().all())
    refused = refused_recipients(recipients, known)
    if refused:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Alerts can only email people who have an account here, or addresses "
                "in a domain your admin has allowed. Not allowed: " + ", ".join(refused[:10])
            ),
        )
    return [normalise_email(r) for r in recipients]


async def _check_webhook_url(url: str | None) -> None:
    """Refuse a webhook URL that points at a private or internal address.

    The notifier checks the URL again before every send and connects only to
    the address it approved. Checking here as well turns a URL that could
    never be delivered into an error the user sees when they save it. A name
    that doesn't resolve yet is accepted; the send-time check covers it.
    """
    if not url or not url.strip():
        return
    try:
        await asyncio.to_thread(validate_public_url, url.strip(), allow_unresolved=True)
    except UnsafeUrlError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The webhook URL must be a public http or https address.",
        ) from None


@router.get("", response_model=list[AlertResponse])
async def list_alerts(
    project_id: UUID | None = Query(default=None, description="Filter by project ID"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """List alerts, optionally filtered by project ID."""
    if project_id is not None:
        await assert_project_access(project_id, db, current_user)
    query = select(Alert)
    if project_id is not None:
        query = query.where(Alert.project_id == project_id)
    else:
        from app.models import Project, UserRole
        if current_user.role != UserRole.admin:
            accessible = select(Project.id).where(
                (Project.created_by == current_user.id)
                | (
                    (Project.team_id.is_not(None))
                    & (Project.team_id == current_user.team_id)
                )
            )
            query = query.where(Alert.project_id.in_(accessible))
    query = query.order_by(Alert.created_at.desc()).limit(limit).offset(offset)

    result = await db.execute(query)
    alerts = result.scalars().all()
    return alerts


@router.post("", response_model=AlertResponse, status_code=status.HTTP_201_CREATED)
async def create_alert(
    body: AlertCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Create a new alert."""
    await assert_project_access(body.project_id, db, current_user)
    # The log must be one the caller can open, in the alert's own project.
    await assert_event_log_in_project(body.event_log_id, body.project_id, db, current_user)

    # Validate condition enum
    try:
        condition_enum = AlertCondition(body.condition)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid condition: {body.condition}. "
            f"Must be one of: gt, lt, eq, gte, lte",
        )

    # Validate notification channel enum
    try:
        channel_enum = NotificationChannel(body.notification_channel)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid notification_channel: {body.notification_channel}. "
            f"Must be one of: email, webhook, slack",
        )

    await _check_webhook_url(body.webhook_url)
    recipients = await _check_recipients(body.email_recipients, db)

    alert = Alert(
        project_id=body.project_id,
        event_log_id=body.event_log_id,
        name=body.name,
        metric=body.metric,
        condition=condition_enum,
        threshold=body.threshold,
        notification_channel=channel_enum,
        webhook_url=body.webhook_url,
        email_recipients=recipients,
        created_by=current_user.id,
    )
    db.add(alert)
    await db.commit()
    await db.refresh(alert)
    return alert


@router.get("/{alert_id}", response_model=AlertResponse)
async def get_alert(
    alert_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Get an alert by ID."""
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()
    if alert is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found"
        )
    await assert_project_access(alert.project_id, db, current_user)
    return alert


@router.put("/{alert_id}", response_model=AlertResponse)
async def update_alert(
    alert_id: UUID,
    body: AlertUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Update an alert's configuration."""
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()
    if alert is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found"
        )
    await assert_project_access(alert.project_id, db, current_user)

    if body.name is not None:
        alert.name = body.name
    if body.metric is not None:
        alert.metric = body.metric
    if body.condition is not None:
        try:
            alert.condition = AlertCondition(body.condition)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid condition: {body.condition}",
            )
    if body.threshold is not None:
        alert.threshold = body.threshold
    if body.is_active is not None:
        alert.is_active = body.is_active
    if body.notification_channel is not None:
        try:
            alert.notification_channel = NotificationChannel(body.notification_channel)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid notification_channel: {body.notification_channel}",
            )
    if body.webhook_url is not None:
        await _check_webhook_url(body.webhook_url)
        alert.webhook_url = body.webhook_url
    if body.email_recipients is not None:
        alert.email_recipients = await _check_recipients(body.email_recipients, db)

    await db.commit()
    await db.refresh(alert)
    return alert


@router.delete("/{alert_id}", status_code=status.HTTP_200_OK)
async def delete_alert(
    alert_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Delete an alert."""
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()
    if alert is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found"
        )
    await assert_project_access(alert.project_id, db, current_user)

    await db.delete(alert)
    await db.commit()

    return {"detail": "Alert deleted", "alert_id": str(alert_id)}


@router.post("/{alert_id}/test")
async def test_alert(
    alert_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Send a test notification through the alert's configured channel.

    Loads the associated event log, evaluates the metric so the test payload
    carries a realistic value, then attempts to *deliver* a test notification.
    The response reports whether the notification delivery succeeded
    (``success``) along with a human-readable ``message`` — it does NOT report
    whether the alert condition would currently trigger. No state is persisted.
    """
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()
    if alert is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found"
        )
    await assert_project_access(alert.project_id, db, current_user)

    # Load the associated event log. Re-check it: alerts saved before create
    # validated the log may still point at another tenant's log.
    event_log = await assert_event_log_in_project(
        alert.event_log_id, alert.project_id, db, current_user
    )

    if not event_log.case_id_column:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Event log column mapping not set",
        )

    if not event_log.file_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event log file not found",
        )

    try:
        df = mining_engine.load_event_log(
            file_path=event_log.file_path,
            case_id_col=event_log.case_id_column,
            activity_col=event_log.activity_column,
            timestamp_col=event_log.timestamp_column,
            resource_col=event_log.resource_column,
            cost_col=event_log.cost_column,
        )
        evaluation = alert_evaluator.evaluate(alert, df)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        )
    except Exception as e:
        logger.error(f"Alert test failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Alert evaluation failed: {str(e)}",
        )

    channel = _channel_value(alert)

    # Decide whether the channel can actually deliver before attempting a send;
    # the Notifier transports swallow their own exceptions and return None, so
    # we gate on configuration to report an honest success/failure to the user.
    ready, reason = _check_channel_ready(alert)
    if not ready:
        return {
            "success": False,
            "message": reason or "Notification could not be delivered.",
        }

    # Build a clearly-marked test payload so the recipient knows this is a drill.
    test_result = {
        "triggered": True,
        "current_value": evaluation.get("current_value", 0.0),
        "message": (
            f"This is a TEST notification from FlowMiner for alert "
            f"\"{alert.name}\". {evaluation.get('message', '')}"
        ).strip(),
    }

    try:
        # Notifier transports are synchronous & blocking (smtplib / httpx);
        # run them off the event loop so the request doesn't stall.
        await asyncio.to_thread(notifier.send, alert, test_result)
    except Exception as e:
        logger.error("Alert test delivery failed for %s: %s", alert_id, e, exc_info=True)
        return {
            "success": False,
            "message": f"Test notification delivery failed: {e}",
        }

    if channel == "in_app":
        message = (
            f"Test ready: the in-app alert \"{alert.name}\" will surface here "
            f"when its condition is met."
        )
    else:
        message = f"Test notification sent via {channel} for \"{alert.name}\"."

    return {"success": True, "message": message}
