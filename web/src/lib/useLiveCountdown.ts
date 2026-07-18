import { useEffect, useState } from "react";

export function useLiveCountdown(nextFireAt: string | null | undefined): number {
  const [remaining, setRemaining] = useState<number>(0);

  useEffect(() => {
    if (!nextFireAt) {
      setRemaining(0);
      return;
    }
    const target = new Date(nextFireAt).getTime();
    if (Number.isNaN(target)) {
      setRemaining(0);
      return;
    }
    const update = () => setRemaining(Math.max(0, (target - Date.now()) / 1000));
    update();
    const interval = setInterval(update, 1000);
    return () => clearInterval(interval);
  }, [nextFireAt]);

  return remaining;
}

// The past-tense counterpart -- "Last run: Xs ago" next to a live-ticking
// "Next run: in Ys" looked broken/inconsistent when "Last run" was a
// static snapshot (only recomputed whenever the underlying query
// refetched): the countdown visibly moves every second while "ago" sat
// frozen, sometimes for 20+ seconds, looking stale next to it even though
// the underlying data wasn't actually wrong. Same 1s-tick pattern as
// useLiveCountdown, just counting up from a past timestamp instead of down
// to a future one.
export function useLiveElapsedSeconds(since: string | null | undefined): number | null {
  const [elapsed, setElapsed] = useState<number | null>(null);

  useEffect(() => {
    if (!since) {
      setElapsed(null);
      return;
    }
    const target = new Date(since).getTime();
    if (Number.isNaN(target)) {
      setElapsed(null);
      return;
    }
    const update = () => setElapsed(Math.max(0, (Date.now() - target) / 1000));
    update();
    const interval = setInterval(update, 1000);
    return () => clearInterval(interval);
  }, [since]);

  return elapsed;
}
