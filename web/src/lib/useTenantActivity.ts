import { fetchEventSource } from "@microsoft/fetch-event-source";
import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { useAuth } from "@/lib/auth-context";
import { queryKeys } from "@/lib/query-keys";

// Same fetch-event-source + Bearer-header shell as useRunEvents.ts, trimmed
// down: this stream (GET /api/runs/events) is tenant-wide and signal-only
// -- one NOTIFY per run-lifecycle transition (created/running/finalized),
// no payload. There's no reducer here because there's nothing to reduce:
// on any event, just invalidate the list queries and let the existing GET
// hooks (useRuns, useHealthSummary, useUpcomingSchedules) refetch
// themselves. See Prompts/19-tenant-activity-sse.md.
//
// Mount lifecycle matches useRunEvents: the connection only exists while
// the calling page (HealthPanelPage, RunHistoryPage) is mounted.
export function useTenantActivity() {
  const { accessToken } = useAuth();
  const queryClient = useQueryClient();

  useEffect(() => {
    if (!accessToken) return;

    const controller = new AbortController();

    fetchEventSource("/api/runs/events", {
      signal: controller.signal,
      headers: { Authorization: `Bearer ${accessToken}` },
      async onopen(response) {
        if (!response.ok) throw new Error(`SSE connect failed: HTTP ${response.status}`);
      },
      onmessage(event) {
        if (event.event !== "activity") return;
        void queryClient.invalidateQueries({ queryKey: ["runs"], exact: false });
        void queryClient.invalidateQueries({ queryKey: queryKeys.healthSummary() });
        void queryClient.invalidateQueries({ queryKey: ["schedules"], exact: false });
        void queryClient.invalidateQueries({ queryKey: ["schedules-upcoming"], exact: false });
      },
      onerror() {
        // Same reasoning as useRunEvents: return (don't throw) so
        // fetch-event-source retries with its built-in backoff instead of
        // giving up -- this is a background convenience stream, not
        // something worth surfacing an error banner for.
        return undefined;
      },
    }).catch(() => {
      // Connection failed permanently (e.g. aborted on unmount) -- nothing
      // to surface; the pages this powers already work fine without it,
      // just without live updates.
    });

    return () => controller.abort();
  }, [accessToken, queryClient]);
}
