import { CircleHelp, Clock, Code2, GitBranch, Globe } from "lucide-react";

export interface StepInfo {
  id: string;
  type: string;
  config: Record<string, unknown>;
  depends_on: string[];
  status?: string;
}

const STEP_ICON: Record<string, typeof Globe> = {
  http: Globe,
  delay: Clock,
  script: Code2,
  conditional: GitBranch,
};

export function StepInfoContent({ step }: { step: StepInfo }) {
  const Icon = STEP_ICON[step.type] ?? CircleHelp;

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <Icon className="size-5 text-muted-foreground" />
        <div>
          <span className="text-lg font-semibold">{step.id}</span>
          <span className="ml-2 rounded bg-muted px-2 py-0.5 text-xs uppercase text-muted-foreground">
            {step.type}
          </span>
          {step.status && (
            <span className="ml-2 text-xs text-muted-foreground capitalize">
              {step.status}
            </span>
          )}
        </div>
      </div>

      {step.type === "http" && (
        <div className="space-y-2">
          <div className="flex gap-4 text-sm">
            <span className="text-muted-foreground">Method:</span>
            <span className="font-medium">{String(step.config.method ?? "GET")}</span>
          </div>
          <div className="flex gap-4 text-sm">
            <span className="text-muted-foreground">URL:</span>
            <span className="font-mono break-all">{String(step.config.url ?? "")}</span>
          </div>
        </div>
      )}

      {step.type === "delay" && (
        <div className="flex gap-4 text-sm">
          <span className="text-muted-foreground">Duration:</span>
          <span className="font-medium">{String(step.config.duration_ms ?? 0)}ms</span>
        </div>
      )}

      {step.type === "script" && (
        <div className="space-y-1">
          <span className="text-xs text-muted-foreground">Expression</span>
          <pre className="rounded bg-muted p-2 font-mono text-xs whitespace-pre-wrap break-all">
            {String(step.config.expression ?? "")}
          </pre>
        </div>
      )}

      {step.type === "conditional" && (
        <div className="space-y-1">
          <span className="text-xs text-muted-foreground">Expression</span>
          <pre className="rounded bg-muted p-2 font-mono text-xs whitespace-pre-wrap break-all">
            {String(step.config.expression ?? "")}
          </pre>
        </div>
      )}

      {step.depends_on.length > 0 && (
        <div>
          <span className="text-xs text-muted-foreground">Depends on</span>
          <div className="mt-1 flex flex-wrap gap-1">
            {step.depends_on.map((dep) => (
              <span key={dep} className="rounded bg-muted px-2 py-0.5 font-mono text-xs">
                {dep}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

interface StepInfoDialogProps {
  step: StepInfo | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function StepInfoDialog({ step, open, onOpenChange }: StepInfoDialogProps) {
  if (!open || !step) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="fixed inset-0 bg-black/20" onClick={() => onOpenChange(false)} />
      <div className="relative z-50 h-full w-[400px] overflow-auto bg-popover p-4 shadow-lg border-l">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-base font-semibold">Step Details</h2>
          <button onClick={() => onOpenChange(false)} className="text-muted-foreground hover:text-foreground">&times;</button>
        </div>
        <StepInfoContent step={step} />
      </div>
    </div>
  );
}
