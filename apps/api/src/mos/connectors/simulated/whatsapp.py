"""A simulated WhatsApp Business Platform (Cloud API, backlog 6.6.4).

The twin stands in for the brand's WhatsApp Business Account until the owner connects one,
under the platform key ``simulated_whatsapp`` and the channel ``whatsapp``. It serves only
the demo realm, makes no network calls and keeps everything in this process's memory. It
answers in Meta's own shapes (``mos.connectors.whatsapp_cloud.parse`` reads them), so the
real connector's readers run on it.

Message templates (6.6.1), as the Cloud API keeps them (docs read 2026-12-15, see the
Cloud API README): a template is one name in one language, the name lower-case letters,
digits and ``_``; a second template with the same name and language is refused. Each
account starts with Meta's sample ``hello_world`` (en_US, UTILITY, approved). A submitted
template is ``PENDING``; the next read of the templates finishes its review: approved,
unless its name contains ``rejectme`` (REJECTED, ``INVALID_FORMAT``); a name containing
``pauseme`` is approved and then paused (PAUSED) on the read after.

Failure injection: the account reference's last ``:`` part ``auth_expired`` or
``rate_limited`` refuses every call; ``lost`` makes the template and then loses the answer
(a transient error), so the worker must find it before submitting again.

Its templates live in one process: submitting (the WhatsAppTemplate workflow) and the hourly
read (the account's sync) both run on the connectors worker, so they see the same ones. A
read from another process, such as the API's sync route, sees only the sample, so the mirror
would mark the others deleted; Studio offers no "read now" for this reason.
"""

import json
from dataclasses import dataclass, field
from itertools import count
from typing import Any, Final

from mos.connectors.ratelimit import BucketSpec
from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    ExecutionResult,
    Health,
    PermanentError,
    RateLimitedError,
    SyncResult,
    SyncWindow,
    TemplateRead,
    TransientError,
    Verification,
    WhatsApp,
)
from mos.connectors.whatsapp_cloud import parse

PLATFORM: Final = "simulated_whatsapp"
TEMPLATES: Final = "message_templates"
SUBMIT: Final = "whatsapp.template_submit"
PROFILE_WHATSAPP: Final = WhatsApp(name="Simulated WhatsApp Business Platform")
SAMPLE: Final = {"name": "hello_world", "language": "en_US", "category": "UTILITY"}
SAMPLE_COMPONENTS: Final[tuple[dict[str, str], ...]] = (
    {"type": "HEADER", "format": "TEXT", "text": "Hello World"},
    {
        "type": "BODY",
        "text": "Welcome and congratulations!! This message demonstrates your ability to "
        "send a WhatsApp message notification from the Cloud API.",
    },
    {"type": "FOOTER", "text": "WhatsApp Business Platform sample message"},
)
# Meta's limits on a template's text parts (mos.creative.formats has the same).
_LIMITS: Final = {"HEADER": 60, "BODY": 1_024, "FOOTER": 60}
_MAX_BUTTONS: Final = 10
_BUTTON_TEXT: Final = 25


@dataclass
class _Template:
    id: str
    name: str
    language: str
    category: str
    components: list[dict[str, Any]]
    status: str = "PENDING"
    rejected_reason: str = "NONE"
    reads: int = 0

    def listed(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "language": self.language,
            "category": self.category,
            "status": self.status,
            "components": self.components,
            "rejected_reason": self.rejected_reason,
        }


@dataclass
class _Business:
    templates: list[_Template] = field(default_factory=list)
    submitted: int = 0


def _flag(account_ref: str) -> str:
    return account_ref.rsplit(":", 1)[1] if ":" in account_ref else ""


def _check(components: list[dict[str, Any]]) -> None:
    kinds = [str(c.get("type", "")).upper() for c in components]
    if kinds.count("BODY") != 1:
        raise PermanentError("a template has one body")
    for part in components:
        kind = str(part.get("type", "")).upper()
        if kind in _LIMITS:
            text = str(part.get("text") or "")
            if not text.strip():
                raise PermanentError(f"the {kind.lower()} has no text")
            if len(text) > _LIMITS[kind]:
                raise PermanentError(f"the {kind.lower()} takes {_LIMITS[kind]} characters")
            if "{{" in text:
                raise PermanentError("variables need examples; the product sends none")
        elif kind == "BUTTONS":
            buttons = part.get("buttons") or []
            if len(buttons) > _MAX_BUTTONS:
                raise PermanentError(f"at most {_MAX_BUTTONS} buttons")
            if any(len(str(b.get("text") or "")) > _BUTTON_TEXT for b in buttons):
                raise PermanentError(f"a button's text takes {_BUTTON_TEXT} characters")
        else:
            raise PermanentError(f"unknown component {kind!r}")


class SimulatedWhatsApp:
    def __init__(self) -> None:
        self._accounts: dict[str, _Business] = {}
        self._ids = count(7_100_000_000_000_001)
        self.profile = CapabilityProfile(
            platform=PLATFORM,
            version="1",
            channel="whatsapp",
            simulated=True,
            sync_resources=(TEMPLATES,),
            metrics=(),
            actions=(SUBMIT,),
            # Meta's business management calls are limited per business; this is well inside.
            rate_limit=BucketSpec(capacity=20, refill_per_second=1.0),
            # Template reviews usually finish within minutes; read them often.
            sync_interval_hours=1,
            freshness_sla_hours=6,
            whatsapp=PROFILE_WHATSAPP,
        )

    # What the simulated business holds, for tests.

    def _business(self, account_ref: str) -> _Business:
        found = self._accounts.get(account_ref)
        if found is None:
            found = _Business()
            sample = _Template(
                str(next(self._ids)),
                str(SAMPLE["name"]),
                str(SAMPLE["language"]),
                str(SAMPLE["category"]),
                [dict(c) for c in SAMPLE_COMPONENTS],
                status="APPROVED",
            )
            found.templates.append(sample)
            self._accounts[account_ref] = found
        return found

    def submissions(self, account_ref: str) -> int:
        return self._business(account_ref).submitted

    def statuses(self, account_ref: str) -> dict[str, str]:
        return {t.name: t.status for t in self._business(account_ref).templates}

    def delete(self, account_ref: str, name: str) -> None:
        """As a person deleting it in WhatsApp Manager."""
        business = self._business(account_ref)
        business.templates = [t for t in business.templates if t.name != name]

    def reset(self) -> None:
        self._accounts = {}

    def _open(self, account: Account) -> _Business:
        if account.realm != "demo":
            raise PermanentError("simulated connectors serve only the demo realm")
        flag = _flag(account.account_ref)
        if flag == "auth_expired":
            raise AuthExpiredError("simulated sign-in expired")
        if flag == "rate_limited":
            raise RateLimitedError(60)
        return self._business(account.account_ref)

    def _review(self, business: _Business) -> None:
        """Each read moves pending templates to their review outcome, as Meta does."""
        for t in business.templates:
            t.reads += 1
            if t.status == "PENDING":
                if "rejectme" in t.name:
                    t.status, t.rejected_reason = "REJECTED", "INVALID_FORMAT"
                else:
                    t.status = "APPROVED"
            elif t.status == "APPROVED" and "pauseme" in t.name and t.reads > 2:
                t.status = "PAUSED"

    def _listing(self, business: _Business) -> bytes:
        body = {"data": [t.listed() for t in business.templates], "paging": {}}
        return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()

    # The connector contract.

    async def verify_connection(self, account: Account) -> Health:
        if account.realm != "demo":
            return Health(False, "simulated connectors serve only the demo realm")
        if _flag(account.account_ref) == "auth_expired":
            return Health(False, "simulated sign-in expired")
        return Health(True, "simulated WhatsApp Business Account reachable")

    async def templates(self, account: Account) -> tuple[TemplateRead, ...]:
        business = self._open(account)
        self._review(business)
        return parse.templates(self._listing(business))

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        if resource != TEMPLATES:
            raise PermanentError(f"unknown resource {resource!r}")
        business = self._open(account)
        self._review(business)
        raw = self._listing(business)
        return SyncResult(raw, "application/json", (), whatsapp_templates=parse.templates(raw))

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        if action.action_type != SUBMIT:
            raise PermanentError(f"{action.action_type} is not built for the twin yet")
        business = self._open(account)
        payload = action.payload
        name, language = str(payload.get("name", "")), str(payload.get("language", ""))
        category = str(payload.get("category", ""))
        components = [dict(c) for c in payload.get("components") or []]
        if not parse.NAME.match(name):
            raise PermanentError("a template name is lower-case letters, digits and _")
        if not parse.LANGUAGE.match(language):
            raise PermanentError(f"unknown language {language!r}")
        if category not in ("MARKETING", "UTILITY"):
            raise PermanentError(f"unknown category {category!r}")
        _check(components)
        if any(t.name == name and t.language == language for t in business.templates):
            raise PermanentError(f"a template named {name} in {language} exists (2388024)")
        made = _Template(str(next(self._ids)), name, language, category, components)
        business.templates.append(made)
        business.submitted += 1
        if _flag(account.account_ref) == "lost":
            raise TransientError("simulated timeout after the template was made")
        raw = json.dumps({"id": made.id, "status": made.status, "category": category}).encode()
        return ExecutionResult("succeeded", made.id, raw)

    async def find_made(self, account: Account, action: ApprovedAction) -> ExecutionResult | None:
        business = self._open(account)
        name, language = action.payload.get("name"), action.payload.get("language")
        for t in business.templates:
            if t.name == name and t.language == language:
                raw = json.dumps({"id": t.id, "status": t.status, "category": t.category})
                return ExecutionResult("succeeded", t.id, raw.encode())
        return None

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        business = self._open(account)
        made = next((t for t in business.templates if t.id == result.platform_ref), None)
        if made is None:
            return Verification(False, "the template is not in the account")
        return Verification(True, "Meta has the template; its review comes with the sync")
