from datetime import datetime, timezone
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field as RequestField, StringConstraints
from sqlalchemy import Column, JSON
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class TaskStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATUSES = {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sort: Literal["general", "latest", "most_liked", "most_commented", "most_collected"] = "general"
    note_type: Literal["all", "video", "image_text"] = "all"
    time_range: Literal["all", "day", "week", "half_year"] = "all"
    scope: Literal["all", "viewed", "unviewed", "followed"] = "all"
    distance: Literal["all", "same_city", "nearby"] = "all"


class CandidateSearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keyword: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, strict=True)]
    target_count: int = RequestField(strict=True, ge=1, le=100)


class TaskCreate(CandidateSearchCreate):
    filters: Filters = RequestField(default_factory=Filters)
    like_prob: float = RequestField(default=0.05, strict=True, ge=0, le=1, allow_inf_nan=False)
    collect_prob: float = RequestField(default=0.05, strict=True, ge=0, le=1, allow_inf_nan=False)


class TaskLog(BaseModel):
    timestamp: str
    message: str


class TaskRead(TaskCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: TaskStatus
    mode: Literal["simulation", "candidate_search"]
    candidate_count: int
    progress: int
    success_count: int
    failed_count: int
    skipped_count: int
    created_at: str
    finished_at: str | None
    logs: list[TaskLog]


class Task(SQLModel, table=True):
    __tablename__ = "tasks"

    id: int | None = Field(default=None, primary_key=True)
    keyword: str
    filters: dict = Field(sa_column=Column(JSON, nullable=False))
    target_count: int
    like_prob: float
    collect_prob: float
    status: str = Field(default=TaskStatus.QUEUED, index=True)
    mode: str = "simulation"
    candidate_count: int = 0
    progress: int = 0
    success_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0
    created_at: str = Field(default_factory=lambda: utc_now().isoformat())
    finished_at: str | None = None
    logs: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))

    def append_log(self, message: str) -> None:
        self.logs = [*self.logs, {"timestamp": utc_now().isoformat(), "message": message}]

    def finish(self, status: TaskStatus, message: str) -> None:
        self.status = status
        self.finished_at = utc_now().isoformat()
        self.append_log(message)


class Candidate(SQLModel, table=True):
    __tablename__ = "candidates"

    task_id: int = Field(foreign_key="tasks.id", primary_key=True)
    note_id: str = Field(primary_key=True)
    title: str
    type: str
    url: str
    position: int
    status: str = "pending"
