# AI feature: natural-language → DAG builder (over failure analysis / smart scheduling)

**Status:** accepted

Of the three AI features offered by the spec, we build the **natural-language workflow
builder**: a user describes a workflow in English and an LLM generates a DAG definition,
which is validated against the existing engine schema before it can be saved.

## Why

- **Strongest guardrail story.** Section G grades how we guard against malformed LLM output.
  The generated DAG must pass the **same validator the engine already uses** (branch 02) —
  cycles, missing references, unknown step types. The guard is an existing invariant, not new
  trust, and it's fully testable. Generate → validate → repair-retry with error feedback →
  fail cleanly.
- **Best demonstration.** "Describe a workflow, watch a valid DAG appear on the canvas"
  composes with the engine (02) and dashboard (06) already built, and is the most compelling
  moment in the demo.

## Considered and rejected

- **Intelligent failure analysis** — good and lower-risk, but a weaker guardrail story
  (free-text advice) and less compelling than generating an executable artifact.
- **Smart scheduling** — rejected outright: it depends on historical run data that a
  fresh 4-day-old system does not have, so it demos on empty data.

## Consequences

- The AI endpoint reuses the branch 02 DAG schema/validator verbatim — no divergent schema.
- LLM output is treated as **data, never code**: validated then rendered, never executed.
- CI mocks the provider (deterministic, no cost, no live-API flakiness).

## Addendum: calling convention (mid-session revision)

The model choice above is unchanged — still Anthropic Claude. What changed is the
**transport**: instead of Anthropic's native SDK/tool-use format, the endpoint calls via the
`openai` Python SDK pointed at an OpenAI-compatible gateway (OpenRouter,
`https://openrouter.ai/api/v1`, model `anthropic/claude-sonnet-4.5` by default). Function
calling (`tools=[{"type": "function", ...}]`) plays the same role structured tool-use did —
the model still returns schema-shaped JSON, not prose, still gated by the same branch-02
validator. This buys provider flexibility (swap the underlying model via config, not code)
at the cost of Anthropic-native features neither branch uses anyway (prompt caching,
extended thinking). See `app/ai/provider.py`.
