from datetime import datetime
from uuid import UUID

import email_validator
from pydantic import BaseModel, ConfigDict, EmailStr, Field

# Self-hosted installs often run on an intranet with addresses such as
# name@corp.local, and staging servers use .test. email-validator refuses
# those special-use names by default, which would stop such a team from
# registering or being invited. The list is the library's documented knob;
# the other special-use names (.localhost, .onion, .invalid, .arpa) stay out.
for _name in ("local", "test"):
    if _name in email_validator.SPECIAL_USE_DOMAIN_NAMES:
        email_validator.SPECIAL_USE_DOMAIN_NAMES.remove(_name)


class UserCreate(BaseModel):
    # A real address, stored lowercased (X-014).
    email: EmailStr = Field(..., description="User email address")
    password: str = Field(..., min_length=8, description="User password (min 8 chars)")
    full_name: str = Field(..., min_length=1, description="User full name")
    # Role is intentionally NOT accepted at registration. A new account gets
    # the role an admin chose for self-registration (viewer unless changed),
    # or admin when it is the first account on a new install. Accepting a
    # role here would let anyone make themselves admin.


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, description="Updated full name")
    email: EmailStr | None = Field(default=None, description="Updated email")
    role: str | None = Field(default=None, description="Updated role")
    is_active: bool | None = Field(default=None, description="Whether user is active")
    # Changing your own email needs your password (X-014).
    current_password: str | None = Field(
        default=None, description="Current password, required to change your own email"
    )


class PasswordChange(BaseModel):
    current_password: str = Field(..., description="Current password for verification")
    new_password: str = Field(..., min_length=10, description="New password (min 10 chars)")


class UserResponse(BaseModel):
    id: UUID
    email: str
    full_name: str
    role: str
    team_id: UUID | None = None
    is_active: bool
    created_at: datetime
    email_verified: bool = True
    mfa_enabled: bool = False
    # Invited, and hasn't set a password yet.
    invite_pending: bool = False

    model_config = ConfigDict(from_attributes=True)


class UserLogin(BaseModel):
    email: str = Field(..., description="User email address")
    password: str = Field(..., description="User password")
    mfa_code: str | None = Field(
        default=None, description="Current 6-digit TOTP code, required when MFA is on"
    )


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ActivateRequest(BaseModel):
    token: str = Field(..., description="Raw single-use activation token from the email link")
    password: str = Field(..., min_length=1, description="Password to set (policy enforced server-side)")


class TokenPayload(BaseModel):
    sub: str
    exp: int


class TeamCreate(BaseModel):
    name: str = Field(..., min_length=1, description="Team name")


class TeamResponse(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    member_count: int = 0

    model_config = ConfigDict(from_attributes=True)
