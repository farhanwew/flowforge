from pydantic import BaseModel, Field


class GenerateDagRequest(BaseModel):
    # Capped, not unbounded -- see Prompts/07-ai-feature.md "token-limit
    # handling": the input is the one open-ended part of the token budget,
    # everything else (system prompt, few-shots, step count) is fixed.
    description: str = Field(min_length=1, max_length=2000)


class GenerateDagResponse(BaseModel):
    # The validated DAG, ready for the builder canvas to preview -- not yet
    # persisted. Saving is a separate call to the existing
    # POST /workflows (branch 04).
    dag_definition: dict
