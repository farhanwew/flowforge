import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { ErrorState } from "@/components/ErrorState";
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
import type { BuilderStep } from "@/lib/builder-state";

interface StepConfigSheetProps {
  step: BuilderStep | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSave: (id: string, config: Record<string, unknown>) => void;
  onRename?: (id: string, name: string) => void;
}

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

  return (
    <div className="space-y-3">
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

function ConditionalForm({
  config,
  onChange,
}: {
  config: Record<string, unknown>;
  onChange: (config: Record<string, unknown>) => void;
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
      <div className="space-y-1 text-xs text-muted-foreground">
        <p>If true: {ifTrue.length ? ifTrue.join(", ") : "(add via the + if true button)"}</p>
        <p>If false: {ifFalse.length ? ifFalse.join(", ") : "(add via the + if false button)"}</p>
      </div>
    </div>
  );
}

export function StepConfigSheet({ step, open, onOpenChange, onSave, onRename }: StepConfigSheetProps) {
  // Local draft, committed to the parent's DAG state only on "Save" -- so
  // closing without saving (Escape, click-away) discards edits instead of
  // silently applying half-typed JSON.
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [nameDraft, setNameDraft] = useState("");

  useEffect(() => {
    setDraft(step?.config ?? {});
    setNameDraft(step?.name ?? "");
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
            <ConditionalForm key={step.id} config={draft} onChange={setDraft} />
          )}
          <Button
            className="w-full"
            onClick={() => {
              onSave(step.id, draft);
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
