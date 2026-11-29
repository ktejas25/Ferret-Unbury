"""Email delivery service for OTP verification using SMTP, Resend, or console fallback."""
import html
import logging
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path
from typing import Tuple

import httpx

from app.config import settings

logger = logging.getLogger("file_archaeologist.email")


class EmailDeliveryError(Exception):
    """Raised when an email provider fails to send a message."""


class EmailService:
    """Renders HTML + plain-text OTP emails and dispatches them via configured provider."""

    def _render_otp_templates(
        self,
        full_name: str,
        otp_code: str,
        expires_minutes: int,
    ) -> Tuple[str, str, str]:
        subject = f"{settings.APP_NAME} — Your verification code"
        safe_name = html.escape(full_name or "there")
        safe_app = html.escape(settings.APP_NAME)
        safe_code = html.escape(otp_code)

        plain_text = (
            f"Hello {full_name or 'there'},\n\n"
            f"Your {settings.APP_NAME} verification code is: {otp_code}\n\n"
            f"This code expires in {expires_minutes} minutes and can only be used once.\n"
            f"If you did not try to sign in, you can safely ignore this message.\n"
        )

        template_path = (
            Path(__file__).resolve().parent.parent
            / "templates"
            / "email"
            / "otp-verification.html"
        )
        if template_path.exists():
            raw_html = template_path.read_text(encoding="utf-8")
            html_body = (
                raw_html.replace("{{app_name}}", safe_app)
                .replace("{{full_name}}", safe_name)
                .replace("{{otp_code}}", safe_code)
                .replace("{{expires_minutes}}", str(expires_minutes))
            )
        else:
            html_body = (
                f"<html><body><h2>{safe_app} Verification Code</h2>"
                f"<p>Hello {safe_name},</p>"
                f"<p>Your verification code is: <strong>{safe_code}</strong></p>"
                f"<p>Expires in {expires_minutes} minutes.</p></body></html>"
            )

        return subject, plain_text, html_body

    def send_otp_email(
        self,
        to_email: str,
        otp_code: str,
        full_name: str = "",
        expires_minutes: int = 5,
    ) -> None:
        """Send an OTP verification email via the configured EMAIL_PROVIDER."""
        subject, plain_text, html_body = self._render_otp_templates(
            full_name=full_name,
            otp_code=otp_code,
            expires_minutes=expires_minutes,
        )
        provider = (settings.EMAIL_PROVIDER or "console").strip().lower()

        if provider == "smtp":
            self._send_via_smtp(to_email, subject, plain_text, html_body)
        elif provider == "resend":
            self._send_via_resend(to_email, subject, plain_text, html_body)
        elif provider == "console":
            # Development-only provider for local testing without external SMTP/API credentials.
            logger.info("[DEV EMAIL CONSOLE] To=%s Subject=%s OTP=%s", to_email, subject, otp_code)
            print(f"[DEV EMAIL CONSOLE] OTP for {to_email}: {otp_code} (expires in {expires_minutes}m)")
        else:
            raise EmailDeliveryError(f"Unsupported EMAIL_PROVIDER: {provider}")

    def _send_via_smtp(self, to_email: str, subject: str, plain_text: str, html_body: str) -> None:
        if not settings.SMTP_HOST:
            raise EmailDeliveryError("SMTP_HOST is not configured")

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = settings.EMAIL_FROM
        msg["To"] = to_email
        msg.set_content(plain_text)
        msg.add_alternative(html_body, subtype="html")

        try:
            if settings.SMTP_PORT == 465 and not settings.SMTP_USE_TLS:
                ctx = ssl.create_default_context()
                with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, context=ctx, timeout=15) as server:
                    if settings.SMTP_USER:
                        server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
                    if settings.SMTP_USE_TLS:
                        ctx = ssl.create_default_context()
                        server.starttls(context=ctx)
                    if settings.SMTP_USER:
                        server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                    server.send_message(msg)
        except Exception as exc:
            logger.error("SMTP delivery failed for %s: %s", to_email, exc)
            raise EmailDeliveryError("Failed to deliver verification email via SMTP") from exc

    def _send_via_resend(self, to_email: str, subject: str, plain_text: str, html_body: str) -> None:
        if not settings.RESEND_API_KEY:
            raise EmailDeliveryError("RESEND_API_KEY is not configured")

        try:
            resp = httpx.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {settings.RESEND_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": settings.EMAIL_FROM,
                    "to": [to_email],
                    "subject": subject,
                    "text": plain_text,
                    "html": html_body,
                },
                timeout=15.0,
            )
            if resp.status_code >= 400:
                logger.error("Resend API error %s: %s", resp.status_code, resp.text)
                raise EmailDeliveryError("Failed to deliver verification email via Resend")
        except EmailDeliveryError:
            raise
        except Exception as exc:
            logger.error("Resend request failed for %s: %s", to_email, exc)
            raise EmailDeliveryError("Failed to deliver verification email via Resend") from exc


email_service = EmailService()
