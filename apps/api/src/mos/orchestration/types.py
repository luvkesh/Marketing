"""Workflow and activity inputs and results. Plain Pydantic models: workflow code imports
them, so they must not import anything with side effects."""

from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class SyncRequest(BaseModel):
    """Pull one window of one resource from a connected account into measurement."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    brand_id: UUID
    account_id: UUID
    resource: str
    window_start: date
    window_end: date

    @property
    def workflow_id(self) -> str:
        # One run per account, resource and window: starting it again joins the same run.
        return (
            f"integration-sync:{self.account_id}:{self.resource}:"
            f"{self.window_start.isoformat()}:{self.window_end.isoformat()}"
        )


class SyncReport(BaseModel):
    sync_run_id: UUID
    created: bool
    written: int
    unchanged: int
