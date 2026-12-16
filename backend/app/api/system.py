"""System info endpoints.

``GET /api/v1/system/version`` is public and unauthenticated — the managed-cloud
fleet upgrader and reconciler poll it to confirm which image a running instance
is on (plan §9.3).

``GET /api/v1/system/capabilities`` is read-only and needs a signed-in user. It
tells the UI which optional server features are set up, so a page can warn
before the user relies on one that does nothing.
"""

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.config import settings
from app.models import User

router = APIRouter()


@router.get("/version")
async def version() -> dict:
    # version and image_tag are the same here: the image bakes FLOWMINER_VERSION
    # from its release tag, which is exactly the deployed image tag.
    return {"version": settings.APP_VERSION, "image_tag": settings.APP_VERSION}


def email_configured() -> bool:
    """True when the server can send mail.

    Mirrors the scheduled-report worker, which writes the message to a local
    outbox file instead of sending it when the host is empty or ``localhost``
    and no SMTP user is set.
    """
    host = (settings.SMTP_HOST or "").strip()
    user = (getattr(settings, "SMTP_USER", "") or "").strip()
    return host not in ("", "localhost") or bool(user)


@router.get("/capabilities")
async def capabilities(_user: User = Depends(get_current_user)) -> dict:
    return {"email_configured": email_configured()}
