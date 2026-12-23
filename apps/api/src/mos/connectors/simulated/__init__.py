"""A simulated social platform for demos and tests (backlog 2.5.2).

Numbers are generated deterministically from the account and date, so syncing the same
window twice returns the same payload. It serves only the demo realm: measurement stores
its numbers as demo data, which the UI badges and live aggregates never include.
"""

import hashlib
import json
from datetime import date, timedelta

from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    ExecutionResult,
    Health,
    ObservationDraft,
    PermanentError,
    RateLimitedError,
    SyncResult,
    SyncWindow,
    Verification,
)

MAX_WINDOW_DAYS = 400
# A page is organic: it reports no ad spend and claims no sales of its own, so none of its
# numbers is money. Spend comes only from the ad twins (``simulated_meta_ads``,
# ``simulated_google_ads``), which also put it in the spend ledger, so Money and the Results
# numbers count one and the same ad spend.


def _unit(*parts: str) -> float:
    """A stable number in [0, 1) for the given parts."""
    digest = hashlib.sha256("|".join(parts).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _day_metrics(account_ref: str, day: str) -> dict[str, int | None]:
    def u(metric: str) -> float:
        return _unit(account_ref, day, metric)

    impressions = 5_000 + int(u("impressions") * 15_000)
    clicks = int(impressions * (0.008 + 0.02 * u("clicks")))
    sessions = int(clicks * (0.8 + 0.15 * u("sessions")))
    conversions = int(sessions * (0.01 + 0.03 * u("conversions")))
    metrics: dict[str, int | None] = {
        "impressions": impressions,
        "reach": int(impressions * (0.55 + 0.25 * u("reach"))),
        "engagements": int(impressions * (0.02 + 0.03 * u("engagements"))),
        "clicks": clicks,
        "sessions": sessions,
        "engaged_sessions": int(sessions * (0.5 + 0.3 * u("engaged"))),
        "eligible_sessions": sessions,
        "conversions": conversions,
    }
    # About one day in thirty the platform withholds conversions, as real ones do.
    if u("withheld") < 1 / 30:
        metrics["conversions"] = None
    return metrics


class SimulatedSocial:
    profile = CapabilityProfile(
        platform="simulated_social",
        version="1",
        channel="simulated",
        simulated=True,
        sync_resources=("daily_metrics",),
        metrics=(
            "impressions",
            "reach",
            "engagements",
            "clicks",
            "sessions",
            "engaged_sessions",
            "eligible_sessions",
            "conversions",
        ),
        actions=(
            "content.publish",
            "content.edit_published",
            "content.delete",
            "community.reply",
            "ads.pause",
        ),
    )

    def _demo_only(self, account: Account) -> None:
        if account.realm != "demo":
            raise PermanentError("simulated connectors serve only the demo realm")

    async def verify_connection(self, account: Account) -> Health:
        if account.realm != "demo":
            return Health(False, "simulated connectors serve only the demo realm")
        return Health(True, "simulated platform reachable")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        self._demo_only(account)
        if resource not in self.profile.sync_resources:
            raise PermanentError(f"unknown resource {resource!r}")
        if window.days > MAX_WINDOW_DAYS:
            raise PermanentError(f"at most {MAX_WINDOW_DAYS} days per sync")
        # Failure injection for tests and demos, keyed by the account reference.
        if account.account_ref.endswith(":rate_limited"):
            raise RateLimitedError(30)
        if account.account_ref.endswith(":auth_expired"):
            raise AuthExpiredError("simulated token expired")

        rows = []
        for offset in range(window.days):
            day = (window.start + timedelta(days=offset)).isoformat()
            rows.append({"date": day, "metrics": _day_metrics(account.account_ref, day)})
        payload = {
            "platform": self.profile.platform,
            "account": account.account_ref,
            "resource": resource,
            "currency": account.currency,
            "rows": rows,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return SyncResult(raw, "application/json", tuple(self._parse(raw)))

    def _parse(self, raw: bytes) -> list[ObservationDraft]:
        """Observations come from the stored payload, never from anywhere else."""
        payload = json.loads(raw)
        drafts = []
        for row in payload["rows"]:
            day = date.fromisoformat(row["date"])
            for metric, value in row["metrics"].items():
                # A payload stored before the page stopped reporting spend still parses to
                # the page's own numbers only.
                if metric not in self.profile.metrics:
                    continue
                drafts.append(
                    ObservationDraft(
                        metric_key=metric,
                        period_start=day,
                        period_end=day,
                        grain="day",
                        value=None if value is None else int(value),
                        value_status="present" if value is not None else "withheld",
                        currency=None,
                        channel=self.profile.channel,
                    )
                )
        return drafts

    def _ref(self, account: Account, action: ApprovedAction) -> str:
        digest = hashlib.sha256(f"{account.account_ref}|{action.idempotency_key}".encode())
        return "sim_" + digest.hexdigest()[:16]

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        self._demo_only(account)
        if action.action_type not in self.profile.actions:
            raise PermanentError(f"{action.action_type} is not supported")
        simulate = action.payload.get("simulate")
        if simulate == "rate_limited":
            raise RateLimitedError(30)
        if simulate == "fail":
            raw = json.dumps({"error": "simulated rejection"}).encode()
            return ExecutionResult("failed", None, raw, "simulated rejection")
        if simulate == "unknown":
            return ExecutionResult("unknown", None, b"", "simulated timeout after send")
        # The same idempotency key always yields the same platform id, as a platform with
        # idempotent create would.
        ref = self._ref(account, action)
        raw = json.dumps({"id": ref, "action": action.action_type, "status": "ok"}).encode()
        return ExecutionResult("succeeded", ref, raw)

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        if result.status != "succeeded" or result.platform_ref is None:
            return Verification(False, f"execution {result.status}")
        if result.platform_ref != self._ref(account, action):
            return Verification(False, "platform does not know this id")
        return Verification(True, "simulated platform confirmed the id")
