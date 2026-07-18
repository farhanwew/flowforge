import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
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
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";
import type { TriggerConfig, WebhookProvider } from "@/lib/trigger-config";

// Etc/GMT-N is the POSIX-inverted fixed-offset zone (Etc/GMT-7 = UTC+7,
// not UTC-7) -- deliberately not Asia/Jakarta-style zones here: a fixed
// offset never shifts for DST/political changes, which Indonesia's three
// zones don't observe anyway, so the simpler fixed-offset name is exactly
// as correct and avoids the free-text field's typo/format confusion this
// replaces (was a plain <Input>, e.g. someone typing "UTC+7" -- rejected
// by the backend's zoneinfo validation with no explanation why).
const TIMEZONE_OPTIONS = [
  { label: "WIB (UTC+7)", value: "Etc/GMT-7" },
  { label: "WITA (UTC+8)", value: "Etc/GMT-8" },
  { label: "WIT (UTC+9)", value: "Etc/GMT-9" },
  { label: "UTC", value: "UTC" },
] as const;
import {
  cronToPreset,
  DEFAULT_PRESET,
  presetToCron,
  WEEKDAY_LABELS,
  type CronPreset,
} from "@/lib/cron-builder";

interface TriggerConfigSheetProps {
  trigger: TriggerConfig;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSave: (trigger: TriggerConfig) => void;
  /** Edit-existing-workflow mode. Trigger *type* switching (schedule <->
   * webhook <-> manual) is still blocked here -- WorkflowBuilderPage's save
   * flow only knows how to reconcile "same type, changed cron/timezone"
   * against the existing schedule row, not a type change (which would mean
   * deciding whether to deactivate/delete the old trigger and provision a
   * new one). Editing the cron/timezone of an EXISTING schedule trigger is
   * allowed. See Prompts/10-trigger-ux.md. */
  readOnly?: boolean;
}

function CronPresetEditor({
  preset,
  onChange,
}: {
  preset: CronPreset;
  onChange: (preset: CronPreset) => void;
}) {
  return (
    <div className="space-y-3 rounded-md border p-3">
      <div className="space-y-1">
        <Label>Repeats</Label>
        <Select
          value={preset.kind}
          onValueChange={(v) => {
            if (v === "hourly") onChange({ kind: "hourly", everyMinutes: 15 });
            else if (v === "daily") onChange({ kind: "daily", hour: 9, minute: 0 });
            else if (v === "weekly") onChange({ kind: "weekly", hour: 9, minute: 0, days: [1] });
          }}
        >
          <SelectTrigger>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="hourly">Hourly</SelectItem>
            <SelectItem value="daily">Daily</SelectItem>
            <SelectItem value="weekly">Weekly</SelectItem>
          </SelectContent>
        </Select>
      </div>

      {preset.kind === "hourly" && (
        <div className="space-y-1">
          <Label>Every N minutes</Label>
          <Input
            type="number"
            min={1}
            max={59}
            value={preset.everyMinutes}
            onChange={(e) =>
              onChange({ kind: "hourly", everyMinutes: Number(e.target.value) || 1 })
            }
          />
        </div>
      )}

      {preset.kind === "daily" && (
        <div className="space-y-1">
          <Label>Time of day</Label>
          <Input
            type="time"
            value={`${String(preset.hour).padStart(2, "0")}:${String(preset.minute).padStart(2, "0")}`}
            onChange={(e) => {
              const [h, m] = e.target.value.split(":").map(Number);
              onChange({ kind: "daily", hour: h || 0, minute: m || 0 });
            }}
          />
        </div>
      )}

      {preset.kind === "weekly" && (
        <>
          <div className="space-y-1">
            <Label>Time of day</Label>
            <Input
              type="time"
              value={`${String(preset.hour).padStart(2, "0")}:${String(preset.minute).padStart(2, "0")}`}
              onChange={(e) => {
                const [h, m] = e.target.value.split(":").map(Number);
                onChange({ ...preset, hour: h || 0, minute: m || 0 });
              }}
            />
          </div>
          <div className="space-y-1">
            <Label>On these days</Label>
            <div className="flex gap-1">
              {WEEKDAY_LABELS.map((label, day) => {
                const selected = preset.days.includes(day);
                return (
                  <button
                    key={day}
                    type="button"
                    onClick={() =>
                      onChange({
                        ...preset,
                        days: selected
                          ? preset.days.filter((d) => d !== day)
                          : [...preset.days, day],
                      })
                    }
                    className={cn(
                      "size-8 rounded-md border text-xs font-medium",
                      selected
                        ? "border-primary bg-primary text-primary-foreground"
                        : "hover:bg-muted",
                    )}
                    aria-pressed={selected}
                  >
                    {label[0]}
                  </button>
                );
              })}
            </div>
          </div>
        </>
      )}

      <p className="font-mono text-xs text-muted-foreground">= {presetToCron(preset)}</p>
    </div>
  );
}

export function TriggerConfigSheet({
  trigger,
  open,
  onOpenChange,
  onSave,
  readOnly,
}: TriggerConfigSheetProps) {
  const [type, setType] = useState<TriggerConfig["type"]>(trigger.type);
  const [cronExpr, setCronExpr] = useState(
    trigger.type === "schedule" ? trigger.cronExpr : "0 * * * *",
  );
  const [timezone, setTimezone] = useState(
    trigger.type === "schedule" ? trigger.timezone : "UTC",
  );
  const [cronMode, setCronMode] = useState<"custom" | "preset">("custom");
  const [preset, setPreset] = useState<CronPreset>(DEFAULT_PRESET);
  const [webhookProvider, setWebhookProvider] = useState<WebhookProvider>(
    trigger.type === "webhook" ? trigger.provider : "generic",
  );

  // Re-sync the draft whenever the sheet is (re)opened -- same
  // discard-on-close-without-save contract as StepConfigSheet.
  useEffect(() => {
    if (!open) return;
    setType(trigger.type);
    const initialCron = trigger.type === "schedule" ? trigger.cronExpr : "0 * * * *";
    setCronExpr(initialCron);
    setTimezone(trigger.type === "schedule" ? trigger.timezone : "UTC");
    setWebhookProvider(trigger.type === "webhook" ? trigger.provider : "generic");
    // Best-effort: if the existing cron matches a preset shape, open in
    // Preset mode showing it decomposed; otherwise (hand-written/complex
    // expression) default to Custom so nothing is silently reinterpreted.
    const parsed = cronToPreset(initialCron);
    if (parsed) {
      setPreset(parsed);
      setCronMode("preset");
    } else {
      setPreset(DEFAULT_PRESET);
      setCronMode("custom");
    }
  }, [open, trigger]);

  // readOnly only blocks trigger-*type* switching (see the prop doc above)
  // -- schedule-detail fields (cron/timezone) stay editable so an edit-mode
  // save can PATCH the existing schedule instead of being locked out
  // entirely.
  const typeLocked = readOnly;

  function handleSave() {
    const finalCron = cronMode === "preset" ? presetToCron(preset) : cronExpr;
    if (type === "schedule") {
      onSave({ type: "schedule", cronExpr: finalCron, timezone });
    } else if (type === "webhook") {
      onSave({ type: "webhook", provider: webhookProvider });
    } else {
      onSave({ type });
    }
    onOpenChange(false);
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-[380px] sm:max-w-[380px]">
        <SheetHeader>
          <SheetTitle>How should this workflow be triggered?</SheetTitle>
        </SheetHeader>
        <div className="mt-2 flex-1 space-y-4 px-4 pb-4">
          {typeLocked && (
            <p className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-800">
              Trigger type can't be changed while editing an existing workflow -- switching
              between manual/schedule/webhook needs to be done by deleting and recreating the
              trigger for now. Schedule timing below can still be edited and saved.
            </p>
          )}
          <div className="space-y-1">
            <Label>Trigger type</Label>
            <Select
              value={type}
              onValueChange={(v) => v && setType(v as TriggerConfig["type"])}
              disabled={typeLocked}
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="manual">Manual</SelectItem>
                <SelectItem value="schedule">Schedule (cron)</SelectItem>
                <SelectItem value="webhook">Webhook</SelectItem>
              </SelectContent>
            </Select>
          </div>

          {type === "manual" && (
            <p className="text-sm text-muted-foreground">
              This workflow only runs when someone clicks "Trigger run" on the workflow page.
            </p>
          )}

          {type === "schedule" && (
            <>
              <Tabs value={cronMode} onValueChange={(v) => v && setCronMode(v as typeof cronMode)}>
                <TabsList>
                  <TabsTrigger value="preset">Preset</TabsTrigger>
                  <TabsTrigger value="custom">Custom expression</TabsTrigger>
                </TabsList>
              </Tabs>

              {cronMode === "preset" ? (
                <CronPresetEditor preset={preset} onChange={setPreset} />
              ) : (
                <div className="space-y-1">
                  <Label>Cron expression</Label>
                  <Input
                    value={cronExpr}
                    onChange={(e) => setCronExpr(e.target.value)}
                    placeholder="0 * * * *"
                    className="font-mono"
                  />
                </div>
              )}

              <div className="space-y-1">
                <Label>Timezone</Label>
                <Select value={timezone} onValueChange={(value) => value && setTimezone(value)}>
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {TIMEZONE_OPTIONS.map((tz) => (
                      <SelectItem key={tz.value} value={tz.value}>
                        {tz.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </>
          )}

          {type === "webhook" && (
            <>
              <div className="space-y-1">
                <Label>Provider</Label>
                <Select
                  value={webhookProvider}
                  onValueChange={(v) => v && setWebhookProvider(v as WebhookProvider)}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="github">GitHub</SelectItem>
                    <SelectItem value="generic">Generic (passthrough)</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <p className="text-sm text-muted-foreground">
                {webhookProvider === "github"
                  ? "Paste the generated secret into GitHub → Settings → Webhooks → Secret. GitHub will sign each request with it."
                  : "Any service can POST to this URL. Requests without a signature header are accepted as-is."}
              </p>
            </>
          )}

          <Button className="w-full" onClick={handleSave}>
            Done
          </Button>
        </div>
      </SheetContent>
    </Sheet>
  );
}
