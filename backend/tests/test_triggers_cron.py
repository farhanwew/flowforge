"""Pure cron due-calculation tests — no DB. Covers edge case 3: correctness
across timezone/DST, not just naive UTC."""

from datetime import UTC, datetime

from app.triggers.cron import is_due, most_recent_fire_time, next_fire_time

FAR_PAST = datetime(2000, 1, 1, tzinfo=UTC)


def test_daily_noon_utc_is_due_at_exactly_noon() -> None:
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    assert is_due("0 12 * * *", "UTC", baseline=FAR_PAST, now=now)


def test_not_due_before_scheduled_time() -> None:
    # Already fired yesterday's window; today's (12:00) hasn't arrived yet.
    now = datetime(2026, 1, 1, 11, 59, tzinfo=UTC)
    yesterday_fire = datetime(2025, 12, 31, 12, 0, tzinfo=UTC)
    assert not is_due("0 12 * * *", "UTC", baseline=yesterday_fire, now=now)


def test_not_due_again_after_already_fired_this_window() -> None:
    now = datetime(2026, 1, 1, 12, 30, tzinfo=UTC)
    last_fired = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    assert not is_due("0 12 * * *", "UTC", baseline=last_fired, now=now)


def test_due_again_next_window_after_previous_fire() -> None:
    now = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
    last_fired = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    assert is_due("0 12 * * *", "UTC", baseline=last_fired, now=now)


def test_missed_windows_do_not_stampede() -> None:
    """Downtime spanning 10 missed daily windows: only the single most
    recent missed window counts as due, not all 10 — no replay stampede."""
    now = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
    last_fired = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    assert is_due("0 12 * * *", "UTC", baseline=last_fired, now=now)
    most_recent = most_recent_fire_time("0 12 * * *", "UTC", now)
    assert most_recent == datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def test_new_schedule_does_not_fire_for_windows_before_it_existed() -> None:
    """A schedule created at 11:59 must not immediately fire for
    *yesterday's* noon just because no fire has ever been recorded --
    baseline is the schedule's created_at, not an unconditional "never
    fired means anything past counts"."""
    created_at = datetime(2026, 1, 1, 11, 59, tzinfo=UTC)
    now = created_at
    assert not is_due("0 12 * * *", "UTC", baseline=created_at, now=now)

    # But it fires at its first real window after creation.
    now_at_noon = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    assert is_due("0 12 * * *", "UTC", baseline=created_at, now=now_at_noon)


def test_timezone_noon_is_not_utc_noon() -> None:
    """A schedule for noon in a non-UTC timezone must fire at that
    timezone's local noon, not 12:00 UTC."""
    # Noon in America/New_York (UTC-5 in January) is 17:00 UTC.
    now_at_ny_noon = datetime(2026, 1, 1, 17, 0, tzinfo=UTC)
    assert is_due("0 12 * * *", "America/New_York", baseline=FAR_PAST, now=now_at_ny_noon)

    # At 12:00 UTC it's only 7am in New York -- yesterday's NY noon already
    # fired, today's hasn't happened yet.
    now_at_utc_noon = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    yesterday_ny_fire = datetime(2025, 12, 31, 17, 0, tzinfo=UTC)  # noon EST
    assert not is_due(
        "0 12 * * *", "America/New_York", baseline=yesterday_ny_fire, now=now_at_utc_noon
    )


def test_next_fire_time_is_strictly_after_now() -> None:
    # Landing exactly on a scheduled instant must still return the *next*
    # one, not the same instant again -- forward-looking, never inclusive.
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    nxt = next_fire_time("0 12 * * *", "UTC", now)
    assert nxt == datetime(2026, 1, 2, 12, 0, tzinfo=UTC)


def test_next_fire_time_soon_after_a_window() -> None:
    now = datetime(2026, 1, 1, 12, 1, tzinfo=UTC)
    nxt = next_fire_time("0 12 * * *", "UTC", now)
    assert nxt == datetime(2026, 1, 2, 12, 0, tzinfo=UTC)


def test_next_fire_time_respects_timezone() -> None:
    # 07:00 UTC is 2am in New York -- next NY noon is still today, local.
    now = datetime(2026, 1, 1, 7, 0, tzinfo=UTC)
    nxt = next_fire_time("0 12 * * *", "America/New_York", now)
    assert nxt.hour == 12
    assert nxt.tzinfo is not None
    assert nxt.astimezone(UTC) == datetime(2026, 1, 1, 17, 0, tzinfo=UTC)


def test_dst_spring_forward_keeps_local_noon() -> None:
    """Across the US DST boundary (2026-03-08), a `0 12 * * *` schedule
    fires at local noon on both sides, not shifted by the UTC-offset change."""
    before_dst = most_recent_fire_time(
        "0 12 * * *", "America/New_York", datetime(2026, 3, 1, 18, 0, tzinfo=UTC)
    )
    after_dst = most_recent_fire_time(
        "0 12 * * *", "America/New_York", datetime(2026, 3, 9, 17, 0, tzinfo=UTC)
    )
    assert before_dst.hour == 12
    assert after_dst.hour == 12
    # EST is UTC-5, EDT is UTC-4 — the offset itself must have changed.
    assert before_dst.utcoffset() != after_dst.utcoffset()
