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
import { useNavigate } from "react-router-dom";

import { AddStepTypeDialog } from "@/components/AddStepTypeDialog";
import { Button } from "@/components/ui/button";
import { BuilderStepList } from "@/components/BuilderStepList";
import { BuilderStepNode } from "@/components/BuilderStepNode";
import type { BuilderStepNodeData } from "@/components/BuilderStepNode";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
import { StepConfigSheet } from "@/components/StepConfigSheet";
import { TriggerConfigSheet } from "@/components/TriggerConfigSheet";
import { TriggerStartNode } from "@/components/TriggerStartNode";
import type { TriggerStartNodeData } from "@/components/TriggerStartNode";
import { useCreateWorkflow } from "@/hooks/useWorkflows";
import { useCreateSchedule, useRotateWebhookSecret } from "@/hooks/useTriggerSetup";
import { layoutDag } from "@/lib/dag-layout";
import type { BuilderStep, BuilderStepType } from "@/lib/builder-state";
import { ROOT_ANCHOR_ID, builderReducer, initialBuilderState } from "@/lib/builder-state";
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
  const [state, dispatch] = useReducer(builderReducer, initialBuilderState());
  const idCounter = useRef(0);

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

  const createWorkflow = useCreateWorkflow();
  const createSchedule = useCreateSchedule();
  const rotateWebhookSecret = useRotateWebhookSecret();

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

  async function saveWorkflow() {
    return createWorkflow.mutateAsync({
      name,
      description: workflowDescription || null,
      dag_definition: {
        name: name || "workflow",
        steps: state.steps.map((s) => ({
          id: s.id,
          type: s.type,
          name: s.name,
          depends_on: s.depends_on,
          config: s.config,
        })),
      },
    });
  }

  async function afterSave(workflow: Awaited<ReturnType<typeof saveWorkflow>>) {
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
    const workflow = await saveWorkflow();
    const result = await afterSave(workflow);
    if (result) navigate(`/workflows/${result.id}`);
  }

  async function onSaveAndRun() {
    const workflow = await saveWorkflow();
    // For webhooks, show the secret dialog first -- trigger run after dismissal.
    if (trigger.type === "webhook") {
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
  }

  const saveError =
    createWorkflow.error ?? createSchedule.error ?? rotateWebhookSecret.error ?? null;
  const isSaving =
    createWorkflow.isPending || createSchedule.isPending || rotateWebhookSecret.isPending;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">New workflow</h1>
        <div className="flex items-center gap-2">
          <Button variant="outline" onClick={onSave} disabled={isSaving || !name}>
            {isSaving ? "Saving..." : "Save workflow"}
          </Button>
          <Button onClick={onSaveAndRun} disabled={isSaving || !name}>
            {isSaving ? "Saving..." : "Save & Run"}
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

      {saveError && <ErrorState message={errorMessage(saveError)} />}

      <div className="grid grid-cols-3 gap-4">
        <Card className="col-span-2 h-[500px]">
          <CardHeader>
            <CardTitle className="text-sm">
              Click the trigger node to set how this runs; click a step to configure it; use + to
              add the next step
            </CardTitle>
          </CardHeader>
          <CardContent className="h-[420px]">
            <ReactFlow
              nodes={nodes}
              edges={edges}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              nodeTypes={nodeTypes}
              fitView
              nodesConnectable={false}
              // Dragging was swallowing taps/clicks on the small +/-
              // buttons nested inside each node -- especially on touch,
              // where a tap and the start of a drag gesture are
              // ambiguous. Nodes don't need to be repositionable (dagre
              // lays them out); disabling drag makes every tap
              // unambiguously "hit this button." The step list alongside
              // the canvas (right) is the reliable fallback either way.
              nodesDraggable={false}
              // Selection is managed via the `selectedId` state and rendered
              // as a ring on the node, not via React Flow's built-in
              // selection. But in v12 NodeWrapper computes `hasPointerEvents`
              // from `isSelectable || isDraggable || onClick || ...` and
              // sets `pointer-events: none` when all are false -- which
              // blocks every button inside every node. `onNodeClick` here
              // exists solely to keep hasPointerEvents true.
              elementsSelectable={false}
              onNodeClick={() => {}}
            >
              <Background />
              <Controls showInteractive={false} />
            </ReactFlow>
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
      />

      <StepConfigSheet
        step={configuringStep}
        open={configuringId !== null}
        onOpenChange={(open) => !open && setConfiguringId(null)}
        onSave={onSaveConfig}
        onRename={onRename}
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
              This secret is shown once and can't be retrieved again -- copy it now.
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
    </div>
  );
}
