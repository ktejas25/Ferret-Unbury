"""Pydantic schemas for authentication, OTP verification, Google OAuth, and Drive uploads."""
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field


class SignupRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=8, max_length=72)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=72)


class OtpChallengeResponse(BaseModel):
    ok: bool = True
    requires_otp: bool = True
    challenge_token: str
    email: str
    expires_in_seconds: int
    resend_cooldown_seconds: int
    delivery_mode: str = "email"
    message: str


class OtpVerifyRequest(BaseModel):
    challenge_token: str = Field(..., min_length=16, max_length=256)
    code: str = Field(..., min_length=6, max_length=6)


class OtpResendRequest(BaseModel):
    challenge_token: str = Field(..., min_length=16, max_length=256)


class UserProfile(BaseModel):
    id: int
    email: str
    full_name: str
    username: Optional[str] = None
    role: str = "member"
    email_verified: bool = True
    avatar_url: Optional[str] = None
    timezone: str = "UTC"
    created_at: Optional[datetime] = None


class AuthSessionResponse(BaseModel):
    authenticated: bool = True
    user: UserProfile
    csrf_token: str
    message: Optional[str] = None


class SessionStatusResponse(BaseModel):
    authenticated: bool = False
    user: Optional[UserProfile] = None
    csrf_token: Optional[str] = None


class GoogleOAuthStartResponse(BaseModel):
    auth_url: str


class DriveQuotaInfo(BaseModel):
    limit_bytes: Optional[int] = None
    usage_bytes: int = 0
    usage_in_drive_bytes: int = 0
    usage_in_trash_bytes: int = 0
    free_bytes: Optional[int] = None
    unlimited: bool = False


class GoogleConnectionStatusResponse(BaseModel):
    connected: bool
    status: str  # connected | revoked | expired | disconnected
    google_account_email: Optional[str] = None
    scopes: List[str] = Field(default_factory=list)
    connected_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    needs_reconnect: bool = False
    error_message: Optional[str] = None
    quota: Optional[DriveQuotaInfo] = None


class DriveFolderItem(BaseModel):
    id: str
    name: str
    is_default: bool = False
    created_time: Optional[str] = None


class CreateDriveFolderRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    parent_id: Optional[str] = None


class DriveUploadRequest(BaseModel):
    file_ids: List[int] = Field(..., min_length=1, max_length=50)
    folder_id: Optional[str] = None
    folder_name: Optional[str] = Field(default=None, max_length=120)


class DriveUploadFileResult(BaseModel):
    file_id: int
    filename: str
    size_bytes: int
    status: str  # succeeded | failed
    drive_file_id: Optional[str] = None
    drive_folder_id: Optional[str] = None
    drive_folder_name: Optional[str] = None
    web_view_link: Optional[str] = None
    error_message: Optional[str] = None


class DriveUploadResponse(BaseModel):
    ok: bool
    results: List[DriveUploadFileResult]
    succeeded_count: int
    failed_count: int


class DriveUploadAuditItem(BaseModel):
    id: int
    file_id: Optional[int] = None
    filename: str
    mime_type: Optional[str] = None
    size_bytes: int
    drive_folder_id: Optional[str] = None
    drive_folder_name: Optional[str] = None
    drive_file_id: Optional[str] = None
    status: str
    error_message: Optional[str] = None
    created_at: datetime


class DriveClientConfigResponse(BaseModel):
    default_folder_name: str
    max_file_size_bytes: int
    blocked_extensions: List[str]
    picker_enabled: bool = False
    picker_api_key: Optional[str] = None
    google_client_id: Optional[str] = None
