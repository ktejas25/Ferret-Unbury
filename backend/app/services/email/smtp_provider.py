"""SMTP / Gmail App Password STARTTLS email transport provider."""
import logging
import smtplib
import ssl
from email.message import EmailMessage
from typing import Any, Dict

from app.config import settings
from app.services.email.base import BaseEmailProvider, EmailDeliveryError, EmailPayload

logger = logging.getLogger("file_archaeologist.email.smtp")


class SmtpEmailProvider(BaseEmailProvider):
    """Standard SMTP/STARTTLS/SSL email transport provider (including Gmail SMTP)."""

    name = "smtp"

    def _resolve_connection_config(self) -> tuple[str, int, str, str, bool]:
        host = (settings.SMTP_HOST or "").strip()
        if not host:
            raise EmailDeliveryError("SMTP_HOST is not configured")

        port = settings.SMTP_PORT or 587
        username = (settings.SMTP_USERNAME or settings.SMTP_USER or "").strip()
        raw_password = settings.SMTP_PASSWORD or ""
        # Google displays 16-char App Passwords in four space-separated groups.
        password = raw_password.replace(" ", "") if ("gmail" in host.lower() and " " in raw_password) else raw_password

        if "gmail" in host.lower() and (not username or not password.strip()):
            raise EmailDeliveryError("SMTP_USERNAME and SMTP_PASSWORD (Gmail App Password) must be configured")
        if username and not password:
            raise EmailDeliveryError("SMTP_PASSWORD is not configured")

        use_tls = settings.SMTP_USE_TLS
        return host, port, username, password, use_tls

    def send(self, payload: EmailPayload) -> None:
        host, port, username, password, use_tls = self._resolve_connection_config()
        recipient_domain = payload.to_email.rsplit("@", 1)[-1] if "@" in payload.to_email else "unknown"

        msg = EmailMessage()
        msg["Subject"] = payload.subject
        msg["From"] = payload.from_address
        msg["To"] = payload.to_email
        msg.set_content(payload.plain_text)
        msg.add_alternative(payload.html_body, subtype="html")

        try:
            if port == 465:
                ctx = ssl.create_default_context()
                with smtplib.SMTP_SSL(host, port, context=ctx, timeout=15) as server:
                    if username:
                        server.login(username, password)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(host, port, timeout=15) as server:
                    if use_tls:
                        server.ehlo()
                        ctx = ssl.create_default_context()
                        server.starttls(context=ctx)
                        server.ehlo()
                    if username:
                        server.login(username, password)
                    server.send_message(msg)

            logger.info(
                "Transactional email dispatched provider=smtp recipient_domain=%s",
                recipient_domain,
            )
        except smtplib.SMTPAuthenticationError as exc:
            logger.error(
                "Transactional email auth failed provider=smtp recipient_domain=%s error_type=%s",
                recipient_domain,
                type(exc).__name__,
            )
            raise EmailDeliveryError(
                "SMTP authentication failed. Check SMTP_USERNAME and your Gmail App Password."
            ) from exc
        except smtplib.SMTPRecipientsRefused as exc:
            logger.error(
                "Transactional email recipient rejected provider=smtp recipient_domain=%s error_type=%s",
                recipient_domain,
                type(exc).__name__,
            )
            raise EmailDeliveryError("Recipient email address was rejected by the SMTP server.") from exc
        except (smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected) as exc:
            logger.error(
                "Transactional email connection failed provider=smtp recipient_domain=%s error_type=%s",
                recipient_domain,
                type(exc).__name__,
            )
            raise EmailDeliveryError("Unable to connect to the SMTP server.") from exc
        except TimeoutError as exc:
            logger.error(
                "Transactional email timed out provider=smtp recipient_domain=%s error_type=%s",
                recipient_domain,
                type(exc).__name__,
            )
            raise EmailDeliveryError("SMTP server connection timed out.") from exc
        except smtplib.SMTPException as exc:
            logger.error(
                "Transactional email dispatch failed provider=smtp recipient_domain=%s error_type=%s",
                recipient_domain,
                type(exc).__name__,
            )
            raise EmailDeliveryError("Failed to deliver verification email via SMTP.") from exc
        except OSError as exc:
            logger.error(
                "Transactional email connection failed provider=smtp recipient_domain=%s error_type=%s",
                recipient_domain,
                type(exc).__name__,
            )
            raise EmailDeliveryError("Unable to connect to the SMTP server.") from exc

    def check_connectivity(self) -> Dict[str, Any]:
        host, port, username, password, use_tls = self._resolve_connection_config()
        try:
            if port == 465:
                ctx = ssl.create_default_context()
                with smtplib.SMTP_SSL(host, port, context=ctx, timeout=10) as server:
                    if username:
                        server.login(username, password)
                    server.noop()
            else:
                with smtplib.SMTP(host, port, timeout=10) as server:
                    if use_tls:
                        server.ehlo()
                        ctx = ssl.create_default_context()
                        server.starttls(context=ctx)
                        server.ehlo()
                    if username:
                        server.login(username, password)
                    server.noop()
            return {"ok": True, "provider": self.name, "host": host, "port": port}
        except smtplib.SMTPAuthenticationError as exc:
            logger.error("Provider connectivity auth failed provider=smtp error_type=%s", type(exc).__name__)
            raise EmailDeliveryError(
                "SMTP authentication failed. Check SMTP_USERNAME and your Gmail App Password."
            ) from exc
        except TimeoutError as exc:
            logger.error("Provider connectivity timed out provider=smtp error_type=%s", type(exc).__name__)
            raise EmailDeliveryError("SMTP server connection timed out.") from exc
        except (smtplib.SMTPException, OSError) as exc:
            logger.error("Provider connectivity check failed provider=smtp error_type=%s", type(exc).__name__)
            raise EmailDeliveryError("SMTP connectivity check failed.") from exc
