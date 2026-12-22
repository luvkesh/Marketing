"""The ``BrandScanMedia`` workflow (backlog 1.4.7 part 4): copies the photos and logos a
person kept from a website scan into the media library (``mos.creative.site_media``).

Started by the outbox relay from ``research.brand_scan_media_requested``, once per event:

1. ``site_media_fetch`` (connectors pool, the only one with a page fetcher) fetches each
   picture still requested and keeps it as a new asset version, ``verifying``; a site that
   is down is tried four times, then its pictures are listed as refused;
2. ``site_media_verify`` (agents pool, where the malware scanner is) runs the same checks
   as an upload on each version.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from mos.core.db import OrgContext, tenant_session
    from mos.core.malware import Scanner
    from mos.core.storage import ObjectStore
    from mos.creative import assets, site_media
    from mos.knowledge.documents import UploadLimits
    from mos.orchestration.queues import sibling
    from mos.research.fetch import FetchUnavailableError, PageFetcher
    from mos.research.models import BrandScan

_FETCH_TRIES: Final = 4
_FETCH_RETRY: Final = RetryPolicy(
    initial_interval=timedelta(seconds=30),
    backoff_coefficient=2.0,
    maximum_attempts=_FETCH_TRIES,
)
_VERIFY_RETRY: Final = RetryPolicy(initial_interval=timedelta(seconds=10), maximum_attempts=5)


class BrandScanMediaRequest(BaseModel):
    model_config = ConfigDict(frozen=True)
    org_id: UUID
    scan_id: UUID
    # The outbox event: each time a person keeps pictures is its own run.
    event_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"brand-scan-media:{self.scan_id}:{self.event_id}"


class BrandScanMediaFetched(BaseModel):
    version_ids: list[UUID]
    refused: int


class BrandScanMediaReport(BaseModel):
    copied: int
    refused: int


@dataclass
class BrandScanMediaActivities:
    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    fetcher: PageFetcher | None = None
    scanner: Scanner | None = None
    limits: UploadLimits | None = None

    @activity.defn(name="site_media_fetch")
    async def fetch(self, request: BrandScanMediaRequest) -> BrandScanMediaFetched:
        if self.fetcher is None:
            raise ApplicationError("this worker cannot fetch pages", type="capture_setup")
        try:
            done = await site_media.fetch(
                self.maker,
                self.store,
                self.fetcher,
                request.org_id,
                request.scan_id,
                last_try=activity.info().attempt >= _FETCH_TRIES,
            )
        except FetchUnavailableError as err:
            raise ApplicationError(err.detail or err.code, type=err.code) from None
        return BrandScanMediaFetched(version_ids=done.version_ids, refused=done.refused)

    @activity.defn(name="site_media_verify")
    async def verify(self, request: BrandScanMediaRequest, version_id: UUID) -> None:
        if self.scanner is None or self.limits is None:
            raise ApplicationError("no malware scanner", type="no_scanner", non_retryable=True)
        ctx = OrgContext(request.org_id, "system", None)
        async with tenant_session(ctx, self.maker) as session:
            scan = await session.get(BrandScan, request.scan_id)
            brand_id = scan.brand_id if scan else None
        if brand_id is not None:
            await assets.verify(
                self.maker, ctx, self.store, self.scanner, self.limits, brand_id, version_id
            )


@workflow.defn(name="BrandScanMedia")
class BrandScanMediaWorkflow:
    @workflow.run
    async def run(self, request: BrandScanMediaRequest) -> BrandScanMediaReport:
        fetched: BrandScanMediaFetched = await workflow.execute_activity_method(
            BrandScanMediaActivities.fetch,
            request,
            task_queue=sibling(workflow.info().task_queue, "connectors"),
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=_FETCH_RETRY,
        )
        for version_id in fetched.version_ids:
            await workflow.execute_activity_method(
                BrandScanMediaActivities.verify,
                args=[request, version_id],
                task_queue=sibling(workflow.info().task_queue, "agents"),
                start_to_close_timeout=timedelta(minutes=5),
                retry_policy=_VERIFY_RETRY,
            )
        return BrandScanMediaReport(copied=len(fetched.version_ids), refused=fetched.refused)
