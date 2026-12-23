"""CRM twins (growth backlog EG.5): stand-ins for HubSpot and Zoho CRM. No network calls;
demo accounts only. Upserted contacts are kept in this process's memory (``contacts``
reads them in tests).

What the real CRMs do (read 2026-12-17, docs/ENGINEERING_BACKLOG.md "Growth additions"),
and the twins do the same:
- HubSpot: ``POST /crm/v3/objects/contacts/batch/upsert`` with ``idProperty`` ``email``,
  at most 100 records a call; each result carries the contact's ``id`` and whether it is
  ``new``. A private app's token needs the ``crm.objects.contacts.write`` scope.
- Zoho CRM: ``POST /crm/v8/Contacts/upsert`` with ``duplicate_check_fields`` ``["Email"]``,
  at most 100 records a call; each answer has ``action`` (insert or update) and
  ``details.id``. OAuth scope ``ZohoCRM.modules.Contacts.WRITE`` (or ``.ALL``).

The lead score goes to a property the person creates in their CRM: ``mos_lead_score`` and
``mos_lead_band`` in HubSpot, ``MOS_Lead_Score`` and ``MOS_Lead_Band`` in Zoho.

Failure injection: an address whose local part starts ``fail+`` is refused (an invalid
email); ``lost+`` is written but its answer is lost (``unknown``); the account reference's
last ``:`` part ``rate_limited`` or ``auth_expired`` refuses the whole call.
"""

import hashlib
from dataclasses import dataclass
from datetime import date

from mos.connectors.ratelimit import BucketSpec
from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    CrmRecord,
    ExecutionResult,
    Health,
    MessageResult,
    PermanentError,
    RateLimitedError,
    SyncResult,
    SyncWindow,
    Verification,
)
from mos.connectors.simulated.shared import shared_state

SYNC = "integration.crm_sync"
MAX_RECORDS = 100


@dataclass(frozen=True)
class CrmPlatform:
    platform: str
    name: str
    score_field: str
    band_field: str
    docs: tuple[str, ...]
    rate_limit: BucketSpec


PLATFORMS = (
    CrmPlatform(
        "simulated_hubspot",
        "HubSpot",
        "mos_lead_score",
        "mos_lead_band",
        (
            "https://developers.hubspot.com/docs/guides/api/crm/objects/contacts",
            "https://developers.hubspot.com/docs/api-reference/legacy/crm/objects/contacts/batch/upsert-contacts",
        ),
        # Private apps: 100 requests every 10 seconds (Free and Starter).
        BucketSpec(capacity=100, refill_per_second=10.0),
    ),
    CrmPlatform(
        "simulated_zoho_crm",
        "Zoho CRM",
        "MOS_Lead_Score",
        "MOS_Lead_Band",
        ("https://www.zoho.com/crm/developer/docs/api/v8/upsert-records.html",),
        BucketSpec(capacity=10, refill_per_second=1.0),
    ),
)


@shared_state("contacts")
class SimulatedCrm:
    def __init__(self, spec: CrmPlatform) -> None:
        self.spec = spec
        # (account_ref, email) -> (the CRM's id, the fields last written)
        self.contacts: dict[tuple[str, str], tuple[str, dict[str, str]]] = {}
        self.profile = CapabilityProfile(
            platform=self.spec.platform,
            version="1",
            channel="crm",
            simulated=True,
            sync_resources=(),
            metrics=(),
            actions=(SYNC,),
            docs=self.spec.docs,
            docs_reviewed_on=date(2026, 12, 17),
            rate_limit=self.spec.rate_limit,
        )

    async def verify_connection(self, account: Account) -> Health:
        if account.realm != "demo":
            return Health(False, "simulated connectors serve only the demo realm")
        return Health(True, f"{self.spec.name} reachable")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        raise PermanentError(f"{self.spec.name} has no resource {resource!r} to read")

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        raise PermanentError("a CRM sync is sent with its records (upsert_contacts)")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        return Verification(result.status == "succeeded", f"execution {result.status}")

    def _id(self, account_ref: str, email: str) -> str:
        return hashlib.sha256(f"{self.spec.platform}|{account_ref}|{email}".encode()).hexdigest()[
            :18
        ]

    def fields(self, record: CrmRecord) -> dict[str, str]:
        name = (record.name or "").strip()
        first, _, last = name.rpartition(" ") if " " in name else ("", "", name)
        if self.spec.platform == "simulated_hubspot":
            out = {"email": record.email, "firstname": first, "lastname": last}
            if record.phone:
                out["phone"] = record.phone
        else:
            # Zoho needs a last name on a contact: the address's local part when unnamed.
            out = {
                "Email": record.email,
                "First_Name": first,
                "Last_Name": last or record.email.split("@", 1)[0],
            }
            if record.phone:
                out["Mobile"] = record.phone
        out[self.spec.score_field] = str(record.lead_score)
        out[self.spec.band_field] = record.band
        return out

    async def upsert_contacts(
        self, account: Account, action: ApprovedAction, records: tuple[CrmRecord, ...]
    ) -> tuple[MessageResult, ...]:
        if account.realm != "demo":
            raise PermanentError("simulated connectors serve only the demo realm")
        if action.action_type != SYNC:
            raise PermanentError(f"{action.action_type} is not supported")
        mode = account.account_ref.rsplit(":", 1)[-1]
        if mode == "rate_limited":
            raise RateLimitedError(10.0)
        if mode == "auth_expired":
            raise AuthExpiredError("token expired")
        if len(records) > MAX_RECORDS:
            raise PermanentError(f"at most {MAX_RECORDS} records a call")
        out: list[MessageResult] = []
        for record in records:
            local = record.email.split("@", 1)[0]
            if local.startswith("fail+"):
                out.append(MessageResult(record.key, "failed", None, "INVALID_EMAIL"))
                continue
            ref = self._id(account.account_ref, record.email)
            self.contacts[(account.account_ref, record.email)] = (ref, self.fields(record))
            if local.startswith("lost+"):
                out.append(MessageResult(record.key, "unknown", None, "no answer"))
            else:
                out.append(MessageResult(record.key, "sent", ref))
        return tuple(out)


def twins() -> tuple[SimulatedCrm, ...]:
    return tuple(SimulatedCrm(p) for p in PLATFORMS)
