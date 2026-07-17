/** Short relative-time countdown for "next run" style displays -- deliberately
 * coarse (no seconds precision beyond the first minute) since this is a
 * glance-level indicator, not a live-ticking clock. */
export function formatCountdown(seconds: number): string {
  if (seconds < 60) return `in ${seconds}s`;
  if (seconds < 3600) return `in ${Math.round(seconds / 60)} min`;
  if (seconds < 86400) return `in ${Math.round(seconds / 3600)}h`;
  return `in ${Math.round(seconds / 86400)}d`;
}
