"""Reading Amazon SES event records (backlog 6.5.4).

SES publishes the events of the messages sent through a configuration set to its event
destination; the product reads them from an Amazon SQS queue subscribed to the
destination's SNS topic (no public webhook). A queue message's body is the SNS envelope
(``Type`` ``Notification``, the record as a JSON string in ``Message``) or, with raw
message delivery on, the record itself. A record has ``eventType``, ``mail`` (``messageId``,
``timestamp``, ``tags``: a map of tag name to a list of values, with the message tags we
set and ``ses:configuration-set``) and one object named for its type (``delivery``,
``bounce``, ``complaint``, ``send``, ``reject``, ``open``, ``click``, ``deliveryDelay``,
``failure`` for ``Rendering Failure``, ``subscription``). Field names are SES's, from the
event record pages listed in README.md.

Only what the product keeps is read: the message's key (our ``mos-key`` tag), its campaign
(``mos-campaign``) and organization (``mos-organization``), the provider's message id, the
kind, the bounce type and when it happened. Addresses (``destination``, recipients,
diagnostic codes) are never kept.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal

from mos.connectors.sdk import EmailEvent

# The message tags the connector sets on every message (SES message tag names and values
# take only ASCII letters, digits, ``_`` and ``-``).
KEY_TAG: Final = "mos-key"
CAMPAIGN_TAG: Final = "mos-campaign"
ORGANIZATION_TAG: Final = "mos-organization"
CONFIGURATION_SET_TAG: Final = "ses:configuration-set"

# SES event types and the object each record carries.
OBJECTS: Final = {
    "Send": "send",
    "Delivery": "delivery",
    "Bounce": "bounce",
    "Complaint": "complaint",
    "Reject": "reject",
    "Open": "open",
    "Click": "click",
    "DeliveryDelay": "deliveryDelay",
    "Rendering Failure": "failure",
    "Subscription": "subscription",
}


def tag_value(key: str) -> str | None:
    """A message key as a tag value: ``:`` becomes ``_``. None when the key cannot be one
    (it has ``_`` or another character tags do not take, or is too long)."""
    if (
        not key
        or len(key) > 256
        or not all(c.isascii() and (c.isalnum() or c in ":-") for c in key)
    ):
        return None
    return key.replace(":", "_")


def key_of(value: str) -> str:
    return value.replace("_", ":")


@dataclass(frozen=True)
class Read:
    """One record as the product keeps it. ``event`` is set for the kinds the product
    records (delivery, bounce, complaint); the other kinds are only counted."""

    id: str
    kind: str
    message_key: str
    campaign: str
    organization: str
    configuration_set: str
    provider_ref: str
    at: datetime
    bounce_type: Literal["permanent", "transient"] | None = None
    event: EmailEvent | None = None

    def kept(self) -> dict[str, object]:
        """What the stored payload keeps of it: never an address."""
        return {
            "id": self.id,
            "kind": self.kind,
            "message_key": self.message_key,
            "campaign": self.campaign,
            "provider_ref": self.provider_ref,
            "bounce_type": self.bounce_type,
            "at": self.at.isoformat(),
        }


class UnreadableError(ValueError):
    """The body is not an SES event record."""


def record_of(body: str) -> dict[str, Any]:
    """The SES record in an SQS message body: the SNS envelope's ``Message``, or the body
    itself when the subscription delivers raw messages."""
    try:
        data = json.loads(body)
        if isinstance(data, dict) and data.get("Type") == "Notification":
            data = json.loads(data["Message"])
    except (ValueError, KeyError, TypeError):
        raise UnreadableError("not JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("mail"), dict):
        raise UnreadableError("no mail object")
    if data.get("eventType") not in OBJECTS:
        raise UnreadableError("not an event record")
    return data


def _first(tags: dict[str, Any], name: str) -> str:
    values = tags.get(name)
    if isinstance(values, list) and values and isinstance(values[0], str):
        return values[0]
    return ""


def _when(value: object) -> datetime:
    if not isinstance(value, str):
        raise UnreadableError("no timestamp")
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        raise UnreadableError("bad timestamp") from None
    if at.tzinfo is None:
        raise UnreadableError("timestamp without a zone")
    return at


def read(record: dict[str, Any]) -> Read:
    """One record as the product keeps it. Raises ``UnreadableError``."""
    kind = str(record["eventType"])
    mail = record["mail"]
    tags = mail.get("tags") if isinstance(mail.get("tags"), dict) else {}
    message_id = mail.get("messageId")
    if not isinstance(message_id, str) or not message_id:
        raise UnreadableError("no message id")
    found = record.get(OBJECTS[kind])
    details = found if isinstance(found, dict) else {}
    # Send and Reject carry no time of their own: the message's.
    at = _when(details.get("timestamp") or mail.get("timestamp"))
    digest = hashlib.sha256(f"{message_id}|{kind}|{at.isoformat()}".encode()).hexdigest()
    event_id = f"ses_{digest[:32]}"
    tagged = _first(tags, KEY_TAG)
    key = key_of(tagged) if tagged else ""
    bounce_type: Literal["permanent", "transient"] | None = None
    event: EmailEvent | None = None
    if key and kind == "Delivery":
        event = EmailEvent(event_id, key, "delivery", at, provider_ref=message_id)
    elif key and kind == "Bounce":
        # Undetermined bounces are kept as transient: the address is not suppressed.
        bounce_type = "permanent" if details.get("bounceType") == "Permanent" else "transient"
        sub = details.get("bounceSubType")
        detail = f"{details.get('bounceType', 'Undetermined')} bounce" + (
            f": {sub}" if isinstance(sub, str) and sub else ""
        )
        event = EmailEvent(event_id, key, "bounce", at, bounce_type, detail, message_id)
    elif key and kind == "Complaint":
        feedback = details.get("complaintFeedbackType")
        detail = feedback if isinstance(feedback, str) and feedback else "complaint"
        event = EmailEvent(event_id, key, "complaint", at, None, detail, message_id)
    return Read(
        event_id,
        kind,
        key,
        _first(tags, CAMPAIGN_TAG),
        _first(tags, ORGANIZATION_TAG),
        _first(tags, CONFIGURATION_SET_TAG),
        message_id,
        at,
        bounce_type,
        event,
    )
