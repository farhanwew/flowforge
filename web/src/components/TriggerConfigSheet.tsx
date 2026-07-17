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
import type { TriggerConfig } from "@/lib/trigger-config";

interface TriggerConfigSheetProps {
  trigger: TriggerConfig;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSave: (trigger: TriggerConfig) => void;
  /** Edit-existing-workflow mode: display only. Correctly reconciling a
   * changed schedule (new row vs. PATCH the existing one) against what
   * else might reference it is real complexity intentionally out of scope
   * for this phase -- see Prompts/08-workflow-completeness.md item 4 and
   * WorkflowBuilderPage's load-effect comment. */
  readOnly?: boolean;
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

  // Re-sync the draft whenever the sheet is (re)opened -- same
  // discard-on-close-without-save contract as StepConfigSheet.
  useEffect(() => {
    if (!open) return;
    setType(trigger.type);
    setCronExpr(trigger.type === "schedule" ? trigger.cronExpr : "0 * * * *");
    setTimezone(trigger.type === "schedule" ? trigger.timezone : "UTC");
  }, [open, trigger]);

  function handleSave() {
    if (type === "schedule") {
      onSave({ type: "schedule", cronExpr, timezone });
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
          {readOnly && (
            <p className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-800">
              Trigger settings can't be changed while editing an existing workflow yet. Manage
              schedules from the workflow's own page instead.
            </p>
          )}
          <div className="space-y-1">
            <Label>Trigger type</Label>
            <Select
              value={type}
              onValueChange={(v) => v && setType(v as TriggerConfig["type"])}
              disabled={readOnly}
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
              <div className="space-y-1">
                <Label>Cron expression</Label>
                <Input
                  value={cronExpr}
                  onChange={(e) => setCronExpr(e.target.value)}
                  placeholder="0 * * * *"
                  className="font-mono"
                  disabled={readOnly}
                />
              </div>
              <div className="space-y-1">
                <Label>Timezone</Label>
                <Input
                  value={timezone}
                  onChange={(e) => setTimezone(e.target.value)}
                  disabled={readOnly}
                />
              </div>
            </>
          )}

          {type === "webhook" && (
            <p className="text-sm text-muted-foreground">
              A webhook URL and signing secret will be generated after you save this workflow --
              the secret is shown once, so copy it then.
            </p>
          )}

          {!readOnly && (
            <Button className="w-full" onClick={handleSave}>
              Done
            </Button>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
