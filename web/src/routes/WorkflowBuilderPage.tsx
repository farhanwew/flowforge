import {
  Background,
  Controls,
  ReactFlow,
  ReactFlowProvider,
  useEdgesState,
  useNodesState,
  useReactFlow,
} from "@xyflow/react";
import type { Node, NodeTypes } from "@xyflow/react";
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Code2, Eye, Info, Sparkles } from "lucide-react";

import { AddStepTypeDialog } from "@/components/AddStepTypeDialog";
import { AiChatPanel } from "@/components/AiChatPanel";
import { Button } from "@/components/ui/button";
import { BuilderStepList } from "@/components/BuilderStepList";
import { BuilderStepNode } from "@/components/BuilderStepNode";
import type { BuilderStepNodeData } from "@/components/BuilderStepNode";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CodeView } from "@/components/CodeView";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { api } from "@/api/client";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { StepConfigSheet } from "@/components/StepConfigSheet";
import { TriggerConfigSheet } from "@/components/TriggerConfigSheet";
import { TriggerStartNode } from "@/components/TriggerStartNode";
import type { TriggerStartNodeData } from "@/components/TriggerStartNode";
import { useCreateWorkflow, useCurrentVersion, useUpdateWorkflow, useWorkflow } from "@/hooks/useWorkflows";
import { toast } from "sonner";
import { useTriggerRun } from "@/hooks/useRuns";
import {
  useCreateSchedule,
  useRotateWebhookSecret,
  useSchedules,
  useUpdateSchedule,
} from "@/hooks/useTriggerSetup";
import { layoutDag } from "@/lib/dag-layout";
import type { BuilderStep, BuilderStepType } from "@/lib/builder-state";
import { ROOT_ANCHOR_ID, builderReducer, initialBuilderState } from "@/lib/builder-state";
import { EXAMPLE_DAG_JSON, parseDag, serializeDag } from "@/lib/dag-json";
import { validateDag } from "@/lib/dag-validate";
import { DEFAULT_TRIGGER } from "@/lib/trigger-config";
import type { TriggerConfig } from "@/lib/trigger-config";

import "@xyflow/react/dist/style.css";

const nodeTypes: NodeTypes = {
  builderStep: BuilderStepNode,
  triggerStart: TriggerStartNode,
};

// useReactFlow() (for centering the canvas when a step is picked from the
// side panel) only works inside a <ReactFlowProvider> ancestor shared by
// both <ReactFlow> and the sibling panel that calls it -- so the actual
// logic lives in an inner component, wrapped by the provider below.
export function WorkflowBuilderPage() {
  return (
    <ReactFlowProvider>
      <WorkflowBuilderInner />
    </ReactFlowProvider>
  );
}

function WorkflowBuilderInner() {
  const navigate = useNavigate();
  const { fitView } = useReactFlow();
  // Present on /workflows/:workflowId/edit, absent on /workflows/new --
  // Prompts/08-workflow-completeness.md item 4.
  const { workflowId } = useParams<{ workflowId?: string }>();
  const isEditMode = workflowId !== undefined;

  const [state, dispatch] = useReducer(builderReducer, initialBuilderState());
  const idCounter = useRef(0);
  const loadedRef = useRef(false);
  // The active schedule this edit started from, if any -- captured once in
  // the load effect below, so save-time reconciliation PATCHes the same
  // row instead of guessing which of possibly-several schedule rows the
  // edit was "about." See afterSave's edit-mode branch.
  const existingScheduleIdRef = useRef<string | null>(null);

  const [configuringId, setConfiguringId] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [addStepTarget, setAddStepTarget] = useState<{
    parentId: string;
    branch?: "if_true" | "if_false";
  } | null>(null);
  const [triggerSheetOpen, setTriggerSheetOpen] = useState(false);
  const [trigger, setTrigger] = useState<TriggerConfig>(DEFAULT_TRIGGER);
  const [name, setName] = useState("");
  const [workflowDescription, setWorkflowDescription] = useState("");
  const [webhookReveal, setWebhookReveal] = useState<{
    workflowId: string;
    url: string;
    secret: string;
    runAfterDismiss?: boolean;
  } | null>(null);
  // saveWorkflow() throws a plain Error synchronously (DAG validation, not
  // a mutation) -- react-query's mutation .error states never see it, so
  // without this it fails completely silently: no dialog, no error, no
  // sign anything happened (reported as "webhook URL/token popup doesn't
  // show" -- the real cause was an invalid DAG, e.g. an HTTP step with no
  // URL filled in yet, never even reaching the webhook-reveal step).
  const [validationError, setValidationError] = useState<string | null>(null);
  const [aiPanelOpen, setAiPanelOpen] = useState(false);
  const [viewMode, setViewMode] = useState<"visual" | "code">("visual");
  const [codeText, setCodeText] = useState("");
  const [codeError, setCodeError] = useState<string | null>(null);

  const existingWorkflow = useWorkflow(isEditMode ? workflowId : null);
  const existingVersion = useCurrentVersion(isEditMode ? workflowId : null);
  const existingSchedules = useSchedules(isEditMode ? workflowId : null);

  const createWorkflow = useCreateWorkflow();
  const updateWorkflow = useUpdateWorkflow(workflowId ?? "");
  const createSchedule = useCreateSchedule();
  const updateSchedule = useUpdateSchedule();
  const rotateWebhookSecret = useRotateWebhookSecret();
  // Only meaningful once a workflow row exists to run -- a brand-new draft
  // has nothing saved yet to trigger, unlike "Save & Run" which saves first.
  const triggerRun = useTriggerRun();

  // Loads the existing DAG + trigger into builder state, once, as soon as
  // all three queries have settled -- not on every refetch (a rollback
  // triggered from another tab shouldn't yank the canvas out from under an
  // in-progress edit). Trigger *type* switching stays locked in this mode
  // (see TriggerConfigSheet's readOnly prop below) -- reconciling a type
  // change (manual/schedule/webhook) against provisioning/deactivating the
  // right rows is more than this phase takes on. Editing an unchanged
  // schedule's cron/timezone IS supported: afterSave's edit-mode branch
  // PATCHes the schedule row captured into existingScheduleIdRef here.
  // See Prompts/10-trigger-ux.md.
  useEffect(() => {
    if (!isEditMode || loadedRef.current) return;
    if (!existingWorkflow.data || existingVersion.data === undefined) return;
    if (existingSchedules.isLoading) return;
    loadedRef.current = true;

    setName(existingWorkflow.data.name);
    setWorkflowDescription(existingWorkflow.data.description ?? "");

    const rawSteps = (existingVersion.data?.dag_definition.steps as BuilderStep[] | undefined) ?? [];
    dispatch({ type: "reset", steps: rawSteps });
    const maxSuffix = rawSteps.reduce((max, s) => {
      const match = /_(\d+)$/.exec(s.id);
      return match ? Math.max(max, Number(match[1])) : max;
    }, 0);
    idCounter.current = maxSuffix;

    // Prefer an active schedule, but a paused one still counts as "this
    // workflow's trigger is a schedule" -- filtering to `s.active` only
    // meant editing a workflow whose sole schedule was paused showed
    // "Manual" in the trigger node (wrong: the schedule still exists, it's
    // just suspended) and never captured its id into
    // existingScheduleIdRef, so afterSave's edit-mode PATCH had nothing to
    // target. Pausing/resuming stays a WorkflowDetailPage action either
    // way -- this only fixes what the builder *shows* and reconciles on
    // save.
    const schedule = existingSchedules.data?.find((s) => s.active) ?? existingSchedules.data?.[0];
    if (schedule) {
      existingScheduleIdRef.current = schedule.id;
      setTrigger({ type: "schedule", cronExpr: schedule.cron_expr, timezone: schedule.timezone });
    } else if (existingWorkflow.data.webhook_token) {
      setTrigger({ type: "webhook", provider: "generic" });
    }
  }, [isEditMode, existingWorkflow.data, existingVersion.data, existingSchedules.data, existingSchedules.isLoading]);

  const nextId = useCallback((type: string) => {
    idCounter.current += 1;
    return `${type}_${idCounter.current}`;
  }, []);

  const onRequestAddStep = useCallback(
    (parentId: string, branch?: "if_true" | "if_false") => {
      setAddStepTarget({ parentId, branch });
    },
    [],
  );

  const onPickStepType = useCallback(
    (stepType: BuilderStepType) => {
      if (!addStepTarget) return;
      dispatch({
        type: "add_child",
        parentId: addStepTarget.parentId,
        newId: nextId(stepType),
        stepType,
        branch: addStepTarget.branch,
      });
      setAddStepTarget(null);
    },
    [addStepTarget, nextId],
  );

  const onDelete = useCallback((id: string) => {
    dispatch({ type: "delete", id });
  }, []);

  // Shared by clicking a node in the canvas and clicking a row in the side
  // panel -- opens the config sheet, marks it selected (for the highlight
  // ring/border on whichever side didn't originate the click), and, when
  // the click came from the panel, centers the canvas on that node so the
  // two views stay visually in sync.
  const onSelect = useCallback(
    (id: string) => {
      setSelectedId(id);
      setConfiguringId(id);
      fitView({ nodes: [{ id }], duration: 300, maxZoom: 1.2 });
    },
    [fitView],
  );

  const onConfigureTrigger = useCallback(() => {
    setSelectedId(ROOT_ANCHOR_ID);
    setTriggerSheetOpen(true);
    fitView({ nodes: [{ id: ROOT_ANCHOR_ID }], duration: 300, maxZoom: 1.2 });
  }, [fitView]);

  const onSaveConfig = useCallback((id: string, config: Record<string, unknown>) => {
    dispatch({ type: "update_config", id, config });
  }, []);

  const onRename = useCallback((id: string, name: string) => {
    dispatch({ type: "rename", id, name });
  }, []);

  const onSaveRetryTimeout = useCallback(
    (id: string, retry: BuilderStep["retry"], timeout_ms: number) => {
      if (!retry) return;
      dispatch({ type: "update_retry_timeout", id, retry, timeout_ms });
    },
    [],
  );

  // Sync only happens on switch, not on every keystroke -- see CodeView's
  // comment. Switching to Code re-serializes from the latest builder state
  // every time (so it never shows a stale snapshot from a prior visit).
  // Switching back to Visual re-parses and validates shape before
  // dispatching "reset" -- an invalid edit stays in Code mode with an
  // inline error instead of silently discarding the user's typing.
  const onSwitchToCode = useCallback(() => {
    setCodeText(state.steps.length === 0 ? EXAMPLE_DAG_JSON : serializeDag(name, state.steps));
    setCodeError(null);
    setViewMode("code");
  }, [name, state.steps]);

  const onSwitchToVisual = useCallback(() => {
    const result = parseDag(codeText);
    if (!result.ok) {
      setCodeError(result.error);
      return;
    }
    const maxSuffix = result.steps.reduce((max, s) => {
      const match = /_(\d+)$/.exec(s.id);
      return match ? Math.max(max, Number(match[1])) : max;
    }, idCounter.current);
    idCounter.current = maxSuffix;
    dispatch({ type: "reset", steps: result.steps });
    if (result.name) setName(result.name);
    setCodeError(null);
    setViewMode("visual");
  }, [codeText]);

  const onApplyAiDag = useCallback(
    (steps: BuilderStep[], dagName?: string) => {
      const maxSuffix = steps.reduce((max, s) => {
        const m = /_(\d+)$/.exec(s.id);
        return m ? Math.max(max, Number(m[1])) : max;
      }, idCounter.current);
      idCounter.current = maxSuffix;
      dispatch({ type: "reset", steps });
      if (dagName && !name) setName(dagName);
      setAiPanelOpen(false);
    },
    [name],
  );

  const onAiGenerateComplete = useCallback(
    (steps: BuilderStep[], dagName?: string) => {
      const count = steps.length;
      toast(
        `AI generated ${count} step${count > 1 ? "s" : ""}`,
        {
          description: dagName ? `"${dagName}"` : undefined,
          action: {
            label: "Apply",
            onClick: () => onApplyAiDag(steps, dagName),
          },
          duration: Infinity,
        },
      );
    },
    [onApplyAiDag],
  );

  // The Start node is a purely visual anchor -- it's never in state.steps
  // (see ROOT_ANCHOR_ID in builder-state.ts). It's injected here only so
  // layoutDag draws it and an edge from it to every true DAG root
  // (depends_on: []), giving the canvas one connected tree instead of a
  // trigger node floating disconnected from a forest of roots.
  const layoutSteps = useMemo(
    () => [
      { id: ROOT_ANCHOR_ID, type: "start", depends_on: [] },
      ...state.steps.map((s) => ({
        id: s.id,
        type: s.type,
        depends_on: s.depends_on.length === 0 ? [ROOT_ANCHOR_ID] : s.depends_on,
      })),
    ],
    [state.steps],
  );

  const { nodes: baseNodes, edges: baseEdges } = useMemo(
    () => layoutDag(layoutSteps),
    [layoutSteps],
  );

  const styledNodes = useMemo<Node[]>(
    () =>
      baseNodes.map((node) => {
        if (node.id === ROOT_ANCHOR_ID) {
          const data: TriggerStartNodeData = {
            trigger,
            onConfigureTrigger,
            onRequestAddStep: () => onRequestAddStep(ROOT_ANCHOR_ID),
            isSelected: selectedId === ROOT_ANCHOR_ID,
          };
          return { ...node, type: "triggerStart", data } as unknown as Node;
        }
        const step = state.steps.find((s) => s.id === node.id)!;
        const data: BuilderStepNodeData = {
          stepId: step.id,
          stepName: step.name,
          stepType: step.type,
          onRequestAddStep,
          onDelete,
          onConfigure: onSelect,
          isSelected: selectedId === step.id,
        };
        // React Flow's Node.data is typed as Record<string, unknown>;
        // these are concrete interfaces (callbacks included), so they
        // satisfy that structurally at runtime but not by TS's
        // index-signature check -- same cast every custom-node example in
        // React Flow's own docs uses.
        return { ...node, type: "builderStep", data } as unknown as Node;
      }),
    [baseNodes, state.steps, trigger, selectedId, onRequestAddStep, onDelete, onSelect, onConfigureTrigger],
  );

  const [nodes, setNodes, onNodesChange] = useNodesState(styledNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(baseEdges);

  // Same reasoning as DagCanvas: React Flow owns node/edge state locally
  // (for drag), so structural changes (add/delete/trigger-change/select)
  // have to be pushed back in explicitly rather than relying on prop
  // changes alone. useEffect, not useMemo -- setting state belongs in an
  // effect, not during render (StrictMode flags this; it's also just
  // fragile).
  useEffect(() => {
    setNodes(styledNodes);
    setEdges(baseEdges);
  }, [styledNodes, baseEdges, setNodes, setEdges]);

  const configuringStep: BuilderStep | null =
    state.steps.find((s) => s.id === configuringId) ?? null;

  // Transitive ancestors of the step being configured (walked via
  // depends_on), for the conditional expression's reference helper --
  // never the whole workflow, since a step further down a sibling branch
  // hasn't necessarily run by the time this one evaluates.
  const configuringAncestors = useMemo(() => {
    if (!configuringStep) return [];
    const byId = new Map(state.steps.map((s) => [s.id, s] as const));
    const visited = new Set<string>();
    const result: { id: string; type: string }[] = [];
    const queue = [...configuringStep.depends_on];
    while (queue.length > 0) {
      const id = queue.shift()!;
      if (visited.has(id)) continue;
      visited.add(id);
      const s = byId.get(id);
      if (!s) continue;
      result.push({ id: s.id, type: s.type });
      queue.push(...s.depends_on);
    }
    return result;
  }, [configuringStep, state.steps]);

  async function saveWorkflow() {
    const validation = validateDag(state.steps);
    if (!validation.ok) {
      throw new Error(validation.errors.join(" "));
    }

    const dagDefinition = {
      name: name || "workflow",
      steps: state.steps.map((s) => ({
        id: s.id,
        type: s.type,
        name: s.name,
        depends_on: s.depends_on,
        config: s.config,
        retry: s.retry,
        timeout_ms: s.timeout_ms,
      })),
    };
    if (isEditMode) {
      return updateWorkflow.mutateAsync({
        expected_lock_version: existingWorkflow.data!.lock_version,
        name,
        description: workflowDescription || null,
        dag_definition: dagDefinition,
      });
    }
    return createWorkflow.mutateAsync({
      name,
      description: workflowDescription || null,
      dag_definition: dagDefinition,
    });
  }

  async function afterSave(workflow: Awaited<ReturnType<typeof saveWorkflow>>) {
    if (isEditMode) {
      // Trigger *type* can't change in edit mode (locked in
      // TriggerConfigSheet), so this only ever needs to reconcile an
      // unchanged-type schedule's cron/timezone -- PATCH the row the edit
      // started from rather than minting a duplicate. The defensive
      // create-fallback covers a schedule that was deleted out from under
      // this edit by another tab/request between load and save.
      if (trigger.type === "schedule") {
        if (existingScheduleIdRef.current) {
          await updateSchedule.mutateAsync({
            scheduleId: existingScheduleIdRef.current,
            workflowId: workflow.id,
            cronExpr: trigger.cronExpr,
            timezone: trigger.timezone,
          });
        } else {
          await createSchedule.mutateAsync({
            workflowId: workflow.id,
            cronExpr: trigger.cronExpr,
            timezone: trigger.timezone,
          });
        }
      }
      return workflow;
    }
    if (trigger.type === "schedule") {
      await createSchedule.mutateAsync({
        workflowId: workflow.id,
        cronExpr: trigger.cronExpr,
        timezone: trigger.timezone,
      });
    } else if (trigger.type === "webhook") {
      const secret = await rotateWebhookSecret.mutateAsync(workflow.id);
      setWebhookReveal({
        workflowId: workflow.id,
        url: `${window.location.origin}/api/webhooks/${secret.webhook_token}`,
        secret: secret.webhook_secret,
      });
      return null; // caller handles navigation after dialog dismissal
    }
    return workflow;
  }

  async function onSave() {
    setValidationError(null);
    try {
      const workflow = await saveWorkflow();
      const result = await afterSave(workflow);
      if (result && !isEditMode) navigate(`/workflows/${result.id}`);
    } catch (e) {
      setValidationError(errorMessage(e));
    }
  }

  // Plain "Run" -- test the already-saved version as-is, without saving
  // whatever draft edits are currently in the canvas. Distinct from "Save &
  // Run" below, which persists the current draft first.
  async function onRunOnly() {
    setValidationError(null);
    try {
      const run = await triggerRun.mutateAsync(workflowId ?? "");
      navigate(`/runs/${run.id}`);
    } catch (e) {
      setValidationError(errorMessage(e));
    }
  }

  async function onSaveAndRun() {
    setValidationError(null);
    try {
      const workflow = await saveWorkflow();
      // For webhooks, show the secret dialog first -- trigger run after
      // dismissal. Only reachable when !isEditMode (afterSave short-circuits
      // in edit mode before ever setting trigger.type === "webhook" here).
      if (!isEditMode && trigger.type === "webhook") {
        const secret = await rotateWebhookSecret.mutateAsync(workflow.id);
        setWebhookReveal({
          workflowId: workflow.id,
          url: `${window.location.origin}/api/webhooks/${secret.webhook_token}`,
          secret: secret.webhook_secret,
          runAfterDismiss: true as const,
        });
        return;
      }
      await afterSave(workflow);
      const { data, error } = await api.POST("/api/workflows/{workflow_id}/runs", {
        params: { path: { workflow_id: workflow.id } },
      });
      if (error) throw error;
      navigate(`/runs/${data.id}`);
    } catch (e) {
      setValidationError(errorMessage(e));
    }
  }

  const saveError =
    createWorkflow.error ?? updateWorkflow.error ?? createSchedule.error ??
    updateSchedule.error ?? rotateWebhookSecret.error ?? existingWorkflow.error ??
    triggerRun.error ?? null;
  const isSaving =
    createWorkflow.isPending || updateWorkflow.isPending || createSchedule.isPending ||
    updateSchedule.isPending || rotateWebhookSecret.isPending;

  if (isEditMode && (existingWorkflow.isLoading || existingVersion.isLoading || !loadedRef.current)) {
    return <Skeleton className="h-96 w-full" />;
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">
          {isEditMode ? `Edit workflow: ${existingWorkflow.data?.name}` : "New workflow"}
        </h1>
        <div className="flex items-center gap-2">
          <Button variant="outline" onClick={onSave} disabled={isSaving || !name || state.steps.length === 0}>
            {isSaving ? "Saving..." : "Save workflow"}
          </Button>
          {isEditMode && (
            <Button variant="outline" onClick={onRunOnly} disabled={triggerRun.isPending}>
              {triggerRun.isPending ? "Running..." : "Run"}
            </Button>
          )}
          <Button onClick={onSaveAndRun} disabled={isSaving || !name || state.steps.length === 0}>
            {isSaving ? "Saving..." : "Save & Run"}
          </Button>
          <Button variant="outline" size="icon" title="AI Generate" onClick={() => setAiPanelOpen(true)}>
            <Sparkles className="size-4" />
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div className="space-y-1">
          <Label>Name</Label>
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="My workflow" />
        </div>
        <div className="space-y-1">
          <Label>Description (optional)</Label>
          <Input
            value={workflowDescription}
            onChange={(e) => setWorkflowDescription(e.target.value)}
          />
        </div>
      </div>

      {validationError && <ErrorState message={validationError} />}
      {saveError && <ErrorState message={errorMessage(saveError)} />}

      <div className="grid grid-cols-3 gap-4">
        <Card className="col-span-2 h-[500px]">
          <CardHeader className="flex-row items-center justify-between gap-2 space-y-0">
            <div className="flex items-center gap-1.5">
              <CardTitle className="text-sm">
                {viewMode === "visual"
                  ? "Click the trigger node to set how this runs; click a step to configure it; use + to add the next step"
                  : "Edit the DAG definition as JSON. Switch back to Visual to apply your changes."}
              </CardTitle>
              <Tooltip>
                <TooltipTrigger type="button">
                  <Info className="size-3.5 shrink-0 text-muted-foreground" />
                </TooltipTrigger>
                <TooltipContent side="right" className="max-w-xs">
                  <p className="text-[10px]">
                    Trigger settings (manual/schedule/webhook) are separate from this JSON --
                    edit via the trigger node in Visual mode.
                  </p>
                </TooltipContent>
              </Tooltip>
            </div>
            <div className="flex shrink-0 items-center gap-1">
              <Button
                type="button"
                variant={viewMode === "visual" ? "secondary" : "ghost"}
                size="icon"
                title="Visual mode"
                disabled={viewMode === "visual"}
                onClick={onSwitchToVisual}
              >
                <Eye className="size-4" />
              </Button>
              <Button
                type="button"
                variant={viewMode === "code" ? "secondary" : "ghost"}
                size="icon"
                title="Code mode"
                disabled={viewMode === "code"}
                onClick={onSwitchToCode}
              >
                <Code2 className="size-4" />
              </Button>
            </div>
          </CardHeader>
          <CardContent className="h-[420px]">
            {viewMode === "visual" ? (
              <ReactFlow
                nodes={nodes}
                edges={edges}
                onNodesChange={onNodesChange}
                onEdgesChange={onEdgesChange}
                nodeTypes={nodeTypes}
                fitView
                nodesConnectable={false}
                nodesDraggable={false}
                elementsSelectable={false}
                onNodeClick={() => {}}
              >
                <Background />
                <Controls showInteractive={false} />
              </ReactFlow>
            ) : (
              <div className="flex h-full flex-col gap-2">
                {codeError && <ErrorState message={codeError} />}
                <div className="min-h-0 flex-1">
                  <CodeView value={codeText} onChange={setCodeText} />
                </div>
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="h-[500px]">
          <CardHeader>
            <CardTitle className="text-sm">Steps</CardTitle>
          </CardHeader>
          <CardContent className="h-[420px]">
            <BuilderStepList
              steps={state.steps}
              trigger={trigger}
              selectedId={selectedId}
              onRequestAddStep={onRequestAddStep}
              onDelete={onDelete}
              onSelect={onSelect}
              onConfigureTrigger={onConfigureTrigger}
            />
          </CardContent>
        </Card>
      </div>

      <AddStepTypeDialog
        open={addStepTarget !== null}
        onOpenChange={(open) => !open && setAddStepTarget(null)}
        onPick={onPickStepType}
      />

      <TriggerConfigSheet
        trigger={trigger}
        open={triggerSheetOpen}
        onOpenChange={setTriggerSheetOpen}
        onSave={setTrigger}
        readOnly={isEditMode}
      />

      <StepConfigSheet
        step={configuringStep}
        open={configuringId !== null}
        onOpenChange={(open) => !open && setConfiguringId(null)}
        onSave={onSaveConfig}
        onRename={onRename}
        onSaveRetryTimeout={onSaveRetryTimeout}
        ancestors={configuringAncestors}
      />

      <Dialog
        open={webhookReveal !== null}
        onOpenChange={async (open) => {
          if (!open && webhookReveal) {
            if (webhookReveal.runAfterDismiss) {
              const { data, error } = await api.POST("/api/workflows/{workflow_id}/runs", {
                params: { path: { workflow_id: webhookReveal.workflowId } },
              });
              if (!error && data) {
                navigate(`/runs/${data.id}`);
                setWebhookReveal(null);
                return;
              }
            }
            navigate(`/workflows/${webhookReveal.workflowId}`);
            setWebhookReveal(null);
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Webhook created</DialogTitle>
            <DialogDescription>
              {trigger.type === "webhook" && trigger.provider === "github"
                ? "Paste this secret into GitHub → Settings → Webhooks → Secret. This secret is shown once -- copy it now."
                : "This secret is shown once and can't be retrieved again -- copy it now."}
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1">
              <Label>Webhook URL</Label>
              <Input readOnly value={webhookReveal?.url ?? ""} className="font-mono text-xs" />
            </div>
            <div className="space-y-1">
              <Label>Signing secret</Label>
              <Input
                readOnly
                value={webhookReveal?.secret ?? ""}
                className="font-mono text-xs"
              />
            </div>
          </div>
          <DialogFooter>
            <Button
              onClick={() => {
                if (webhookReveal) navigate(`/workflows/${webhookReveal.workflowId}`);
                setWebhookReveal(null);
              }}
            >
              I've copied it -- continue
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AiChatPanel
        open={aiPanelOpen}
        onClose={() => setAiPanelOpen(false)}
        onApplyDag={onApplyAiDag}
        onGenerateComplete={onAiGenerateComplete}
      />
    </div>
  );
}
