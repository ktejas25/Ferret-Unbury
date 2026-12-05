"""Backward-compatible re-export shim for the centralized email package."""
from app.services.email import (
    BaseEmailProvider,
    EmailDeliveryError,
    EmailPayload,
    EmailService,
    EmailTemplates,
    SmtpEmailProvider,
    email_service,
)

__all__ = [
    "BaseEmailProvider",
    "EmailDeliveryError",
    "EmailPayload",
    "EmailService",
    "EmailTemplates",
    "SmtpEmailProvider",
    "email_service",
]
