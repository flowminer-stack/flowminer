import enum
import uuid

from sqlalchemy import BigInteger, Boolean, Column, DateTime, Enum as SQLEnum, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base


class UserRole(str, enum.Enum):
    admin = "admin"
    analyst = "analyst"
    viewer = "viewer"


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    full_name = Column(String, nullable=False)
    role = Column(SQLEnum(UserRole), default=UserRole.analyst, nullable=False)
    team_id = Column(UUID(as_uuid=True), ForeignKey("teams.id"), nullable=True)
    is_active = Column(Boolean, default=True)
    # TOTP MFA secret (base32). Null means MFA is disabled for this user.
    mfa_secret = Column(String, nullable=True)
    # The 30 s TOTP step of the last code accepted. A code from this step or
    # an earlier one is refused, so each code works once.
    mfa_last_step = Column(BigInteger, nullable=True)
    # Whether the user has completed email verification. Default True so
    # existing accounts don't get locked out by the new flow.
    email_verified = Column(Boolean, default=True, nullable=False, server_default="true")
    # Pending-activation support (managed-cloud bootstrap + self-host operators):
    # a user can be created inactive with a hashed, single-use, expiring
    # activation token. POST /auth/activate sets the password and clears these.
    # Only the SHA-256 hash of the raw token is ever stored.
    activation_token_hash = Column(String, nullable=True, index=True)
    activation_token_expires_at = Column(DateTime(timezone=True), nullable=True)
    # When the password last changed. A session token issued before this
    # moment is refused, so changing or resetting the password signs out
    # every other session (X-011).
    password_changed_at = Column(DateTime(timezone=True), nullable=True)
    # The OIDC identity this account is linked to: the provider's issuer and
    # the user's subject id there. SSO finds the account by this pair once
    # it is linked, not by the email claim (X-010).
    sso_issuer = Column(String, nullable=True)
    sso_subject = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("uq_users_sso_identity", "sso_issuer", "sso_subject", unique=True),
    )

    # Relationships
    team = relationship("Team", back_populates="members")
    projects = relationship("Project", back_populates="creator")

    @property
    def mfa_enabled(self) -> bool:
        return bool(self.mfa_secret)

    @property
    def invite_pending(self) -> bool:
        """An invited (or bootstrap) account that hasn't set its password yet."""
        return bool(self.activation_token_hash) and not self.is_active


# One account per mailbox, whatever the case of the address (X-014). The API
# stores new addresses lowercased. Migration c1d2e3f4a5b6 creates this index
# unless two existing accounts differ only in case; it logs those instead.
Index("uq_users_email_lower", func.lower(User.email), unique=True)
