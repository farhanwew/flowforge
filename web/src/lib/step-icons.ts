import { Clock, Code2, GitBranch, Globe } from "lucide-react";

// Single source of truth for step-type -> icon, shared between the
// builder's tree panel (BuilderStepList) and the read-only DAG viewer
// (DagCanvas) -- same reasoning as lib/status.ts for status -> color.
export const STEP_TYPE_ICON: Record<string, typeof Globe> = {
  http: Globe,
  delay: Clock,
  script: Code2,
  conditional: GitBranch,
};
