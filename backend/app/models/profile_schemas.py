"""Pydantic schemas for User Profile, Security, Preferences, Sessions, and Account Activity."""
from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class FullUserProfile(BaseModel):
    id: int
    email: str
    full_name: str
    username: Optional[str] = None
    role: str = "member"
    is_active: bool = True
    email_verified: bool = True
    email_verified_at: Optional[datetime] = None
    auth_provider: str = "local"
    has_password: bool = True
    avatar_url: Optional[str] = None
    phone_number: Optional[str] = None
    date_of_birth: Optional[date] = None
    country: Optional[str] = None
    timezone: str = "UTC"
    bio: Optional[str] = None
    otp_login_enabled: bool = True
    two_factor_enabled: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    last_login_at: Optional[datetime] = None
    last_login_ip: Optional[str] = None
    last_profile_update_at: Optional[datetime] = None


class UpdatePersonalInfoRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    username: Optional[str] = Field(default=None, max_length=64)
    phone_number: Optional[str] = Field(default=None, max_length=32)
    date_of_birth: Optional[date] = None
    country: Optional[str] = Field(default=None, max_length=100)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    bio: Optional[str] = Field(default=None, max_length=1000)


class UsernameAvailabilityResponse(BaseModel):
    username: str
    available: bool
    message: str


class EmailChangeRequest(BaseModel):
    new_email: str = Field(..., min_length=3, max_length=255)
    current_password: Optional[str] = Field(default=None, max_length=72)


class EmailChangeConfirmRequest(BaseModel):
    challenge_token: str = Field(..., min_length=16, max_length=256)
    code: str = Field(..., min_length=6, max_length=6)


class EmailChangeResendRequest(BaseModel):
    challenge_token: str = Field(..., min_length=16, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: Optional[str] = Field(default=None, max_length=72)
    new_password: str = Field(..., min_length=8, max_length=72)
    confirm_password: str = Field(..., min_length=8, max_length=72)
    revoke_other_sessions: bool = True


class OtpSecuritySettingsRequest(BaseModel):
    otp_login_enabled: bool
    current_password: Optional[str] = Field(default=None, max_length=72)


class TwoFactorSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str
    issuer: str = "Ferret-Unbury"
    account_email: str


class TwoFactorVerifyRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=6)


class TwoFactorDisableRequest(BaseModel):
    current_password: Optional[str] = Field(default=None, max_length=72)
    code: Optional[str] = Field(default=None, min_length=6, max_length=6)


class SessionItem(BaseModel):
    id: int
    is_current: bool = False
    ip_address: Optional[str] = None
    device_summary: str
    user_agent: Optional[str] = None
    created_at: datetime
    last_active_at: Optional[datetime] = None
    expires_at: datetime


class SessionListResponse(BaseModel):
    sessions: List[SessionItem]
    total: int


class LogoutAllSessionsRequest(BaseModel):
    include_current: bool = True


class UserPreferences(BaseModel):
    language: str = "en"
    theme: Literal["light", "dark", "system"] = "dark"
    date_format: str = "YYYY-MM-DD"
    time_format: Literal["12h", "24h"] = "24h"
    timezone: str = "UTC"
    email_notifications: bool = True
    security_alerts: bool = True
    product_updates: bool = False
    default_dashboard_view: str = "overview"
    compact_mode: bool = False
    items_per_page: int = 24
    updated_at: Optional[datetime] = None


class UpdateUserPreferencesRequest(BaseModel):
    language: str = Field(default="en", min_length=2, max_length=16)
    theme: Literal["light", "dark", "system"] = "dark"
    date_format: Literal["YYYY-MM-DD", "MM/DD/YYYY", "DD/MM/YYYY", "MMM D, YYYY"] = "YYYY-MM-DD"
    time_format: Literal["12h", "24h"] = "24h"
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    email_notifications: bool = True
    security_alerts: bool = True
    product_updates: bool = False
    default_dashboard_view: Literal["overview", "search", "documents", "assistant", "analytics"] = "overview"
    compact_mode: bool = False
    items_per_page: int = Field(default=24, ge=12, le=100)


class AccountActivityItem(BaseModel):
    id: int
    event_type: str
    category: str
    description: str
    ip_address: Optional[str] = None
    device_summary: str
    metadata: Optional[Dict[str, Any]] = None
    created_at: datetime


class AccountActivityResponse(BaseModel):
    items: List[AccountActivityItem]
    total: int
    page: int
    page_size: int
    total_pages: int


class DeleteAccountRequest(BaseModel):
    confirmation_text: str = Field(..., min_length=1, max_length=32)
    current_password: Optional[str] = Field(default=None, max_length=72)
