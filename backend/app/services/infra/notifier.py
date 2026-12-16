"""
Notifier: delivers alert notifications via email, webhook, or Slack.
"""

import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.services.infra.url_guard import UnsafeUrlError, public_client, validate_public_url

logger = logging.getLogger(__name__)


# ─── Who alert emails may go to (X-045) ──────────────────────────────────────
#
# Alert and action-rule emails carry a subject and body the alert's author
# chose. Sent to any address, that makes the instance a spam relay. They go
# only to people with an active account on this instance, and to addresses
# in the domains listed in ALERT_EMAIL_ALLOWED_DOMAINS. The alert routes
# check when an alert is saved; ``_send_email`` checks again before sending,
# which covers alerts saved earlier and action-rule emails.

_MAX_RECIPIENTS = 50


def normalise_email(address) -> str | None:
    """The lower-cased address, or None when it isn't one plain address."""
    if not isinstance(address, str):
        return None
    addr = address.strip().lower()
    if not addr or len(addr) > 254 or addr.count("@") != 1:
        return None
    if any(ch.isspace() or ch in ',;<>()"\\' for ch in addr) or not addr.isprintable():
        return None
    local, domain = addr.split("@")
    if not local or not domain or domain.startswith(".") or domain.endswith("."):
        return None
    return addr


def allowed_email_domains() -> set[str]:
    from app.config import settings

    raw = getattr(settings, "ALERT_EMAIL_ALLOWED_DOMAINS", "") or ""
    return {d.strip().lower().lstrip("@") for d in raw.split(",") if d.strip()}


def refused_recipients(addresses, user_emails) -> list[str]:
    """The addresses that are neither instance users nor in an allowed
    domain. ``user_emails`` holds the lower-cased emails of active users."""
    domains = allowed_email_domains()
    known = {e.lower() for e in user_emails}
    refused = []
    for raw in addresses or []:
        addr = normalise_email(raw)
        if addr is None:
            refused.append(str(raw))
        elif addr not in known and addr.split("@", 1)[1] not in domains:
            refused.append(addr)
    return refused


def _instance_user_emails_sync(addresses) -> set[str]:
    """Lower-cased emails of active users among ``addresses``."""
    from sqlalchemy import func, select

    from app.database import SessionLocal
    from app.models import User

    wanted = {a for a in (normalise_email(x) for x in addresses or []) if a}
    if not wanted:
        return set()
    with SessionLocal() as session:
        rows = session.execute(
            select(func.lower(User.email)).where(
                func.lower(User.email).in_(wanted), User.is_active.is_(True)
            )
        ).scalars().all()
    return set(rows)


def _safe_webhook_url(url: str | None, alert_id) -> str | None:
    """Run a user-supplied webhook URL through the SSRF guard. Returns
    the validated URL on success, ``None`` on failure (the caller logs
    and aborts delivery). This prevents an authenticated user from
    pointing a webhook at IMDS, internal Redis, or private RFC1918
    space via the alert config (security audit finding)."""
    if not url:
        return None
    try:
        return validate_public_url(url)
    except UnsafeUrlError as e:
        logger.error(
            "Refusing to deliver notification for alert %s: "
            "webhook URL failed SSRF validation: %s",
            alert_id, e,
        )
        return None


class Notifier:
    """Delivers alert notifications via email, webhook, or Slack."""

    def send(self, alert, evaluation_result: dict) -> None:
        """Route the notification to the appropriate channel.

        Args:
            alert:             Alert ORM instance.
            evaluation_result: Dict returned by AlertEvaluator.evaluate().
        """
        channel = (
            alert.notification_channel.value
            if hasattr(alert.notification_channel, "value")
            else str(alert.notification_channel)
        )

        if channel == "email":
            self._send_email(alert, evaluation_result)
        elif channel == "webhook":
            self._send_webhook(alert, evaluation_result)
        elif channel == "slack":
            self._send_slack(alert, evaluation_result)
        elif channel == "teams":
            self._send_teams(alert, evaluation_result)
        elif channel == "in_app":
            # In-app delivery is intentionally a no-op here.
            #
            # Two distinct in-app surfaces exist and each owns its own write:
            #   * Alerts  — rendered directly from the alerts table when the
            #               frontend polls (last_triggered / last_value), so no
            #               outbound send is needed; the row IS the notification.
            #   * Action rules — delivered as Task rows (the inbox) by the
            #               action engine (services/action_engine.dispatch_action
            #               -> notify_in_app/create_task/escalate), which owns the
            #               DB session + project_id required to insert a Task.
            #
            # The Notifier only receives (alert, result) and holds no session, so
            # it deliberately does not write here — doing so would duplicate the
            # action-engine Task logic without the project_id/session it needs.
            logger.debug(
                "Alert %s in_app channel: no outbound send (rendered from table)",
                alert.id,
            )
        else:
            logger.warning(
                "Alert %s has unknown notification channel: %s", alert.id, channel
            )

    # ------------------------------------------------------------------
    # Channel implementations
    # ------------------------------------------------------------------

    def _send_email(self, alert, result: dict) -> None:
        """Send an alert notification via SMTP."""
        from app.config import settings

        smtp_host = getattr(settings, "SMTP_HOST", "") or ""
        if not smtp_host.strip():
            logger.info(
                "Alert %s: skipping email — SMTP_HOST not configured",
                alert.id,
            )
            return

        recipients = list(alert.email_recipients or [])[:_MAX_RECIPIENTS]
        if not recipients:
            logger.warning("Alert %s has no email recipients configured", alert.id)
            return
        try:
            refused = set(refused_recipients(recipients, _instance_user_emails_sync(recipients)))
        except Exception as exc:
            logger.error("Alert %s: could not check email recipients, not sending: %s", alert.id, exc)
            return
        if refused:
            logger.warning(
                "Alert %s: not emailing %d address(es) outside this instance's users "
                "and ALERT_EMAIL_ALLOWED_DOMAINS", alert.id, len(refused),
            )
        recipients = [
            addr for addr in (normalise_email(r) for r in recipients)
            if addr and addr not in refused
        ]
        if not recipients:
            return

        status_label = "TRIGGERED" if result["triggered"] else "OK"
        subject = f"[FlowMiner Alert] {alert.name} \u2014 {status_label}"

        body = (
            f"Alert: {alert.name}\n"
            f"Status: {status_label}\n"
            f"Metric: {alert.metric}\n"
            f"Current Value: {result['current_value']:.4f}\n"
            f"Condition: {alert.condition.value if hasattr(alert.condition, 'value') else alert.condition}"
            f" {alert.threshold}\n"
            f"Message: {result['message']}\n"
            f"\n\u2014 FlowMiner Process Mining Platform\n"
        )

        try:
            msg = MIMEMultipart()
            msg["Subject"] = subject
            msg["From"] = getattr(settings, "SMTP_FROM", "alerts@flowminer.io")
            msg["To"] = ", ".join(recipients)
            msg.attach(MIMEText(body, "plain"))

            smtp_port = int(getattr(settings, "SMTP_PORT", 587))
            smtp_user = getattr(settings, "SMTP_USER", "")
            smtp_pass = getattr(settings, "SMTP_PASS", "")

            with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
                # Always STARTTLS unless the relay is local. Previously
                # STARTTLS only fired when both user+pass were set, so
                # an unauthenticated upstream relay would ship the
                # alert body over cleartext SMTP.
                if smtp_host not in ("localhost", "127.0.0.1"):
                    try:
                        server.starttls()
                    except smtplib.SMTPException as tls_exc:
                        logger.error(
                            "STARTTLS failed for alert %s on %s:%s — "
                            "refusing to send cleartext: %s",
                            alert.id, smtp_host, smtp_port, tls_exc,
                        )
                        return
                if smtp_user and smtp_pass:
                    server.login(smtp_user, smtp_pass)
                server.send_message(msg)

            logger.info(
                "Email sent for alert %s to %s", alert.id, recipients
            )
        except Exception as exc:
            logger.error(
                "Email delivery failed for alert %s: %s", alert.id, exc
            )

    def _send_webhook(self, alert, result: dict) -> None:
        """POST a JSON payload to the configured webhook URL."""
        url = _safe_webhook_url(alert.webhook_url, alert.id)
        if not url:
            return

        payload = {
            "alert_name": alert.name,
            "triggered": result["triggered"],
            "metric": alert.metric,
            "current_value": result["current_value"],
            "condition": (
                alert.condition.value
                if hasattr(alert.condition, "value")
                else str(alert.condition)
            ),
            "threshold": alert.threshold,
            "message": result["message"],
        }

        # Action-rule deliveries pass a duck-typed adapter carrying an
        # ``extra_payload`` dict (rule_id, case_id, event_log_id, case
        # metrics). Merge it so the receiver gets the full rule/case context
        # rather than just the alert-shaped fields. Real Alert ORM objects
        # have no ``extra_payload`` attribute, so getattr leaves them untouched.
        extra = getattr(alert, "extra_payload", None)
        if isinstance(extra, dict) and extra:
            payload.update(extra)

        try:
            with public_client(timeout=10) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
            logger.info("Webhook sent for alert %s to %s", alert.id, url)
        except Exception as exc:
            logger.error(
                "Webhook delivery failed for alert %s: %s", alert.id, exc
            )

    def _send_slack(self, alert, result: dict) -> None:
        """POST a message to a Slack incoming webhook URL."""
        url = _safe_webhook_url(alert.webhook_url, alert.id)
        if not url:
            return

        status_emoji = "\U0001f534" if result["triggered"] else "\U0001f7e2"  # red / green circle
        payload = {
            "text": (
                f"{status_emoji} *{alert.name}*\n{result['message']}"
            )
        }

        try:
            with public_client(timeout=10) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
            logger.info("Slack notification sent for alert %s", alert.id)
        except Exception as exc:
            logger.error(
                "Slack delivery failed for alert %s: %s", alert.id, exc
            )

    def _send_teams(self, alert, result: dict) -> None:
        """POST an Adaptive Card to a Microsoft Teams incoming webhook.

        The payload follows the Adaptive Card 1.4 spec — Teams renders
        title + facts + actions inline. Colors on the fact row (attention /
        good) come from the alert trigger state.
        """
        url = _safe_webhook_url(alert.webhook_url, alert.id)
        if not url:
            return

        triggered = result.get("triggered", False)
        color = "attention" if triggered else "good"
        payload = {
            "type": "message",
            "attachments": [
                {
                    "contentType": "application/vnd.microsoft.card.adaptive",
                    "content": {
                        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                        "type": "AdaptiveCard",
                        "version": "1.4",
                        "body": [
                            {
                                "type": "TextBlock",
                                "text": alert.name,
                                "weight": "Bolder",
                                "size": "Medium",
                                "color": color,
                            },
                            {
                                "type": "TextBlock",
                                "text": result.get("message", ""),
                                "wrap": True,
                            },
                            {
                                "type": "FactSet",
                                "facts": [
                                    {"title": "Metric", "value": str(getattr(alert, "metric", "") or "")},
                                    {"title": "Current", "value": str(result.get("current_value", ""))},
                                    {"title": "Threshold", "value": str(getattr(alert, "threshold_value", getattr(alert, "threshold", "")) or "")},
                                    {"title": "Status", "value": "TRIGGERED" if triggered else "OK"},
                                ],
                            },
                        ],
                    },
                }
            ],
        }

        try:
            with public_client(timeout=10) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
            logger.info("Teams notification sent for alert %s", alert.id)
        except Exception as exc:
            logger.error("Teams delivery failed for alert %s: %s", alert.id, exc)
