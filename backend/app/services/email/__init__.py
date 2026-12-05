"""Ferret-Unbury centralized transactional email service package."""
from app.services.email.base import BaseEmailProvider, EmailDeliveryError, EmailPayload
from app.services.email.email_service import EmailService, email_service
from app.services.email.email_templates import EmailTemplates
from app.services.email.smtp_provider import SmtpEmailProvider

__all__ = [
    "BaseEmailProvider",
    "EmailDeliveryError",
    "EmailPayload",
    "EmailService",
    "EmailTemplates",
    "SmtpEmailProvider",
    "email_service",
]
