import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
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
import { parseCurlCommand } from "@/lib/curl-parser";
import type { BuilderStep, RetryConfig } from "@/lib/builder-state";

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
}: {
  config: Record<string, unknown>;
  onChange: (config: Record<string, unknown>) => void;
}) {
  const [expression, setExpression] = useState(String(config.expression ?? ""));

  useEffect(() => {
    onChange({ expression });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [expression]);

  return (
    <div className="space-y-1">
      <Label>Expression</Label>
      <Textarea
        className="font-mono text-xs"
        value={expression}
        onChange={(e) => setExpression(e.target.value)}
        rows={4}
        placeholder="A safe arithmetic/string expression -- no imports, no arbitrary code."
      />
    </div>
  );
}

const OPERATOR_SNIPPETS: { label: string; snippet: string }[] = [
  { label: "contains", snippet: " in " },
  { label: "not contains", snippet: " not in " },
  { label: "is empty", snippet: ' == ""' },
  { label: "is not empty", snippet: ' != ""' },
  { label: "is", snippet: " == " },
  { label: "is not", snippet: " != " },
];

function ConditionalForm({
  config,
  onChange,
  ancestors = [],
}: {
  config: Record<string, unknown>;
  onChange: (config: Record<string, unknown>) => void;
  ancestors?: AncestorStep[];
}) {
  const [expression, setExpression] = useState(String(config.expression ?? ""));
  // if_true/if_false are structural -- they're set by which of the node's
  // two branch buttons ("+ if true" / "+ if false") was clicked, not free
  // text here. Shown read-only so the user can see what's wired up, and
  // passed through unchanged on save rather than being editable.
  const ifTrue = Array.isArray(config.if_true) ? (config.if_true as string[]) : [];
  const ifFalse = Array.isArray(config.if_false) ? (config.if_false as string[]) : [];

  useEffect(() => {
    onChange({ expression, if_true: ifTrue, if_false: ifFalse });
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
    <div className="space-y-3">
      <div className="space-y-1">
        <Label>Expression</Label>
        <Textarea
          className="font-mono text-xs"
          value={expression}
          onChange={(e) => setExpression(e.target.value)}
          rows={3}
          placeholder="e.g. count > 10"
        />
      </div>

      {referenceOptions.length > 0 && (
        <div className="space-y-1">
          <Label className="text-xs">Insert a reference</Label>
          <div className="flex flex-wrap gap-1">
            {referenceOptions.map((opt) => (
              <button
                key={opt.value}
                type="button"
                className="rounded border px-2 py-0.5 font-mono text-xs hover:bg-muted"
                onClick={() => insert(opt.value)}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="space-y-1">
        <Label className="text-xs">Insert an operator</Label>
        <div className="flex flex-wrap gap-1">
          {OPERATOR_SNIPPETS.map((op) => (
            <button
              key={op.label}
              type="button"
              className="rounded border px-2 py-0.5 text-xs hover:bg-muted"
              onClick={() => insert(op.snippet)}
            >
              {op.label}
            </button>
          ))}
        </div>
      </div>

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

  useEffect(() => {
    setDraft(step?.config ?? {});
    setNameDraft(step?.name ?? "");
    setRetryDraft(step?.retry ?? DEFAULT_RETRY);
    setTimeoutDraft(step?.timeout_ms ?? DEFAULT_TIMEOUT_MS);
  }, [step]);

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
            <ScriptForm key={step.id} config={draft} onChange={setDraft} />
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
