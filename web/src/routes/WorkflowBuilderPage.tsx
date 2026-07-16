import { Background, Controls, ReactFlow, useEdgesState, useNodesState } from "@xyflow/react";
import type { Node, NodeTypes } from "@xyflow/react";
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { BuilderStepNode } from "@/components/BuilderStepNode";
import type { BuilderStepNodeData } from "@/components/BuilderStepNode";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { StepConfigSheet } from "@/components/StepConfigSheet";
import { Textarea } from "@/components/ui/textarea";
import { useGenerateDag } from "@/hooks/useAiGenerateDag";
import { useCreateWorkflow } from "@/hooks/useWorkflows";
import { layoutDag } from "@/lib/dag-layout";
import type { BuilderStep, BuilderStepType } from "@/lib/builder-state";
import { builderReducer, initialBuilderState } from "@/lib/builder-state";

import "@xyflow/react/dist/style.css";

const ROOT_ID = "start";

const nodeTypes: NodeTypes = { builderStep: BuilderStepNode };

export function WorkflowBuilderPage() {
  const navigate = useNavigate();
  const [state, dispatch] = useReducer(builderReducer, initialBuilderState(ROOT_ID, "http"));
  const idCounter = useRef(0);

  const [configuringId, setConfiguringId] = useState<string | null>(null);
  const [description, setDescription] = useState("");
  const [name, setName] = useState("");
  const [workflowDescription, setWorkflowDescription] = useState("");

  const generateDag = useGenerateDag();
  const createWorkflow = useCreateWorkflow();

  const nextId = useCallback((type: string) => {
    idCounter.current += 1;
    return `${type}_${idCounter.current}`;
  }, []);

  const onAddChild = useCallback(
    (parentId: string, stepType: BuilderStepType) => {
      dispatch({ type: "add_child", parentId, newId: nextId(stepType), stepType });
    },
    [nextId],
  );

  const onDelete = useCallback((id: string) => {
    dispatch({ type: "delete", id });
  }, []);

  const onConfigure = useCallback((id: string) => {
    setConfiguringId(id);
  }, []);

  const onSaveConfig = useCallback((id: string, config: Record<string, unknown>) => {
    dispatch({ type: "update_config", id, config });
  }, []);

  const { nodes: baseNodes, edges: baseEdges } = useMemo(
    () => layoutDag(state.steps),
    [state.steps],
  );

  const styledNodes = useMemo<Node[]>(
    () =>
      baseNodes.map((node) => {
        const step = state.steps.find((s) => s.id === node.id)!;
        const data: BuilderStepNodeData = {
          stepId: step.id,
          stepType: step.type,
          onAddChild,
          onDelete,
          onConfigure,
          isRoot: step.id === ROOT_ID,
        };
        // React Flow's Node.data is typed as Record<string, unknown>;
        // BuilderStepNodeData is a concrete interface (callbacks included),
        // so it satisfies that structurally at runtime but not by TS's
        // index-signature check -- same cast every custom-node example in
        // React Flow's own docs uses.
        return { ...node, type: "builderStep", data } as unknown as Node;
      }),
    [baseNodes, state.steps, onAddChild, onDelete, onConfigure],
  );

  const [nodes, setNodes, onNodesChange] = useNodesState(styledNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(baseEdges);

  // Same reasoning as DagCanvas: React Flow owns node/edge state locally
  // (for drag), so structural changes (add/delete/AI-reset) have to be
  // pushed back in explicitly rather than relying on prop changes alone.
  // useEffect, not useMemo -- setting state belongs in an effect, not
  // during render (StrictMode flags this; it's also just fragile).
  useEffect(() => {
    setNodes(styledNodes);
    setEdges(baseEdges);
  }, [styledNodes, baseEdges, setNodes, setEdges]);

  const configuringStep: BuilderStep | null =
    state.steps.find((s) => s.id === configuringId) ?? null;

  async function onGenerate() {
    const dag = await generateDag.mutateAsync(description);
    const steps = (dag as { steps: BuilderStep[] }).steps.map((s) => ({
      id: s.id,
      type: s.type,
      depends_on: s.depends_on ?? [],
      config: (s as { config?: Record<string, unknown> }).config ?? {},
    }));
    dispatch({ type: "reset", steps });
    if (!name && (dag as { name?: string }).name) {
      setName(String((dag as { name?: string }).name));
    }
  }

  async function onSave() {
    const workflow = await createWorkflow.mutateAsync({
      name,
      description: workflowDescription || null,
      dag_definition: {
        name: name || "workflow",
        steps: state.steps.map((s) => ({
          id: s.id,
          type: s.type,
          depends_on: s.depends_on,
          config: s.config,
        })),
      },
    });
    navigate(`/workflows/${workflow.id}`);
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">New workflow</h1>
        <Button onClick={onSave} disabled={createWorkflow.isPending || !name}>
          {createWorkflow.isPending ? "Saving..." : "Save workflow"}
        </Button>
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

      {createWorkflow.isError && <ErrorState message={errorMessage(createWorkflow.error)} />}

      <Card>
        <CardHeader>
          <CardTitle className="text-sm">Generate from a description (optional)</CardTitle>
        </CardHeader>
        <CardContent className="flex gap-2">
          <Textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Fetch the weather API, then wait 5 seconds."
            rows={2}
            className="flex-1"
          />
          <Button
            variant="outline"
            onClick={onGenerate}
            disabled={generateDag.isPending || !description.trim()}
          >
            {generateDag.isPending ? "Generating..." : "Generate"}
          </Button>
        </CardContent>
        {generateDag.isError && (
          <CardContent className="pt-0">
            <ErrorState message={errorMessage(generateDag.error)} />
          </CardContent>
        )}
      </Card>

      <Card className="h-[500px]">
        <CardHeader>
          <CardTitle className="text-sm">
            Workflow steps -- click a node to configure it, use + to add the next step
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
            elementsSelectable={false}
          >
            <Background />
            <Controls showInteractive={false} />
          </ReactFlow>
        </CardContent>
      </Card>

      <StepConfigSheet
        step={configuringStep}
        open={configuringId !== null}
        onOpenChange={(open) => !open && setConfiguringId(null)}
        onSave={onSaveConfig}
      />
    </div>
  );
}
