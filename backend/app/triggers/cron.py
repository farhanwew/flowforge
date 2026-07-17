"""Cron due-calculation — pure, no DB. `cron_expr` is evaluated in the
schedule's own timezone via a tz-aware base datetime (zoneinfo), not a naive
UTC base — croniter respects the tz-aware base across DST transitions, so
"noon local time" stays noon local time on both sides of a DST boundary
rather than silently UTC-shifting."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from croniter import croniter


def most_recent_fire_time(cron_expr: str, timezone: str, now: datetime) -> datetime:
    """The most recent cron-scheduled instant at or before `now`, evaluated
    in `timezone`. `now` may be given in any tz; converted to the schedule's
    tz before handing to croniter.

    `get_prev` is exclusive of its base time — if `now` exactly matches a
    scheduled instant, an unadjusted base would skip past it to the prior
    one. Nudging the base 1us forward makes an exact match inclusive.
    """
    tz = ZoneInfo(timezone)
    now_local = now.astimezone(tz)
    itr = croniter(cron_expr, now_local + timedelta(microseconds=1))
    return itr.get_prev(datetime)


def next_fire_time(cron_expr: str, timezone: str, now: datetime) -> datetime:
    """The next cron-scheduled instant strictly after `now`, evaluated in
    `timezone` — the forward-looking counterpart to `most_recent_fire_time`,
    for "next run" UI display (never used for due-calculation; the worker's
    scheduler loop only ever looks backward via `is_due`). Returned tz-aware
    in the schedule's own `timezone` (croniter preserves the tz-aware base's
    zone) — callers that need UTC should convert."""
    tz = ZoneInfo(timezone)
    now_local = now.astimezone(tz)
    itr = croniter(cron_expr, now_local)
    return itr.get_next(datetime)


def is_due(cron_expr: str, timezone: str, baseline: datetime, now: datetime) -> bool:
    """A schedule is due if its most recent scheduled fire time is at or
    before `now` and strictly after `baseline` — fires exactly once per
    window, and downtime doesn't replay every missed window on restart
    (only the single most recent one, if still unfired since `baseline`).

    `baseline` is `schedule.last_fired_at` if the schedule has ever fired,
    else `schedule.created_at`. Using `created_at` for a never-fired
    schedule matters: without it, "never fired" would make *any* past
    occurrence count as due, including ones from before the schedule
    existed — a freshly created `0 12 * * *` schedule created at 11:59
    would immediately fire for *yesterday's* noon. Anchoring to creation
    time means a new schedule only fires from its next natural window
    forward.
    """
    scheduled = most_recent_fire_time(cron_expr, timezone, now)
    if scheduled > now:
        return False
    return scheduled > baseline
