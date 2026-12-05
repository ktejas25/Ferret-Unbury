"""Jinja2 template rendering for branded Ferret-Unbury transactional emails."""
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from jinja2 import Environment, FileSystemLoader, select_autoescape


class EmailTemplates:
    """Renders autoescaped HTML and plain-text transactional email templates."""

    def __init__(self, templates_dir: Optional[Path] = None) -> None:
        resolved_dir = templates_dir or (
            Path(__file__).resolve().parent.parent.parent / "templates" / "emails"
        )
        self._env = Environment(
            loader=FileSystemLoader(str(resolved_dir)),
            autoescape=select_autoescape(["html", "xml"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def render_otp(
        self,
        otp_code: str,
        expires_minutes: int = 5,
        full_name: str = "",
    ) -> Tuple[str, str, str]:
        safe_minutes = max(1, expires_minutes)
        cleaned_name = (full_name or "").strip()
        expiry_unit = "MINUTE" if safe_minutes == 1 else "MINUTES"

        subject = "Your Ferret-Unbury Login Verification Code"
        greeting = f"Hello {cleaned_name}," if cleaned_name else "Hello,"
        plain_text = (
            "FERRET-UNBURY — DIGITAL FILE ARCHAEOLOGY\n\n"
            f"{greeting}\n\n"
            "We received a request to access your Ferret-Unbury account.\n"
            "Use the verification code below to continue:\n\n"
            f"OTP: {otp_code}\n"
            f"VALID FOR {safe_minutes} {expiry_unit}\n\n"
            "Never share this verification code with anyone.\n"
            "Ferret-Unbury will never ask you to disclose your OTP.\n"
            "If you did not request this verification code, you can safely ignore this email.\n\n"
            "FERRET-UNBURY · Uncover. Discover. Organize.\n"
            "Automated security notification. Please do not reply.\n"
            "© 2026 Ferret-Unbury. All rights reserved.\n"
        )
        html_body = self._env.get_template("otp_verification.html").render(
            otp=otp_code,
            expiry_minutes=safe_minutes,
            full_name=cleaned_name,
        )
        return subject, plain_text, html_body

    def render_welcome(self, full_name: str = "") -> Tuple[str, str, str]:
        cleaned_name = (full_name or "").strip()
        subject = "Welcome to Ferret-Unbury!"
        greeting = f"Hello {cleaned_name}," if cleaned_name else "Hello,"
        plain_text = (
            "FERRET-UNBURY — DIGITAL FILE ARCHAEOLOGY\n\n"
            f"{greeting}\n\n"
            "Welcome to Ferret-Unbury! Your digital file archaeology workspace is verified and ready to use.\n\n"
            "Uncover. Discover. Organize.\n\n"
            "© 2026 Ferret-Unbury. All rights reserved.\n"
        )
        html_body = self._env.get_template("welcome_email.html").render(full_name=cleaned_name)
        return subject, plain_text, html_body

    def render_password_reset(
        self,
        reset_url: str,
        expires_minutes: int = 15,
        full_name: str = "",
    ) -> Tuple[str, str, str]:
        safe_minutes = max(1, expires_minutes)
        cleaned_name = (full_name or "").strip()
        subject = "Reset Your Ferret-Unbury Password"
        greeting = f"Hello {cleaned_name}," if cleaned_name else "Hello,"
        expiry_label = "1 minute" if safe_minutes == 1 else f"{safe_minutes} minutes"
        plain_text = (
            "FERRET-UNBURY — DIGITAL FILE ARCHAEOLOGY\n\n"
            f"{greeting}\n\n"
            "We received a request to reset your Ferret-Unbury password.\n"
            f"Open this link within {expiry_label} to set a new password:\n"
            f"{reset_url}\n\n"
            "If you did not request a password reset, you can safely ignore this email.\n\n"
            "© 2026 Ferret-Unbury. All rights reserved.\n"
        )
        html_body = self._env.get_template("password_reset.html").render(
            reset_url=reset_url,
            expiry_minutes=safe_minutes,
            full_name=cleaned_name,
        )
        return subject, plain_text, html_body

    def render_security_alert(
        self,
        login_time: str,
        device_info: str = "",
        full_name: str = "",
    ) -> Tuple[str, str, str]:
        cleaned_name = (full_name or "").strip()
        cleaned_device = (device_info or "").strip()
        subject = "New Login Detected – Ferret-Unbury"
        greeting = f"Hello {cleaned_name}," if cleaned_name else "Hello,"
        device_line = f"Device / Client: {cleaned_device}\n" if cleaned_device else ""
        plain_text = (
            "FERRET-UNBURY — DIGITAL FILE ARCHAEOLOGY\n\n"
            f"{greeting}\n\n"
            "A new login was detected on your Ferret-Unbury account.\n"
            f"Time (UTC): {login_time}\n"
            f"{device_line}\n"
            "If this was not you, sign out of all active sessions and change your password immediately.\n\n"
            "© 2026 Ferret-Unbury. All rights reserved.\n"
        )
        html_body = self._env.get_template("security_alert.html").render(
            login_time=login_time,
            device_info=cleaned_device,
            full_name=cleaned_name,
        )
        return subject, plain_text, html_body

    def render_google_drive_connected(
        self,
        google_account_email: str = "",
        full_name: str = "",
    ) -> Tuple[str, str, str]:
        cleaned_name = (full_name or "").strip()
        cleaned_google = (google_account_email or "").strip()
        subject = "Google Drive Successfully Connected"
        greeting = f"Hello {cleaned_name}," if cleaned_name else "Hello,"
        acct_line = f"Connected Google account: {cleaned_google}\n" if cleaned_google else ""
        plain_text = (
            "FERRET-UNBURY — DIGITAL FILE ARCHAEOLOGY\n\n"
            f"{greeting}\n\n"
            "Your Google Drive account has been connected to Ferret-Unbury.\n"
            f"{acct_line}\n"
            "You can manage or disconnect connected cloud storage at any time in Connected Accounts.\n\n"
            "© 2026 Ferret-Unbury. All rights reserved.\n"
        )
        html_body = self._env.get_template("google_drive_connected.html").render(
            google_account_email=cleaned_google,
            full_name=cleaned_name,
        )
        return subject, plain_text, html_body

    def render(
        self,
        template_name: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, str, str]:
        """Dispatch named transactional template rendering."""
        ctx = context or {}
        if template_name == "otp_verification":
            return self.render_otp(
                otp_code=str(ctx.get("otp", "")),
                expires_minutes=int(ctx.get("expiry_minutes", 5)),
                full_name=str(ctx.get("full_name", "")),
            )
        if template_name == "welcome_email":
            return self.render_welcome(full_name=str(ctx.get("full_name", "")))
        if template_name == "password_reset":
            return self.render_password_reset(
                reset_url=str(ctx.get("reset_url", "")),
                expires_minutes=int(ctx.get("expiry_minutes", 15)),
                full_name=str(ctx.get("full_name", "")),
            )
        if template_name == "security_alert":
            return self.render_security_alert(
                login_time=str(ctx.get("login_time", "")),
                device_info=str(ctx.get("device_info", "")),
                full_name=str(ctx.get("full_name", "")),
            )
        if template_name == "google_drive_connected":
            return self.render_google_drive_connected(
                google_account_email=str(ctx.get("google_account_email", "")),
                full_name=str(ctx.get("full_name", "")),
            )
        raise ValueError(f"Unsupported email template: {template_name}")
