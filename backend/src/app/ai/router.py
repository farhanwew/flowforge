"""POST /ai/generate-dag: plain-English description -> a validated draft DAG,
via the branch-02 validator (parse_and_validate, reused verbatim -- see
app/ai/service.py). Never persists anything; the caller reviews the
returned dag_definition on the builder canvas and saves it via the existing
POST /workflows (branch 04) if they want to keep it.

POST /ai/reason-stream: SSE endpoint that streams reasoning text token-by-token.
The frontend uses this for real-time "Thinking..." display, then calls
generate-dag with the accumulated reasoning."""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse

from app.ai.provider import DagProvider, ProviderError, get_dag_provider
from app.ai.schemas import GenerateDagRequest, GenerateDagResponse
from app.ai.service import (
    AIProviderFailedError,
    DagGenerationExhaustedError,
    generate_and_validate,
)
from app.auth.dependencies import Principal, require
from app.auth.permissions import Permission
from app.workflows.rate_limit import rate_limit

router = APIRouter(tags=["ai"])


@router.post("/ai/generate-dag", response_model=GenerateDagResponse)
async def generate_dag(
    body: GenerateDagRequest,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    provider: DagProvider = Depends(get_dag_provider),
    _rl: None = Depends(rate_limit),
) -> GenerateDagResponse:
    try:
        dag, reasoning = await generate_and_validate(body.description, provider, body.reasoning)
    except AIProviderFailedError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    except DagGenerationExhaustedError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    return GenerateDagResponse(dag_definition=dag.model_dump(), reasoning=reasoning)


@router.post("/ai/reason-stream")
async def reason_stream(
    body: GenerateDagRequest,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    provider: DagProvider = Depends(get_dag_provider),
    _rl: None = Depends(rate_limit),
):
    async def event_stream():
        try:
            async for chunk in provider.reason_stream(body.description):
                yield f"data: {chunk}\n\n"
            yield "data: [DONE]\n\n"
        except ProviderError as e:
            yield f"data: [ERROR] {e}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
