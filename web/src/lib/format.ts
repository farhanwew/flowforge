/** Short relative-time countdown for "next run" style displays -- deliberately
 * coarse (no seconds precision beyond the first minute) since this is a
 * glance-level indicator, not a live-ticking clock. Accepts float seconds
 * so it can be fed directly from `useLiveCountdown` (which recomputes every
 * second from an absolute `next_fire_at` timestamp). */
export function formatCountdown(seconds: number): string {
  if (seconds <= 0) return "--";
  if (seconds < 60) return `in ${Math.floor(seconds)}s`;
  if (seconds < 3600) return `in ${Math.round(seconds / 60)} min`;
  if (seconds < 86400) return `in ${Math.round(seconds / 3600)}h`;
  return `in ${Math.round(seconds / 86400)}d`;
}

/** The past-tense counterpart to formatCountdown -- shown alongside "Next
 * run" on the health panel so a freshly-recomputed countdown (which always
 * points at the *next* occurrence, never counts down to 0) doesn't read as
 * stale/wrong next to a Recent Runs row that already shows the previous
 * occurrence succeeded. Takes seconds (not a timestamp) so a live-ticking
 * caller (useLiveElapsedSeconds) can feed it a value that updates every
 * second, same as formatCountdown -- a static "2s ago" that never moves
 * looks broken next to a countdown that visibly does. `null` means never
 * fired. */
export function formatElapsed(seconds: number | null): string {
  if (seconds === null) return "never";
  if (seconds < 0) return "just now";
  if (seconds < 60) return `${Math.floor(seconds)}s ago`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h ago`;
  return `${Math.round(seconds / 86400)}d ago`;
}

/** One-shot convenience wrapper around formatElapsed for non-live call
 * sites -- computes seconds-ago once, at call time. */
export function formatTimeAgo(iso: string | null | undefined): string {
  if (!iso) return "never";
  return formatElapsed((Date.now() - new Date(iso).getTime()) / 1000);
}
