import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronDown, ChevronRight, CircleHelp, Clock, Code2, GitBranch,
  Globe, Loader2, Send, Sparkles, X,
} from "lucide-react";
import { fetchEventSource } from "@microsoft/fetch-event-source";

import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Separator } from "@/components/ui/separator";
import { Textarea } from "@/components/ui/textarea";
import { useGenerateDag } from "@/hooks/useAiGenerateDag";
import { useAuth } from "@/lib/auth-context";
import type { BuilderStep } from "@/lib/builder-state";

interface AiChatPanelProps {
  open: boolean;
  onApplyDag: (steps: BuilderStep[], name?: string) => void;
  onClose: () => void;
  onGenerateComplete?: (steps: BuilderStep[], name?: string) => void;
}

const STEP_ICON: Record<string, typeof Globe> = {
  http: Globe,
  delay: Clock,
  script: Code2,
  conditional: GitBranch,
};

interface StepSummary {
  id: string;
  type: string;
  depends_on: string[];
}

function StepSummaryList({ steps }: { steps: StepSummary[] }) {
  return (
    <ul className="space-y-1">
      {steps.map((s, i) => {
        const Icon = STEP_ICON[s.type] ?? CircleHelp;
        return (
          <li key={s.id} className="flex items-center gap-2 text-xs">
            <span className="flex size-5 shrink-0 items-center justify-center rounded bg-background text-muted-foreground">
              {i + 1}
            </span>
            <Icon className="size-3 shrink-0 text-muted-foreground" />
            <span className="font-mono">{s.id}</span>
            <span className="rounded bg-background px-1 text-[10px] uppercase text-muted-foreground">
              {s.type}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function StreamMarkdown({ text }: { text: string }) {
  const lines = text.split("\n");
  return (
    <>
      {lines.map((line, i) => {
        const trimmed = line.trim();
        if (!trimmed) return <br key={i} />;

        const bulletMatch = /^[-*]\s+(.+)/.exec(trimmed);
        if (bulletMatch) {
          return (
            <div key={i} className="flex gap-2">
              <span className="text-muted-foreground shrink-0">-</span>
              <InlineMarkdown text={bulletMatch[1]} />
            </div>
          );
        }

        const numberedMatch = /^(\d+)[.)]\s+(.+)/.exec(trimmed);
        if (numberedMatch) {
          return (
            <div key={i} className="flex gap-2">
              <span className="text-muted-foreground shrink-0">{numberedMatch[1]}.</span>
              <InlineMarkdown text={numberedMatch[2]} />
            </div>
          );
        }

        const headingMatch = /^#{1,3}\s+(.+)/.exec(trimmed);
        if (headingMatch) {
          return (
            <div key={i} className="text-xs font-semibold pt-1">
              <InlineMarkdown text={headingMatch[1]} />
            </div>
          );
        }

        const codeBlockMatch = /^```(\S*)\s*$/.exec(trimmed);
        if (codeBlockMatch) {
          return (
            <div key={i} className="rounded bg-background/80 px-2 py-0.5 text-[11px] font-mono opacity-70">
              <InlineMarkdown text={trimmed} />
            </div>
          );
        }

        return (
          <div key={i}>
            <InlineMarkdown text={trimmed} />
          </div>
        );
      })}
    </>
  );
}

function InlineMarkdown({ text }: { text: string }) {
  const parts = useMemo(() => {
    const result: { type: "text" | "bold" | "code"; content: string }[] = [];
    const regex = /(\*\*(.+?)\*\*)|(`(.+?)`)/g;
    let lastIdx = 0;
    let m: RegExpExecArray | null;

    while ((m = regex.exec(text)) !== null) {
      if (m.index > lastIdx) {
        result.push({ type: "text", content: text.slice(lastIdx, m.index) });
      }
      if (m[1]) {
        result.push({ type: "bold", content: m[2] });
      } else if (m[3]) {
        result.push({ type: "code", content: m[4] });
      }
      lastIdx = regex.lastIndex;
    }
    if (lastIdx < text.length) {
      result.push({ type: "text", content: text.slice(lastIdx) });
    }
    return result;
  }, [text]);

  return (
    <>
      {parts.map((p, i) => {
        if (p.type === "bold") return <strong key={i}>{p.content}</strong>;
        if (p.type === "code")
          return (
            <code key={i} className="rounded bg-background/60 px-0.5 font-mono text-[11px]">
              {p.content}
            </code>
          );
        return <span key={i}>{p.content}</span>;
      })}
    </>
  );
}

export function AiChatPanel({
  open,
  onApplyDag,
  onClose,
  onGenerateComplete,
}: AiChatPanelProps) {
  const [input, setInput] = useState("");
  const [lastInput, setLastInput] = useState<string | null>(null);

  const [streamingReasoning, setStreamingReasoning] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const streamAbortRef = useRef<AbortController | null>(null);

  const [dagResult, setDagResult] = useState<Record<string, unknown> | null>(null);
  const [dagError, setDagError] = useState<string | null>(null);
  const [isGenerating, setIsGenerating] = useState(false);

  const [reasoningOpen, setReasoningOpen] = useState(false);

  const mutation = useGenerateDag();
  const { accessToken } = useAuth();

  const stepList = useMemo<StepSummary[]>(() => {
    if (!dagResult) return [];
    const steps = dagResult.steps;
    if (!Array.isArray(steps)) return [];
    return steps.map((s: Record<string, unknown>) => ({
      id: (s.id as string) ?? "?",
      type: (s.type as string) ?? "?",
      depends_on: Array.isArray(s.depends_on) ? (s.depends_on as string[]) : [],
    }));
  }, [dagResult]);

  const dagReasoning = dagResult ? (dagResult.reasoning as string | null | undefined) ?? null : null;
  const displayReasoning = streamingReasoning || dagReasoning;

  const phase = isStreaming ? "streaming" : isGenerating ? "generating" : dagResult ? "done" : "idle";
  const isLoading = phase !== "idle" && phase !== "done";

  const handleSend = useCallback(async () => {
    const trimmed = input.trim();
    if (!trimmed || isLoading) return;

    setLastInput(trimmed);
    setStreamingReasoning("");
    setDagResult(null);
    setDagError(null);
    setReasoningOpen(false);
    setInput("");

    // Phase 1: stream reasoning via SSE
    setIsStreaming(true);
    const streamCtrl = new AbortController();
    streamAbortRef.current = streamCtrl;

    let streamedText = "";

    try {
      await fetchEventSource("/api/ai/reason-stream", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${accessToken}`,
        },
        body: JSON.stringify({ description: trimmed }),
        signal: streamCtrl.signal,
        openWhenHidden: true,
        onmessage(event) {
          if (event.data === "[DONE]") return;
          if (event.data.startsWith("[ERROR]")) {
            setDagError(event.data.slice(7).trim());
            return;
          }
          streamedText += event.data;
          setStreamingReasoning(streamedText);
        },
        onerror(err) {
          if (err.message?.includes("aborted")) return;
          setDagError("Connection lost while generating.");
          throw err;
        },
      });
    } catch {
      if (!streamCtrl.signal.aborted) {
        setDagError("Stream failed. Try again.");
        setIsStreaming(false);
        return;
      }
    }
    setIsStreaming(false);

    if (!streamedText) {
      setDagError("No reasoning generated. Try rephrasing your description.");
      return;
    }

    // Phase 2: generate DAG
    setIsGenerating(true);
    try {
      const result = await mutation.mutateAsync({ description: trimmed, reasoning: streamedText });
      const dag = result.dag_definition as Record<string, unknown>;
      dag.reasoning = streamedText;
      setDagResult(dag);

      const steps = dag.steps as BuilderStep[];
      const name = dag.name as string | undefined;
      if (!open) {
        onGenerateComplete?.(steps, name);
      }
    } catch (e) {
      setDagError(
        e instanceof Error ? e.message : "Failed to generate workflow."
      );
    }
    setIsGenerating(false);
  }, [input, isLoading, mutation, open, onGenerateComplete]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        handleSend();
      }
    },
    [handleSend],
  );

  const handleApply = useCallback(() => {
    if (!dagResult) return;
    const steps = dagResult.steps as BuilderStep[];
    const name = dagResult.name as string | undefined;
    onApplyDag(steps, name);
  }, [dagResult, onApplyDag]);

  const handleClose = useCallback(() => {
    if (isStreaming) {
      streamAbortRef.current?.abort();
    }
    onClose();
  }, [isStreaming, onClose]);

  useEffect(() => {
    return () => {
      streamAbortRef.current?.abort();
    };
  }, []);

  const canSend = input.trim().length > 0 && !isLoading;

  return (
    <div
      className={`fixed right-0 top-0 bottom-0 z-50 w-[420px] shadow-xl transition-transform duration-300 ${
        open ? "translate-x-0" : "translate-x-full"
      }`}
    >
      <div className="flex h-full flex-col bg-card border-l">
        <div className="flex items-center justify-between px-4 py-3">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Sparkles className="size-4" />
            AI Assistant
          </div>
          <Button variant="ghost" size="icon" onClick={handleClose} className="size-8">
            <X className="size-4" />
          </Button>
        </div>
        <Separator />
        <ScrollArea className="flex-1 px-4 py-4">
          <div className="space-y-4">
            {lastInput && (
              <div className="flex justify-end">
                <div className="max-w-[85%] rounded-xl rounded-tr-sm bg-primary px-3 py-2 text-sm text-primary-foreground">
                  {lastInput}
                </div>
              </div>
            )}
            {isLoading && (
              <div className="flex items-start gap-2">
                <div className="flex size-6 shrink-0 items-center justify-center rounded-full bg-muted">
                  <Sparkles className="size-3" />
                </div>
                <div className="max-w-[85%] rounded-xl rounded-tl-sm bg-muted px-3 py-3">
                  <div className="flex items-center gap-2 text-sm text-muted-foreground">
                    <Loader2 className="size-3 animate-spin" />
                    <span>{isStreaming ? "Thinking..." : "Generating DAG..."}</span>
                  </div>
                  {isStreaming && streamingReasoning && (
                    <div className="mt-2 rounded-md bg-background/60 px-3 py-2 text-xs text-muted-foreground whitespace-pre-wrap leading-relaxed max-h-48 overflow-y-auto">
                      <StreamMarkdown text={streamingReasoning} />
                    </div>
                  )}
                </div>
              </div>
            )}
            {phase === "done" && displayReasoning && (
              <div className="flex items-start gap-2">
                <div className="flex size-6 shrink-0 items-center justify-center rounded-full bg-muted">
                  <Sparkles className="size-3" />
                </div>
                <div className="max-w-[85%] space-y-2">
                  <div className="rounded-xl rounded-tl-sm bg-muted px-3 py-2.5">
                    <button
                      type="button"
                      onClick={() => setReasoningOpen(!reasoningOpen)}
                      className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground transition-colors"
                    >
                      {reasoningOpen ? (
                        <ChevronDown className="size-3" />
                      ) : (
                        <ChevronRight className="size-3" />
                      )}
                      {reasoningOpen ? "Hide reasoning" : "Show reasoning"}
                    </button>
                    {reasoningOpen && (
                      <div className="mt-2 rounded-md bg-background/60 px-3 py-2 text-xs text-muted-foreground whitespace-pre-wrap leading-relaxed max-h-64 overflow-y-auto">
                        <StreamMarkdown text={displayReasoning} />
                      </div>
                    )}
                  </div>
                  <div className="rounded-xl rounded-tl-sm bg-muted px-3 py-3 space-y-3">
                    <div>
                      <p className="text-sm font-medium">
                        Generated{" "}
                        {stepList.length > 0
                          ? `${stepList.length} step${stepList.length > 1 ? "s" : ""}`
                          : "a workflow"}
                      </p>
                    </div>
                    {stepList.length > 0 && <StepSummaryList steps={stepList} />}
                  </div>
                  <Button size="sm" onClick={handleApply} className="w-full">
                    Apply to Canvas
                  </Button>
                </div>
              </div>
            )}
            {dagError && !isLoading && (
              <div className="flex items-start gap-2">
                <div className="flex size-6 shrink-0 items-center justify-center rounded-full bg-destructive/10">
                  <X className="size-3 text-destructive" />
                </div>
                <div className="max-w-[85%] rounded-xl rounded-tl-sm bg-destructive/10 px-3 py-2">
                  <p className="text-sm text-destructive">{dagError}</p>
                </div>
              </div>
            )}
          </div>
        </ScrollArea>
        <Separator />
        <div className="p-3">
          <div className="flex items-end gap-2">
            <Textarea
              placeholder="Describe your workflow..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              rows={2}
              className="min-h-0 resize-none"
              disabled={isLoading}
            />
            <Button
              size="icon"
              onClick={handleSend}
              disabled={!canSend}
              className="shrink-0"
            >
              {isLoading ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Send className="size-4" />
              )}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
