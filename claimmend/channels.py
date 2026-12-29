"""Channels for doctor queries: the in-app inbox, WhatsApp Cloud API and e-mail (outbound only).

Doctors answer by completing the note in the HIS, not by replying, so ClaimMend only sends. The
in-app channel stores the query for the doctor's inbox in the review app and needs no opt-in.
"""

from __future__ import annotations

import secrets
import smtplib
from email.message import EmailMessage
from email.utils import make_msgid
from typing import Any, Protocol

import httpx

from claimmend.config import Settings

LANGUAGE_CODES = {"en": "en", "ar": "ar"}


class ChannelError(RuntimeError):
    pass


class Channel(Protocol):
    name: str

    def send_template(
        self, to: str, template_name: str, language: str, params: list[str], rendered_text: str
    ) -> str:
        """Send an approved template. Returns the provider's message id."""
        ...


class InAppChannel:
    """Queries appear in the doctor's inbox in the review app; the Message row is the delivery."""

    name = "inapp"

    def send_template(
        self, to: str, template_name: str, language: str, params: list[str], rendered_text: str
    ) -> str:
        return f"inapp-{secrets.token_hex(8)}"


class WhatsAppChannel:
    name = "whatsapp"

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self._phone_id = settings.whatsapp_phone_number_id
        self._version = settings.whatsapp_api_version
        self._client = client or httpx.Client(
            base_url=settings.whatsapp_base_url,
            headers={"Authorization": f"Bearer {settings.whatsapp_token.get_secret_value()}"},
            timeout=30,
        )

    def _post(self, body: dict[str, Any]) -> str:
        try:
            response = self._client.post(f"/{self._version}/{self._phone_id}/messages", json=body)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ChannelError(f"WhatsApp send failed: {exc}") from exc
        return str(response.json()["messages"][0]["id"])

    def send_template(
        self, to: str, template_name: str, language: str, params: list[str], rendered_text: str
    ) -> str:
        return self._post(
            {
                "messaging_product": "whatsapp",
                "to": to.lstrip("+"),
                "type": "template",
                "template": {
                    "name": template_name,
                    "language": {"code": LANGUAGE_CODES.get(language, "en")},
                    "components": [
                        {
                            "type": "body",
                            "parameters": [{"type": "text", "text": p} for p in params],
                        }
                    ],
                },
            }
        )


class EmailChannel:
    name = "email"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def send_template(
        self, to: str, template_name: str, language: str, params: list[str], rendered_text: str
    ) -> str:
        s = self.settings
        message = EmailMessage()
        message["From"], message["To"] = s.email_from, to
        message["Subject"] = "Documentation needed for a claim"
        message["Message-ID"] = make_msgid()
        message.set_content(rendered_text)
        try:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30) as smtp:
                if s.smtp_starttls:
                    smtp.starttls()
                if s.smtp_user:
                    smtp.login(s.smtp_user, s.smtp_password.get_secret_value())
                smtp.send_message(message)
        except (smtplib.SMTPException, OSError) as exc:
            raise ChannelError(f"SMTP send failed: {exc}") from exc
        return str(message["Message-ID"])
