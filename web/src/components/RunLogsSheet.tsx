import { useState } from "react";
import { ArrowDown, ArrowRight, Check, X } from "lucide-react";

import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { useRunLogs } from "@/hooks/useRuns";
import { cn } from "@/lib/utils";

interface LogMetadata {
  status_code?: number;
  duration_ms?: number;
  content_type?: string;
  response_size?: number;
  output_preview?: string;
  branch?: string;
  value?: unknown;
  result?: unknown;
  error?: string;
  attempts?: number;
  event?: string;
  step_count?: number;
  step_type?: string;
  status?: string;
}

interface LogRow {
  id: string;
  ts: string;
  step_key: string;
  level: string;
  message: string;
  metadata: LogMetadata | null;
}

function tsMillis(ts: string): string {
  const d = new Date(ts);
  return d.toLocaleTimeString() + "." + String(d.getMilliseconds()).padStart(3, "0");
}

function StepIcon({ stepType }: { stepType?: string }) {
  switch (stepType) {
    case "http":    return <span className="text-xs font-bold text-blue-500">H</span>;
    case "delay":   return <span className="text-xs font-bold text-amber-500">D</span>;
    case "script":  return <span className="text-xs font-bold text-emerald-500">S</span>;
    case "conditional": return <span className="text-xs font-bold text-purple-500">C</span>;
    default: return null;
  }
}

function LogEntry({ log, isLast }: { log: LogRow; isLast: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const [copied, setCopied] = useState(false);
  const m = log.metadata;
  const time = tsMillis(log.ts);
  const isError = log.level === "error";
  const hasPreview = Boolean(m?.output_preview);
  const isStepStart = m?.event === "step_started";
  const isStepResult = m?.status_code !== undefined || m?.branch !== undefined
    || m?.result !== undefined || m?.event === "run_finished";
  const isRunEvent = isStepStart || isStepResult || m?.event === "run_started"
    || m?.event === "run_finished";

  return (
    <div className={cn(
      "relative pl-6 pb-2",
      !isLast && "border-l-2 border-muted ml-[7px]",
      isError && "border-l-red-300 dark:border-l-red-800",
    )}>
      {/* dot */}
      <div className={cn(
        "absolute left-0 top-1.5 size-[14px] -translate-x-1/2 rounded-full border-2 border-background",
        isError ? "bg-red-500" : "bg-muted-foreground/30",
      )} />

      <div className="ml-1">
        <div className={cn(
          "flex items-center gap-1.5 text-xs",
          isError && "text-red-600 dark:text-red-400",
        )}>
          <span className="font-mono text-muted-foreground">{time}</span>
          {log.step_key && isStepStart && (
            <span className="font-medium">{log.step_key}</span>
          )}
          <StepIcon stepType={m?.step_type} />
          {!isStepStart && log.step_key && (
            <span className="text-muted-foreground">{log.step_key}</span>
          )}
          {m?.status_code !== undefined && (
            <span className={cn(
              "rounded px-1 font-medium",
              m.status_code && m.status_code < 400
                ? "bg-green-100 text-green-700 dark:bg-green-900/30"
                : "bg-red-100 text-red-700 dark:bg-red-900/30",
            )}>
              {m.status_code}
            </span>
          )}
          {m?.branch !== undefined && (
            <span className="rounded bg-purple-100 px-1 font-medium text-purple-700 dark:bg-purple-900/30">
              {m.branch}
            </span>
          )}
          {isRunEvent && !isStepStart && (
            isError
              ? <X className="size-3 text-red-500" />
              : <Check className="size-3 text-green-500" />
          )}
        </div>

        <div className={cn(
          "mt-0.5 whitespace-pre-line text-sm",
          isStepStart ? "text-muted-foreground" : "",
          isError ? "text-red-600 dark:text-red-400" : "",
        )}>
          {log.message}
        </div>

        {m && !isStepStart && (
          <div className="mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[10px] text-muted-foreground">
            {m.duration_ms !== undefined && (
              <span>{m.duration_ms}ms</span>
            )}
            {m.response_size !== undefined && (
              <span>{m.response_size < 1024 ? `${m.response_size}B` : `${(m.response_size / 1024).toFixed(1)}KB`}</span>
            )}
            {m.content_type && (
              <span>{m.content_type}</span>
            )}
            {m.attempts !== undefined && m.attempts > 1 && (
              <span>attempt {m.attempts}</span>
            )}
            {m.step_count !== undefined && (
              <span>{m.step_count} steps</span>
            )}
          </div>
        )}

        {hasPreview && (
          <button
            type="button"
            onClick={() => setExpanded(!expanded)}
            className="mt-0.5 flex items-center gap-1 text-[10px] text-muted-foreground hover:text-foreground"
          >
            {expanded ? <ArrowDown className="size-3" /> : <ArrowRight className="size-3" />}
            {copied ? "copied!" : "response preview (click to copy)"}
          </button>
        )}
        {expanded && m?.output_preview && (
          <pre
            title="Click to copy"
            onClick={async () => {
              await navigator.clipboard.writeText(m.output_preview!);
              setCopied(true);
              setTimeout(() => setCopied(false), 1200);
            }}
            className="mt-1 cursor-pointer overflow-x-auto rounded bg-muted/50 px-2 py-1 text-[10px] whitespace-pre-wrap break-all hover:bg-muted"
          >
            {m.output_preview}
          </pre>
        )}
      </div>
    </div>
  );
}

export function RunLogsSheet({
  runId,
  open,
  onOpenChange,
}: {
  runId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const logs = useRunLogs(open ? runId : null, { limit: 200 });

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-[560px] sm:max-w-[560px]">
        <SheetHeader>
          <SheetTitle>Execution logs</SheetTitle>
        </SheetHeader>
        <div className="mt-2 flex-1 space-y-1 overflow-auto px-4 pb-4">
          {logs.isLoading && <Skeleton className="h-40 w-full" />}
          {logs.isError && <ErrorState message={errorMessage(logs.error)} />}
          {/* API returns newest-first (keyset pagination cursor semantics
              depend on that order server-side) -- reversed here purely for
              display, so this panel reads chronologically top-to-bottom
              like a normal execution trace (start -> ... -> finish),
              matching CI/CD run-log conventions instead of an
              activity-feed's newest-first. */}
          {[...(logs.data?.items ?? [])].reverse().map((log, i, arr) => (
            <LogEntry
              key={log.id}
              log={{
                id: log.id,
                ts: log.ts,
                step_key: log.step_key,
                level: log.level,
                message: log.message,
                metadata: log.metadata as LogMetadata | null,
              }}
              isLast={i === arr.length - 1}
            />
          ))}
          {logs.data?.items.length === 0 && (
            <p className="mt-4 text-center text-sm text-muted-foreground">No logs yet.</p>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
