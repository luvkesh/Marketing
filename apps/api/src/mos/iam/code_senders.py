"""Senders for sign-in codes by text and WhatsApp (mos.iam.second_step).

A sign-in code is part of signing in, like the identity provider's own emails, not a side
effect of the business's work, so it is sent from here and not through the Action Gateway
(ADR in docs/ARCHITECTURE_DECISIONS.md, "Sign-in codes are sent outside the gateway"). It
goes to the person's own number from the platform's own sender, never from a tenant's
connected account, and carries nothing but the code.

Docs read 2026-12-20:
- WhatsApp authentication templates (copy-code button) and sending them:
  developers.facebook.com/docs/whatsapp/business-management-api/authentication-templates
  and /docs/whatsapp/cloud-api/guides/send-message-templates (POST /{phone-number-id}/messages,
  the code is the body parameter and the url button's parameter, at most 15 characters).
- AWS End User Messaging SMS SendTextMessage (boto3 client ``pinpoint-sms-voice-v2``):
  docs.aws.amazon.com/pinpoint/latest/apireference_smsvoicev2/API_SendTextMessage.html;
  Indian numbers need DestinationCountryParameters IN_ENTITY_ID and IN_TEMPLATE_ID (DLT).
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import httpx

from mos.core.config import Settings
from mos.core.errors import ProblemError

log = logging.getLogger(__name__)

Channel = Literal["sms", "whatsapp"]


class CodeSender(Protocol):
    async def send(self, phone_e164: str, code: str) -> None: ...


def not_sent() -> ProblemError:
    return ProblemError(503, "second_step_not_sent", "the code could not be sent; try again")


class WhatsAppCodeSender:
    """Cloud API, authentication template with a copy-code button."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        api_url: str,
        phone_number_id: str,
        token: str,
        template: str,
        language: str,
    ) -> None:
        self._http = http
        self._url = f"{api_url.rstrip('/')}/{phone_number_id}/messages"
        self._headers = {"Authorization": f"Bearer {token}"}
        self._template = template
        self._language = language

    def payload(self, phone_e164: str, code: str) -> dict[str, Any]:
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": phone_e164.lstrip("+"),
            "type": "template",
            "template": {
                "name": self._template,
                "language": {"code": self._language},
                "components": [
                    {"type": "body", "parameters": [{"type": "text", "text": code}]},
                    {
                        "type": "button",
                        "sub_type": "url",
                        "index": "0",
                        "parameters": [{"type": "text", "text": code}],
                    },
                ],
            },
        }

    async def send(self, phone_e164: str, code: str) -> None:
        try:
            resp = await self._http.post(
                self._url, headers=self._headers, json=self.payload(phone_e164, code)
            )
        except httpx.HTTPError as exc:
            log.warning("whatsapp code send failed: %s", type(exc).__name__)
            raise not_sent() from exc
        if resp.status_code >= 400:
            log.warning("whatsapp code send answered %s", resp.status_code)
            raise not_sent()


class SmsCodeSender:
    """AWS End User Messaging SMS, transactional."""

    def __init__(self, client: Any, settings: Settings) -> None:
        self._client = client
        self._settings = settings

    def request(self, phone_e164: str, code: str) -> dict[str, Any]:
        s = self._settings
        kwargs: dict[str, Any] = {
            "DestinationPhoneNumber": phone_e164,
            "OriginationIdentity": s.second_step_sms_origination,
            "MessageBody": s.second_step_sms_text.replace("{code}", code),
            "MessageType": "TRANSACTIONAL",
        }
        if s.second_step_sms_configuration_set:
            kwargs["ConfigurationSetName"] = s.second_step_sms_configuration_set
        if phone_e164.startswith("+91") and s.second_step_sms_entity_id:
            kwargs["DestinationCountryParameters"] = {
                "IN_ENTITY_ID": s.second_step_sms_entity_id,
                "IN_TEMPLATE_ID": s.second_step_sms_template_id or "",
            }
        return kwargs

    async def send(self, phone_e164: str, code: str) -> None:
        try:
            await asyncio.to_thread(
                self._client.send_text_message, **self.request(phone_e164, code)
            )
        except Exception as exc:  # botocore raises many kinds; none may reach the person
            log.warning("sms code send failed: %s", type(exc).__name__)
            raise not_sent() from exc


@dataclass
class LocalCodeSender:
    """Local and CI runs: codes kept in memory, newest last."""

    sent: list[tuple[str, str]] = field(default_factory=list)
    # MOS_SECOND_STEP_LOCAL_CODE_FILE: browser tests read "<number> <code>" lines from it.
    code_file: str | None = None

    async def send(self, phone_e164: str, code: str) -> None:
        self.sent.append((phone_e164, code))
        if self.code_file:
            with open(self.code_file, "a", encoding="utf-8") as out:  # noqa: ASYNC230 (tiny, local only)
                out.write(f"{phone_e164} {code}\n")

    def last_code(self, phone_e164: str) -> str:
        return next(code for phone, code in reversed(self.sent) if phone == phone_e164)


def build_senders(settings: Settings) -> dict[Channel, CodeSender]:
    senders: dict[Channel, CodeSender] = {}
    if settings.second_step_sms == "aws":
        import boto3

        client = boto3.client("pinpoint-sms-voice-v2", region_name=settings.second_step_sms_region)
        senders["sms"] = SmsCodeSender(client, settings)
    elif settings.second_step_sms == "local":
        senders["sms"] = LocalCodeSender(code_file=settings.second_step_local_code_file)
    token = settings.second_step_whatsapp_token
    if settings.second_step_whatsapp == "meta" and token is not None:
        senders["whatsapp"] = WhatsAppCodeSender(
            httpx.AsyncClient(timeout=settings.dependency_timeout_seconds * 4),
            api_url=settings.second_step_whatsapp_api_url,
            phone_number_id=settings.second_step_whatsapp_phone_number_id or "",
            token=token.get_secret_value(),
            template=settings.second_step_whatsapp_template,
            language=settings.second_step_whatsapp_language,
        )
    elif settings.second_step_whatsapp == "local":
        senders["whatsapp"] = LocalCodeSender(code_file=settings.second_step_local_code_file)
    return senders
