import { Info, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { parseCurlCommand } from "@/lib/curl-parser";
import type { BuilderStep, RetryConfig } from "@/lib/builder-state";
import {
  emptyRow,
  expressionToRows,
  rowsToExpression,
  VALUELESS_OPERATORS,
  OPERATOR_LABELS,
  type ConditionOperator,
  type ConditionRow,
} from "@/lib/condition-builder";

interface AncestorStep {
  id: string;
  type: string;
}

interface StepConfigSheetProps {
  step: BuilderStep | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSave: (id: string, config: Record<string, unknown>) => void;
  onRename?: (id: string, name: string) => void;
  onSaveRetryTimeout?: (id: string, retry: RetryConfig, timeoutMs: number) => void;
  /** Steps this one transitively depends on (walked via depends_on, not
   * every step in the workflow) -- powers the conditional expression's
   * reference helper. See Prompts/08-workflow-completeness.md item 5. */
  ancestors?: AncestorStep[];
}

// Per-type output field(s) available for reference in a later step's
// expression -- matches app/engine/steps.py's actual return shapes
// exactly (http: {status_code, body}; delay: {}; script: {result};
// conditional: {branch, value}). Deliberately doesn't include headers/
// files: the engine doesn't capture them (confirmed by reading
// run_http -- see docs/ai-feature.md discussion), so offering them here
// would suggest a reference that fails at run time.
const OUTPUT_FIELDS_BY_TYPE: Record<string, string[]> = {
  http: ["status_code", "body"],
  script: ["result"],
  conditional: ["branch", "value"],
  delay: [],
};

const AUTH_TYPES = ["none", "bearer", "basic", "custom"] as const;
type AuthType = (typeof AUTH_TYPES)[number];

function HttpForm({
  config,
  onChange,
}: {
  config: Record<string, unknown>;
  onChange: (config: Record<string, unknown>) => void;
}) {
  const [method, setMethod] = useState(String(config.method ?? "GET"));
  const [url, setUrl] = useState(String(config.url ?? ""));
  const [headersText, setHeadersText] = useState(
    JSON.stringify(config.headers ?? {}, null, 2),
  );
  const [bodyText, setBodyText] = useState(
    config.body ? JSON.stringify(config.body, null, 2) : "",
  );
  const [jsonError, setJsonError] = useState<string | null>(null);

  const [authType, setAuthType] = useState<AuthType>("none");
  const [authValue, setAuthValue] = useState("");
  const [authHeaderName, setAuthHeaderName] = useState("X-Api-Key");

  const [curlText, setCurlText] = useState("");
  const [curlError, setCurlError] = useState<string | null>(null);

  useEffect(() => {
    try {
      const headers = headersText.trim() ? JSON.parse(headersText) : {};
      const body = bodyText.trim() ? JSON.parse(bodyText) : null;
      setJsonError(null);
      onChange({ method, url, headers, body });
      // eslint-disable-next-line react-hooks/exhaustive-deps
    } catch {
      setJsonError("Headers/body must be valid JSON.");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [method, url, headersText, bodyText]);

  // Applies the chosen auth type as a header -- a UI convenience only
  // (Prompts/08-workflow-completeness.md item 5: "isi manual per-step, no
  // reusable secret system"). The value is written into headers as plain
  // text on save, same as anything else typed into the Headers field.
  function applyAuth() {
    if (authType === "none" || !authValue) return;
    let headers: Record<string, unknown> = {};
    try {
      headers = headersText.trim() ? JSON.parse(headersText) : {};
    } catch {
      headers = {};
    }
    if (authType === "bearer") {
      headers.Authorization = `Bearer ${authValue}`;
    } else if (authType === "basic") {
      headers.Authorization = `Basic ${btoa(authValue)}`;
    } else if (authType === "custom") {
      headers[authHeaderName || "X-Api-Key"] = authValue;
    }
    setHeadersText(JSON.stringify(headers, null, 2));
  }

  function applyCurl() {
    try {
      const parsed = parseCurlCommand(curlText);
      setMethod(parsed.method);
      setUrl(parsed.url);
      setHeadersText(JSON.stringify(parsed.headers, null, 2));
      setBodyText(parsed.body != null ? JSON.stringify(parsed.body, null, 2) : "");
      setCurlError(null);
      setCurlText("");
    } catch (e) {
      // Parse failure surfaces a clear inline error and touches nothing
      // else -- never a silent partial fill.
      setCurlError(errorMessage(e));
    }
  }

  return (
    <div className="space-y-3">
      <div className="space-y-1 rounded-md border p-2">
        <Label className="text-xs">Import from curl</Label>
        <Textarea
          className="font-mono text-xs"
          value={curlText}
          onChange={(e) => setCurlText(e.target.value)}
          rows={2}
          placeholder={`curl -X POST https://... -H "Content-Type: application/json" -d '{"a":1}'`}
        />
        <Button type="button" variant="outline" size="sm" onClick={applyCurl} disabled={!curlText.trim()}>
          Parse and fill in
        </Button>
        {curlError && <ErrorState message={curlError} />}
      </div>

      <div className="space-y-1">
        <Label>Method</Label>
        <Select value={method} onValueChange={(value) => value && setMethod(value)}>
          <SelectTrigger>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {["GET", "POST", "PUT", "PATCH", "DELETE"].map((m) => (
              <SelectItem key={m} value={m}>
                {m}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="space-y-1">
        <Label>URL</Label>
        <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://..." />
      </div>

      <div className="space-y-1 rounded-md border p-2">
        <Label className="text-xs">Authorization</Label>
        <Select value={authType} onValueChange={(v) => v && setAuthType(v as AuthType)}>
          <SelectTrigger>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="none">None</SelectItem>
            <SelectItem value="bearer">Bearer token</SelectItem>
            <SelectItem value="basic">Basic (user:pass)</SelectItem>
            <SelectItem value="custom">Custom header</SelectItem>
          </SelectContent>
        </Select>
        {authType !== "none" && (
          <div className="flex gap-2">
            {authType === "custom" && (
              <Input
                className="w-32"
                value={authHeaderName}
                onChange={(e) => setAuthHeaderName(e.target.value)}
                placeholder="Header name"
              />
            )}
            <Input
              value={authValue}
              onChange={(e) => setAuthValue(e.target.value)}
              placeholder={authType === "basic" ? "user:pass" : "value"}
              className="flex-1"
            />
            <Button type="button" variant="outline" size="sm" onClick={applyAuth}>
              Apply
            </Button>
          </div>
        )}
        <p className="text-xs text-muted-foreground">
          Writes directly into the Headers field below -- not stored or reused elsewhere.
        </p>
      </div>

      <div className="space-y-1">
        <Label>Headers (JSON)</Label>
        <Textarea
          className="font-mono text-xs"
          value={headersText}
          onChange={(e) => setHeadersText(e.target.value)}
          rows={3}
        />
      </div>
      <div className="space-y-1">
        <Label>Body (JSON, optional)</Label>
        <Textarea
          className="font-mono text-xs"
          value={bodyText}
          onChange={(e) => setBodyText(e.target.value)}
          rows={4}
        />
      </div>
      {jsonError && <ErrorState message={jsonError} />}
    </div>
  );
}

function DelayForm({
  config,
  onChange,
}: {
  config: Record<string, unknown>;
  onChange: (config: Record<string, unknown>) => void;
}) {
  const [durationMs, setDurationMs] = useState(String(config.duration_ms ?? 1000));

  useEffect(() => {
    const n = Number(durationMs);
    onChange({ duration_ms: Number.isFinite(n) && n >= 0 ? n : 0 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [durationMs]);

  return (
    <div className="space-y-1">
      <Label>Duration (ms)</Label>
      <Input
        type="number"
        min={0}
        value={durationMs}
        onChange={(e) => setDurationMs(e.target.value)}
      />
    </div>
  );
}

function ScriptForm({
  config,
  onChange,
  ancestors = [],
}: {
  config: Record<string, unknown>;
  onChange: (config: Record<string, unknown>) => void;
  ancestors?: AncestorStep[];
}) {
  const [expression, setExpression] = useState(String(config.expression ?? ""));

  useEffect(() => {
    onChange({ expression });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [expression]);

  function insert(text: string) {
    setExpression((prev) => prev + text);
  }

  const referenceOptions = ancestors.flatMap((a) =>
    (OUTPUT_FIELDS_BY_TYPE[a.type] ?? []).map((field) => ({
      label: `steps.${a.id}.output.${field}`,
      value: `steps.${a.id}.output.${field}`,
    })),
  );

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1.5">
        <Label>Expression</Label>
        <Tooltip>
          <TooltipTrigger type="button">
            <Info className="size-3 text-muted-foreground" />
          </TooltipTrigger>
          <TooltipContent side="right" className="max-w-xs">
            <p className="font-medium text-xs">Access step outputs:</p>
            <code className="text-[10px]">steps["id"]["output"]["field"]</code>
            <p className="text-[10px] text-muted-foreground mt-1">Built-in functions: <code>str() int() float() len()</code></p>
            <p className="text-[10px] text-muted-foreground">Built-in modules: <code>json</code> <code>datetime</code> <code>math</code> <code>re</code> <code>random</code></p>
          </TooltipContent>
        </Tooltip>
      </div>
      <Textarea
        className="font-mono text-xs"
        value={expression}
        onChange={(e) => setExpression(e.target.value)}
        rows={4}
        placeholder="e.g. json.dumps({'count': len(steps['fetch']['output']['body'])})"
      />

      {referenceOptions.length > 0 && (
        <div className="space-y-1">
          <Label className="text-xs text-muted-foreground">Click to insert output field reference:</Label>
          <div className="flex flex-wrap gap-1">
            {referenceOptions.map((opt) => (
              <button
                key={opt.value}
                type="button"
                className="rounded border px-1.5 py-0.5 font-mono text-[10px] hover:bg-muted"
                onClick={() => insert(opt.value)}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function ConditionRowEditor({
  row,
  referenceOptions,
  onChange,
  onRemove,
}: {
  row: ConditionRow;
  referenceOptions: string[];
  onChange: (patch: Partial<ConditionRow>) => void;
  onRemove: () => void;
}) {
  return (
    <div className="space-y-1.5 rounded-md border p-2">
      <div className="flex items-center gap-1">
        <Select value={row.reference} onValueChange={(v) => v && onChange({ reference: v })}>
          <SelectTrigger className="flex-1">
            <SelectValue placeholder="Pick a field..." />
          </SelectTrigger>
          <SelectContent>
            {referenceOptions.map((opt) => (
              <SelectItem key={opt} value={opt} className="font-mono text-xs">
                {opt}
              </SelectItem>
            ))}
            {/* An ancestor-only dropdown can't represent a field this
                conditional already used before an upstream step changed --
                keep the current value selectable even if it's stale, so
                editing doesn't silently blank it out. */}
            {row.reference && !referenceOptions.includes(row.reference) && (
              <SelectItem value={row.reference} className="font-mono text-xs">
                {row.reference}
              </SelectItem>
            )}
          </SelectContent>
        </Select>
        <button
          type="button"
          onClick={onRemove}
          className="shrink-0 rounded p-1.5 text-muted-foreground hover:bg-muted hover:text-destructive"
          aria-label="Remove condition"
        >
          <X className="size-3.5" />
        </button>
      </div>
      <div className="flex items-center gap-1">
        <Select
          value={row.operator}
          onValueChange={(v) => v && onChange({ operator: v as ConditionOperator })}
        >
          <SelectTrigger className="flex-1">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {(Object.keys(OPERATOR_LABELS) as ConditionOperator[]).map((op) => (
              <SelectItem key={op} value={op}>
                {OPERATOR_LABELS[op]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {!VALUELESS_OPERATORS.has(row.operator) && (
          <Input
            value={row.value}
            onChange={(e) => onChange({ value: e.target.value })}
            placeholder="value"
            className="flex-1"
          />
        )}
      </div>
    </div>
  );
}

function ConditionalForm({
  config,
  onChange,
  ancestors = [],
}: {
  config: Record<string, unknown>;
  onChange: (config: Record<string, unknown>) => void;
  ancestors?: AncestorStep[];
}) {
  const initialParsed = expressionToRows(String(config.expression ?? ""));
  const [mode, setMode] = useState<"rows" | "raw">(initialParsed.mode);
  const [rows, setRows] = useState<ConditionRow[]>(
    initialParsed.mode === "rows" ? initialParsed.rows : [],
  );
  const [rawExpression, setRawExpression] = useState(
    initialParsed.mode === "raw" ? initialParsed.expression : "",
  );

  // if_true/if_false are structural -- they're set by which of the node's
  // two branch buttons ("+ if true" / "+ if false") was clicked, not free
  // text here. Shown read-only so the user can see what's wired up, and
  // passed through unchanged on save rather than being editable.
  const ifTrue = Array.isArray(config.if_true) ? (config.if_true as string[]) : [];
  const ifFalse = Array.isArray(config.if_false) ? (config.if_false as string[]) : [];

  useEffect(() => {
    const expression = mode === "rows" ? rowsToExpression(rows) : rawExpression;
    onChange({ expression, if_true: ifTrue, if_false: ifFalse });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, rows, rawExpression]);

  const referenceOptions = ancestors.flatMap((a) =>
    (OUTPUT_FIELDS_BY_TYPE[a.type] ?? []).map((field) => `steps.${a.id}.output.${field}`),
  );

  // Switching tabs keeps the two representations in sync instead of
  // silently discarding whichever one the user isn't looking at: leaving
  // "rows" re-parses the compiled string as raw text (always succeeds, since
  // it's exactly what rowsToExpression just produced); leaving "raw" tries
  // to re-parse the hand-edited text into rows, but only actually switches
  // if that succeeds -- an unparseable raw edit stays in Raw mode rather
  // than losing what was typed.
  function handleModeChange(next: "rows" | "raw") {
    if (next === mode) return;
    if (next === "raw") {
      setRawExpression(rowsToExpression(rows));
      setMode("raw");
    } else {
      const parsed = expressionToRows(rawExpression);
      if (parsed.mode === "rows") {
        setRows(parsed.rows);
        setMode("rows");
      }
    }
  }

  return (
    <div className="space-y-3">
      <Tabs value={mode} onValueChange={(v) => v && handleModeChange(v as typeof mode)}>
        <TabsList>
          <TabsTrigger value="rows">Builder</TabsTrigger>
          <TabsTrigger value="raw">Raw expression</TabsTrigger>
        </TabsList>
      </Tabs>

      {mode === "rows" ? (
        <div className="space-y-2">
          {rows.length === 0 && (
            <p className="text-xs text-muted-foreground">No conditions yet -- add one below.</p>
          )}
          {rows.map((row, i) => (
            <ConditionRowEditor
              key={i}
              row={row}
              referenceOptions={referenceOptions}
              onChange={(patch) =>
                setRows((prev) => prev.map((r, idx) => (idx === i ? { ...r, ...patch } : r)))
              }
              onRemove={() => setRows((prev) => prev.filter((_, idx) => idx !== i))}
            />
          ))}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setRows((prev) => [...prev, emptyRow(referenceOptions[0] ?? "")])}
          >
            + Add Condition
          </Button>
          {rows.length > 0 && (
            <p className="font-mono text-xs text-muted-foreground">= {rowsToExpression(rows)}</p>
          )}
        </div>
      ) : (
        <div className="space-y-1">
          <Label>Expression</Label>
          <Textarea
            className="font-mono text-xs"
            value={rawExpression}
            onChange={(e) => setRawExpression(e.target.value)}
            rows={3}
            placeholder="e.g. count > 10"
          />
          <p className="text-xs text-muted-foreground">
            For anything the Builder tab can't represent (OR logic, custom functions, etc).
            Switching to Builder re-parses this text; if it can't be represented as conditions,
            it stays here unchanged.
          </p>
        </div>
      )}

      <div className="space-y-1 text-xs text-muted-foreground">
        <p>If true: {ifTrue.length ? ifTrue.join(", ") : "(add via the + if true button)"}</p>
        <p>If false: {ifFalse.length ? ifFalse.join(", ") : "(add via the + if false button)"}</p>
      </div>
    </div>
  );
}

function RetryTimeoutForm({
  retry,
  timeoutMs,
  onChange,
}: {
  retry: RetryConfig;
  timeoutMs: number;
  onChange: (retry: RetryConfig, timeoutMs: number) => void;
}) {
  const [maxAttempts, setMaxAttempts] = useState(String(retry.max_attempts));
  const [backoff, setBackoff] = useState<RetryConfig["backoff"]>(retry.backoff);
  const [initialDelayMs, setInitialDelayMs] = useState(String(retry.initial_delay_ms));
  const [maxDelayMs, setMaxDelayMs] = useState(String(retry.max_delay_ms));
  const [timeout, setTimeoutMs] = useState(String(timeoutMs));

  useEffect(() => {
    onChange(
      {
        max_attempts: Math.max(1, Number(maxAttempts) || 1),
        backoff,
        initial_delay_ms: Math.max(0, Number(initialDelayMs) || 0),
        max_delay_ms: Math.max(0, Number(maxDelayMs) || 0),
      },
      Math.max(1, Number(timeout) || 1),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [maxAttempts, backoff, initialDelayMs, maxDelayMs, timeout]);

  return (
    <div className="space-y-2 rounded-md border p-2">
      <Label className="text-xs">Retry & timeout</Label>
      <div className="grid grid-cols-2 gap-2">
        <div className="space-y-1">
          <Label className="text-xs text-muted-foreground">Max attempts</Label>
          <Input
            type="number"
            min={1}
            max={10}
            value={maxAttempts}
            onChange={(e) => setMaxAttempts(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label className="text-xs text-muted-foreground">Backoff</Label>
          <Select value={backoff} onValueChange={(v) => v && setBackoff(v as RetryConfig["backoff"])}>
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="exponential">Exponential</SelectItem>
              <SelectItem value="fixed">Fixed</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-1">
          <Label className="text-xs text-muted-foreground">Initial delay (ms)</Label>
          <Input
            type="number"
            min={0}
            value={initialDelayMs}
            onChange={(e) => setInitialDelayMs(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label className="text-xs text-muted-foreground">Max delay (ms)</Label>
          <Input
            type="number"
            min={0}
            value={maxDelayMs}
            onChange={(e) => setMaxDelayMs(e.target.value)}
          />
        </div>
        <div className="col-span-2 space-y-1">
          <Label className="text-xs text-muted-foreground">Step timeout (ms)</Label>
          <Input type="number" min={1} value={timeout} onChange={(e) => setTimeoutMs(e.target.value)} />
        </div>
      </div>
    </div>
  );
}

const DEFAULT_RETRY: RetryConfig = {
  max_attempts: 1,
  backoff: "exponential",
  initial_delay_ms: 1000,
  max_delay_ms: 30000,
};
const DEFAULT_TIMEOUT_MS = 30000;

export function StepConfigSheet({
  step,
  open,
  onOpenChange,
  onSave,
  onRename,
  onSaveRetryTimeout,
  ancestors,
}: StepConfigSheetProps) {
  // Local draft, committed to the parent's DAG state only on "Save" -- so
  // closing without saving (Escape, click-away) discards edits instead of
  // silently applying half-typed JSON.
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [nameDraft, setNameDraft] = useState("");
  const [retryDraft, setRetryDraft] = useState<RetryConfig>(DEFAULT_RETRY);
  const [timeoutDraft, setTimeoutDraft] = useState(DEFAULT_TIMEOUT_MS);

  // "Adjust state during render" (React's own pattern for this, not a
  // workaround) instead of syncing via useEffect: an effect only runs
  // AFTER the render that first mounts HttpForm/ConditionalForm/etc. with
  // `key={step.id}`, so on the very render where `step` changes, those
  // sub-forms would still mount reading the PREVIOUS (stale, possibly
  // empty) `draft` -- their own useState initializers only run once at
  // mount, so that stale snapshot sticks even after the effect fires a
  // moment later. Comparing against a ref and updating draft synchronously
  // in the render body (not in an effect) fixes it: React discards this
  // render and immediately re-renders with the corrected draft *before*
  // anything commits/paints, so the sub-forms mount with real values the
  // first time, not one render behind. This was the actual cause of a
  // reported bug where reopening an existing HTTP step showed an empty URL
  // field (Method still showed "GET" only by coincidence -- that's also
  // the empty-config fallback default).
  const lastStepRef = useRef<BuilderStep | null>(null);
  if (lastStepRef.current !== step) {
    lastStepRef.current = step;
    setDraft(step?.config ?? {});
    setNameDraft(step?.name ?? "");
    setRetryDraft(step?.retry ?? DEFAULT_RETRY);
    setTimeoutDraft(step?.timeout_ms ?? DEFAULT_TIMEOUT_MS);
  }

  if (!step) return null;

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-[420px] sm:max-w-[420px]">
        <SheetHeader>
          <SheetTitle>
            Configure <span className="font-mono text-sm">{step.id}</span>
          </SheetTitle>
        </SheetHeader>
        <div className="mt-2 flex-1 space-y-4 overflow-auto px-4 pb-4">
          <div className="space-y-1">
            <Label>Name</Label>
            <Input
              value={nameDraft}
              onChange={(e) => {
                setNameDraft(e.target.value);
                onRename?.(step.id, e.target.value);
              }}
              placeholder={step.id}
            />
            <p className="text-xs text-muted-foreground">
              Optional -- defaults to <span className="font-mono">{step.id}</span>
            </p>
          </div>
          {/* keyed on step.id: each sub-form owns its own draft state
              internally (method/url/etc.), initialized once on mount --
              without this key, switching to a different step of the same
              type would reuse the mounted instance and keep showing the
              previous step's values. */}
          {step.type === "http" && <HttpForm key={step.id} config={draft} onChange={setDraft} />}
          {step.type === "delay" && (
            <DelayForm key={step.id} config={draft} onChange={setDraft} />
          )}
          {step.type === "script" && (
            <ScriptForm key={step.id} config={draft} onChange={setDraft} ancestors={ancestors} />
          )}
          {step.type === "conditional" && (
            <ConditionalForm key={step.id} config={draft} onChange={setDraft} ancestors={ancestors} />
          )}

          <RetryTimeoutForm
            key={`${step.id}-retry`}
            retry={retryDraft}
            timeoutMs={timeoutDraft}
            onChange={(retry, timeoutMs) => {
              setRetryDraft(retry);
              setTimeoutDraft(timeoutMs);
            }}
          />

          <Button
            className="w-full"
            onClick={() => {
              onSave(step.id, draft);
              onSaveRetryTimeout?.(step.id, retryDraft, timeoutDraft);
              onOpenChange(false);
            }}
          >
            Save
          </Button>
        </div>
      </SheetContent>
    </Sheet>
  );
}
