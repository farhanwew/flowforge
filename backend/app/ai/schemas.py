from pydantic import BaseModel, Field


class GenerateDagRequest(BaseModel):
    description: str = Field(min_length=1, max_length=2000)
    reasoning: str | None = None


class GenerateDagResponse(BaseModel):
    dag_definition: dict
    reasoning: str | None = None
