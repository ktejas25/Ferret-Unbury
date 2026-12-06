"""Centralized, provider-independent transactional email delivery service."""
import re
from typing import Any, Dict, Optional, Tuple

from app.config import settings
from app.services.email.base import BaseEmailProvider, EmailDeliveryError, EmailPayload
from app.services.email.email_templates import EmailTemplates
from app.services.email.smtp_provider import SmtpEmailProvider

_RECIPIENT_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


class EmailService:
    """Renders branded HTML/plain-text templates and dispatches emails through pluggable providers."""

    def __init__(self, templates: Optional[EmailTemplates] = None) -> None:
        self.templates = templates or EmailTemplates()
        self._providers: Dict[str, BaseEmailProvider] = {}
        self.register_provider(SmtpEmailProvider())

    def register_provider(self, provider: BaseEmailProvider) -> None:
        """Register or replace an email provider adapter."""
        self._providers[provider.name.strip().lower()] = provider

    def get_effective_provider(self) -> str:
        raw = (settings.EMAIL_PROVIDER or "smtp").strip().lower()
        if not raw:
            return "smtp"
        candidates = [part.strip() for part in raw.split(",") if part.strip()]
        if not candidates:
            return "smtp"
        for candidate in candidates:
            mapped = "smtp" if candidate == "console" else candidate
            if mapped in self._providers:
                return mapped
        return raw

    def _effective_from_address(self, provider: Optional[str] = None) -> str:
        active_provider = provider or self.get_effective_provider()
        raw_from = settings.EMAIL_FROM
        if not raw_from or not raw_from.strip():
            raise EmailDeliveryError("EMAIL_FROM is not configured")

        from_addr = raw_from.strip()
        smtp_user = (settings.SMTP_USERNAME or settings.SMTP_USER or "").strip()
        if active_provider == "smtp" and from_addr.endswith(".local"):
            if smtp_user and "@" in smtp_user:
                return smtp_user
        return from_addr

    def _validate_recipient(self, to_email: str) -> str:
        cleaned = (to_email or "").strip()
        if not cleaned or len(cleaned) > 255 or not _RECIPIENT_RE.match(cleaned):
            raise EmailDeliveryError("Recipient email address is invalid")
        return cleaned

    def _render_otp_templates(
        self,
        full_name: str,
        otp_code: str,
        expires_minutes: int,
    ) -> Tuple[str, str, str]:
        return self.templates.render_otp(
            otp_code=otp_code,
            expires_minutes=expires_minutes,
            full_name=full_name,
        )

    def send_email(
        self,
        to_email: str,
        subject: str,
        html_body: str = "",
        plain_text: Optional[str] = None,
        template_name: Optional[str] = None,
        template_vars: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Send a transactional email directly or from a named Jinja2 template."""
        recipient = self._validate_recipient(to_email)

        if template_name:
            rendered_subject, rendered_text, rendered_html = self.templates.render(template_name, template_vars)
            final_subject = subject or rendered_subject
            final_text = plain_text if plain_text is not None else rendered_text
            final_html = html_body or rendered_html
        else:
            final_subject = (subject or "").strip()
            final_html = html_body
            final_text = plain_text if plain_text is not None else html_body

        if not final_subject:
            raise EmailDeliveryError("Email subject cannot be empty")
        if not final_html and not final_text:
            raise EmailDeliveryError("Email content cannot be empty")

        provider_name = self.get_effective_provider()
        provider = self._providers.get(provider_name)
        if not provider:
            raise EmailDeliveryError(f"Unsupported EMAIL_PROVIDER: {provider_name}")

        payload = EmailPayload(
            to_email=recipient,
            from_address=self._effective_from_address(provider=provider_name),
            subject=final_subject,
            plain_text=final_text,
            html_body=final_html,
        )
        provider.send(payload)
        return provider_name

    def send_otp_email(
        self,
        to_email: str,
        otp_code: str,
        full_name: str = "",
        expires_minutes: Optional[int] = None,
    ) -> str:
        effective_minutes = expires_minutes if expires_minutes is not None else settings.OTP_EXPIRY_MINUTES
        subject, plain_text, html_body = self.templates.render_otp(
            otp_code=otp_code,
            expires_minutes=effective_minutes,
            full_name=full_name,
        )
        return self.send_email(
            to_email=to_email,
            subject=subject,
            html_body=html_body,
            plain_text=plain_text,
        )

    def send_welcome_email(self, to_email: str, full_name: str = "") -> str:
        subject, plain_text, html_body = self.templates.render_welcome(full_name=full_name)
        return self.send_email(to_email=to_email, subject=subject, html_body=html_body, plain_text=plain_text)

    def send_password_reset_email(
        self,
        to_email: str,
        reset_url: str,
        expires_minutes: int = 15,
        full_name: str = "",
    ) -> str:
        subject, plain_text, html_body = self.templates.render_password_reset(
            reset_url=reset_url,
            expires_minutes=expires_minutes,
            full_name=full_name,
        )
        return self.send_email(to_email=to_email, subject=subject, html_body=html_body, plain_text=plain_text)

    def send_security_alert_email(
        self,
        to_email: str,
        login_time: str,
        device_info: str = "",
        full_name: str = "",
    ) -> str:
        subject, plain_text, html_body = self.templates.render_security_alert(
            login_time=login_time,
            device_info=device_info,
            full_name=full_name,
        )
        return self.send_email(to_email=to_email, subject=subject, html_body=html_body, plain_text=plain_text)

    def send_google_drive_connected_email(
        self,
        to_email: str,
        google_account_email: str = "",
        full_name: str = "",
    ) -> str:
        subject, plain_text, html_body = self.templates.render_google_drive_connected(
            google_account_email=google_account_email,
            full_name=full_name,
        )
        return self.send_email(to_email=to_email, subject=subject, html_body=html_body, plain_text=plain_text)

    def check_provider_connectivity(self) -> Dict[str, Any]:
        provider_name = self.get_effective_provider()
        provider = self._providers.get(provider_name)
        if not provider:
            raise EmailDeliveryError(f"Unsupported EMAIL_PROVIDER: {provider_name}")
        return provider.check_connectivity()


email_service = EmailService()
