import { fetchEventSource } from "@microsoft/fetch-event-source";
import { useEffect, useReducer, useState } from "react";

import { useAuth } from "@/lib/auth-context";
import {
  initialRunEventsState,
  parseRunEvent,
  runEventsReducer,
} from "@/lib/run-events";

// fetch-event-source, not native EventSource: EventSource can't set an
// Authorization header, which would otherwise force the access token into
// the URL (query string, browser history, access logs). See
// Prompts/06-realtime-dashboard.md "SSE auth" decision.
//
// No Last-Event-ID / resume logic here: there's no NOTIFY replay log on the
// server, so a reconnect (network drop, tab refocus) just redoes the whole
// LISTEN-then-snapshot-then-flush sequence from scratch -- which is exactly
// what re-running this effect (on `runId` staying the same but the
// connection dropping) does.

export type RunEventsConnectionState = "connecting" | "open" | "closed" | "error";

export function useRunEvents(runId: string | null) {
  const { accessToken } = useAuth();
  const [state, dispatch] = useReducer(runEventsReducer, initialRunEventsState);
  const [connection, setConnection] = useState<RunEventsConnectionState>("connecting");

  useEffect(() => {
    if (!runId || !accessToken) return;

    const controller = new AbortController();
    setConnection("connecting");

    fetchEventSource(`/api/runs/${runId}/events`, {
      signal: controller.signal,
      headers: { Authorization: `Bearer ${accessToken}` },
      async onopen(response) {
        if (response.ok) {
          setConnection("open");
          return;
        }
        setConnection("error");
        throw new Error(`SSE connect failed: HTTP ${response.status}`);
      },
      onmessage(event) {
        if (!event.event || !event.data) return;
        const action = parseRunEvent(event.event, event.data);
        if (action) dispatch(action);
      },
      onerror() {
        // Returning (not throwing) tells fetch-event-source to retry with
        // its built-in backoff -- surfaced as an inline banner by the
        // caller, not a full-page error, since the REST snapshot already
        // rendered before the stream connected. See edge case 3.
        setConnection("error");
        return undefined;
      },
      onclose() {
        setConnection("closed");
      },
    }).catch(() => {
      setConnection("error");
    });

    return () => controller.abort();
  }, [runId, accessToken]);

  return { state, connection };
}
