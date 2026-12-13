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


class AgentTaskRequest(BaseModel):
    """Run the agent of one task. Ids only: the input is on the task."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    task_id: UUID

    @property
    def workflow_id(self) -> str:
        # One run per task at a time; a resumed task starts a new run under the same id.
        return f"agent-task:{self.task_id}"


class AgentTaskReport(BaseModel):
    task_state: str
    # None when the agent did not run (the task was not in progress, or could not run).
    execution_id: UUID | None = None
    status: str | None = None
    reason: str | None = None
