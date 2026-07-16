import { Handle, Position } from "@xyflow/react";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Command,
  CommandGroup,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { BuilderStepType } from "@/lib/builder-state";

const STEP_TYPE_OPTIONS: { value: BuilderStepType; label: string }[] = [
  { value: "http", label: "HTTP request" },
  { value: "delay", label: "Delay" },
  { value: "script", label: "Script (expression)" },
];

export interface BuilderStepNodeData {
  stepId: string;
  // A plain string, not BuilderStepType -- an AI-generated DAG can seed the
  // canvas with a "conditional" node (see builder-state.ts), which this
  // node still has to render (just without +/- editing support for it).
  stepType: string;
  onAddChild: (parentId: string, stepType: BuilderStepType) => void;
  onDelete: (id: string) => void;
  onConfigure: (id: string) => void;
  /** Root node can't be deleted -- there must always be at least one step,
   * and "delete the only node" has no sensible reconnect target. */
  isRoot: boolean;
}

export function BuilderStepNode({ data }: { data: BuilderStepNodeData }) {
  const [pickerOpen, setPickerOpen] = useState(false);

  return (
    <div className="relative">
      <Handle type="target" position={Position.Left} />

      <button
        type="button"
        onClick={() => data.onConfigure(data.stepId)}
        className="flex w-full flex-col items-start gap-0.5 rounded-lg border bg-card px-3 py-2 text-left shadow-sm hover:border-primary"
      >
        <span className="text-xs uppercase text-muted-foreground">{data.stepType}</span>
        <span className="truncate text-sm font-medium">{data.stepId}</span>
      </button>

      {!data.isRoot && (
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          className="absolute -top-2 -right-2 rounded-full border bg-background"
          onClick={(e) => {
            e.stopPropagation();
            data.onDelete(data.stepId);
          }}
          aria-label={`Delete step ${data.stepId}`}
        >
          <Trash2 className="size-3" />
        </Button>
      )}

      <Popover open={pickerOpen} onOpenChange={setPickerOpen}>
        <PopoverTrigger
          render={
            <Button
              type="button"
              variant="outline"
              size="icon-xs"
              className="absolute -bottom-2 -right-2 rounded-full"
              onClick={(e) => e.stopPropagation()}
              aria-label={`Add step after ${data.stepId}`}
            >
              <Plus className="size-3" />
            </Button>
          }
        />
        <PopoverContent className="w-48 p-0" onClick={(e) => e.stopPropagation()}>
          <Command>
            <CommandList>
              <CommandGroup>
                {STEP_TYPE_OPTIONS.map((opt) => (
                  <CommandItem
                    key={opt.value}
                    onSelect={() => {
                      data.onAddChild(data.stepId, opt.value);
                      setPickerOpen(false);
                    }}
                  >
                    {opt.label}
                  </CommandItem>
                ))}
              </CommandGroup>
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>

      <Handle type="source" position={Position.Right} />
    </div>
  );
}
