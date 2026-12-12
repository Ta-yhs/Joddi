"""Simulated / SMTP email dispatch abstraction for verification and password reset."""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage as StdEmailMessage
from typing import Literal, Protocol

from joddi.core.config import get_settings

logger = logging.getLogger("joddi.email")


@dataclass(frozen=True)
class DispatchedEmail:
    """Captured email dispatch payload (recorded in test outbox; masked in logs)."""

    to: str
    subject: str
    body_text: str
    purpose: Literal["EMAIL_VERIFICATION", "PASSWORD_RESET"]
    token: str
    action_url: str


_TEST_EMAIL_OUTBOX: list[DispatchedEmail] = []


def get_test_email_outbox() -> list[DispatchedEmail]:
    return _TEST_EMAIL_OUTBOX


def clear_test_email_outbox() -> None:
    _TEST_EMAIL_OUTBOX.clear()


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    if not domain:
        return "***"
    prefix = local[:2] if len(local) > 2 else local[:1]
    return f"{prefix}***@{domain}"


class EmailProvider(Protocol):
    async def send(self, msg: DispatchedEmail) -> None: ...


class ConsoleEmailProvider:
    """Dev/test email provider logging masked recipients without leaking tokens in production."""

    async def send(self, msg: DispatchedEmail) -> None:
        settings = get_settings()
        if settings.app_env == "test":
            _TEST_EMAIL_OUTBOX.append(msg)
        if settings.app_env == "development":
            logger.info(
                "Simulated email [%s] to=%s url=%s",
                msg.purpose,
                _mask_email(msg.to),
                msg.action_url,
            )
        elif settings.app_env == "production":
            logger.warning(
                "SMTP_HOST is not configured in production; email [%s] to=%s was not delivered.",
                msg.purpose,
                _mask_email(msg.to),
            )


class SmtpEmailProvider:
    """Optional SMTP sender when SMTP_HOST is configured."""

    async def send(self, msg: DispatchedEmail) -> None:
        settings = get_settings()
        mime = StdEmailMessage()
        mime["From"] = settings.smtp_from
        mime["To"] = msg.to
        mime["Subject"] = msg.subject
        mime.set_content(msg.body_text)

        def _send_sync() -> None:
            tls_context = ssl.create_default_context()
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as client:
                client.starttls(context=tls_context)
                if settings.smtp_user and settings.smtp_password:
                    client.login(settings.smtp_user, settings.smtp_password)
                client.send_message(mime)

        await asyncio.to_thread(_send_sync)


class EmailService:
    """Facade selecting SMTP when configured, otherwise ConsoleEmailProvider."""

    @staticmethod
    def _provider() -> EmailProvider:
        settings = get_settings()
        if settings.smtp_host.strip():
            return SmtpEmailProvider()
        return ConsoleEmailProvider()

    @classmethod
    async def send_verification_email(cls, *, email: str, token: str) -> None:
        settings = get_settings()
        base = settings.frontend_base_url.rstrip("/")
        action_url = f"{base}/verify-email?token={token}"
        msg = DispatchedEmail(
            to=email,
            subject="Verify your Joddi Lite email address",
            body_text=(
                "Welcome to Joddi Lite.\n\n"
                f"Verify your email address using this link (valid for "
                f"{settings.email_verification_ttl_hours} hours):\n{action_url}\n\n"
                f"Or enter token: {token}\n"
            ),
            purpose="EMAIL_VERIFICATION",
            token=token,
            action_url=action_url,
        )
        await cls._provider().send(msg)

    @classmethod
    async def send_password_reset_email(cls, *, email: str, token: str) -> None:
        settings = get_settings()
        base = settings.frontend_base_url.rstrip("/")
        action_url = f"{base}/reset-password?token={token}"
        msg = DispatchedEmail(
            to=email,
            subject="Reset your Joddi Lite password",
            body_text=(
                "A password reset was requested for your Joddi Lite account.\n\n"
                f"Reset your password using this link (valid for "
                f"{settings.password_reset_ttl_minutes} minutes):\n{action_url}\n\n"
                f"Or enter token: {token}\n"
                "If you did not request this, you can safely ignore this message.\n"
            ),
            purpose="PASSWORD_RESET",
            token=token,
            action_url=action_url,
        )
        await cls._provider().send(msg)
