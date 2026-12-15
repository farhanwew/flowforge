from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter
from pydantic import BaseModel, Field, field_validator


def _validate_cron(v: str) -> str:
    if not croniter.is_valid(v):
        raise ValueError(f"invalid cron expression: {v!r}")
    return v


def _validate_timezone(v: str) -> str:
    try:
        ZoneInfo(v)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"unknown timezone: {v!r}") from exc
    return v


class ScheduleCreate(BaseModel):
    cron_expr: str = Field(min_length=1, max_length=100)
    timezone: str = Field(default="UTC", max_length=64)
    active: bool = True

    _check_cron = field_validator("cron_expr")(_validate_cron)
    _check_timezone = field_validator("timezone")(_validate_timezone)


class SchedulePatch(BaseModel):
    cron_expr: str | None = Field(default=None, min_length=1, max_length=100)
    timezone: str | None = Field(default=None, max_length=64)
    active: bool | None = None

    @field_validator("cron_expr")
    @classmethod
    def _check_cron(cls, v: str | None) -> str | None:
        return _validate_cron(v) if v is not None else v

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, v: str | None) -> str | None:
        return _validate_timezone(v) if v is not None else v


class ScheduleOut(BaseModel):
    id: str
    workflow_id: str
    cron_expr: str
    timezone: str
    active: bool
    last_fired_at: datetime | None
    created_at: datetime


class NextFireOut(BaseModel):
    """The workflow's soonest upcoming fire across all its active schedules
    -- null fields (not a 404) when there's no active schedule, since "no
    schedule configured" is a normal state, not an error, for the caller."""

    schedule_id: str | None = None
    next_fire_at: datetime | None = None
    in_seconds: int | None = None


class UpcomingScheduleOut(BaseModel):
    schedule_id: str
    workflow_id: str
    workflow_name: str
    cron_expr: str
    timezone: str
    next_fire_at: datetime
    in_seconds: int
    # Distinguishes "next run in 10s" from "and a run for the *previous*
    # occurrence just succeeded" -- without this, a short cron interval
    # makes a freshly-recomputed countdown (jumping straight to the
    # following occurrence, never to 0) look like stale/wrong data next to
    # a Recent Runs row that already shows succeeded. See
    # Prompts/19-tenant-activity-sse.md.
    last_fired_at: datetime | None


class WebhookSecretOut(BaseModel):
    webhook_token: str
    # Only ever returned by the rotate endpoint, immediately after
    # generation -- never included in GET /workflows or any other response.
    webhook_secret: str
