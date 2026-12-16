from functools import partial
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from backend.config import get_settings
from backend.models import (
    HumanReviewDecisionRequest,
    HumanReviewPayload,
    HumanReviewUpdate,
    ResearchRequest,
    WorkflowRun,
)
from backend.orchestrator import WorkflowOrchestrator, build_default_orchestrator
from backend.retrieval.dataset import (
    SyntheticAbstractDataset,
    records_from_dataset,
)
from backend.retrieval.rag import QdrantRAGRetriever
from backend.tools.approval import (
    ReviewStateError,
    StaleReviewVersionError,
    record_review_decision,
    update_review_details,
)


_MAX_UPLOAD_BYTES = 5 * 1024 * 1024


class DatasetUploadResponse(BaseModel):
    status: Literal["ready_to_screen"]
    records_indexed: int = Field(ge=1)
    collection: str
    message: str


class DatasetStatusResponse(BaseModel):
    ready: bool
    records_indexed: int = Field(ge=0)


settings = get_settings()
allowed_origins = [
    origin.strip()
    for origin in settings.frontend_origins.split(",")
    if origin.strip()
]

app = FastAPI(
    title="LitScope API",
    version="0.1.0",
    description="REST API for the LitScope clinical literature screening workflow.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Content-Type", "Authorization"],
)
app.state.rag_retriever = QdrantRAGRetriever()
app.state.workflow_runs = {}
app.state.workflow_orchestrators = {}


@app.get("/api/v1/health", tags=["system"])
async def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "litscope"}


@app.post(
    "/api/v1/screenings",
    response_model=WorkflowRun,
    status_code=201,
    tags=["screenings"],
)
async def create_screening(
    request: Request,
    screening_request: ResearchRequest,
) -> WorkflowRun:
    try:
        run = await run_in_threadpool(
            WorkflowOrchestrator.prepare,
            screening_request,
        )
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    request.app.state.workflow_runs[run.run_id] = run
    return run


@app.get(
    "/api/v1/screenings",
    response_model=list[WorkflowRun],
    tags=["screenings"],
)
async def list_screenings(request: Request) -> list[WorkflowRun]:
    runs = request.app.state.workflow_runs.values()
    return sorted(runs, key=lambda run: run.search_date, reverse=True)


def _get_workflow_run(request: Request, run_id: str) -> WorkflowRun:
    run = request.app.state.workflow_runs.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Screening run was not found")
    return run


@app.post(
    "/api/v1/screenings/{run_id}/execute",
    response_model=WorkflowRun,
    tags=["screenings"],
)
async def execute_screening(request: Request, run_id: str) -> WorkflowRun:
    run = _get_workflow_run(request, run_id)
    if run.status != "created":
        raise HTTPException(
            status_code=409,
            detail="Only a newly created screening run can be executed",
        )
    try:
        orchestrator = build_default_orchestrator(
            scope=run.scope,
            rag_retriever=_get_rag_retriever(request),
        )
        completed_run = await run_in_threadpool(orchestrator.execute, run)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    request.app.state.workflow_runs[run_id] = completed_run
    request.app.state.workflow_orchestrators[run_id] = orchestrator
    return completed_run


@app.get(
    "/api/v1/screenings/{run_id}/review",
    response_model=HumanReviewPayload,
    tags=["screenings"],
)
async def get_human_review(request: Request, run_id: str) -> HumanReviewPayload:
    run = _get_workflow_run(request, run_id)
    if run.review_payload is None:
        raise HTTPException(
            status_code=409,
            detail="This screening run has no critic-approved review payload",
        )
    return run.review_payload


@app.patch(
    "/api/v1/screenings/{run_id}/review",
    response_model=HumanReviewPayload,
    tags=["screenings"],
)
async def update_human_review(
    request: Request,
    run_id: str,
    update: HumanReviewUpdate,
) -> HumanReviewPayload:
    run = _get_workflow_run(request, run_id)
    try:
        review_payload = update_review_details(run, update)
    except ReviewStateError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    request.app.state.workflow_runs[run_id] = run
    return review_payload


@app.post(
    "/api/v1/screenings/{run_id}/decision",
    response_model=WorkflowRun,
    tags=["screenings"],
)
async def submit_human_decision(
    request: Request,
    run_id: str,
    decision: HumanReviewDecisionRequest,
) -> WorkflowRun:
    run = _get_workflow_run(request, run_id)
    if decision.decision == "request_changes":
        orchestrator = request.app.state.workflow_orchestrators.get(run_id)
        if orchestrator is None:
            raise HTTPException(
                status_code=409,
                detail="The screening run cannot revise this review",
            )
        try:
            run = await run_in_threadpool(
                orchestrator.submit_human_decision,
                run,
                decision,
            )
        except StaleReviewVersionError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ReviewStateError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
    else:
        try:
            record_review_decision(run, decision)
        except StaleReviewVersionError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ReviewStateError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
    request.app.state.workflow_runs[run_id] = run
    return run


@app.post(
    "/api/v1/screenings/{run_id}/send",
    response_model=WorkflowRun,
    tags=["screenings"],
)
async def send_approved_review(request: Request, run_id: str) -> WorkflowRun:
    run = _get_workflow_run(request, run_id)
    orchestrator = request.app.state.workflow_orchestrators.get(run_id)
    if orchestrator is None:
        raise HTTPException(
            status_code=409,
            detail="The screening run cannot deliver this review",
        )
    try:
        run = await run_in_threadpool(orchestrator.deliver_approved, run)
    except ReviewStateError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    request.app.state.workflow_runs[run_id] = run
    return run


def _get_rag_retriever(request: Request) -> QdrantRAGRetriever:
    retriever = getattr(request.app.state, "rag_retriever", None)
    if retriever is None:
        retriever = QdrantRAGRetriever()
        request.app.state.rag_retriever = retriever
    return retriever


@app.get(
    "/api/v1/datasets/synthetic/status",
    response_model=DatasetStatusResponse,
    tags=["datasets"],
)
async def synthetic_dataset_status(request: Request) -> DatasetStatusResponse:
    retriever = _get_rag_retriever(request)
    record_count = await run_in_threadpool(retriever.indexed_record_count)
    return DatasetStatusResponse(ready=record_count > 0, records_indexed=record_count)


@app.post(
    "/api/v1/datasets/synthetic/upload",
    response_model=DatasetUploadResponse,
    status_code=201,
    tags=["datasets"],
)
async def upload_synthetic_dataset(
    request: Request,
    file: UploadFile = File(...),
) -> DatasetUploadResponse:
    if not file.filename or Path(file.filename).suffix.lower() != ".json":
        await file.close()
        raise HTTPException(status_code=400, detail="Upload a .json dataset file")

    try:
        contents = await file.read(_MAX_UPLOAD_BYTES + 1)
    finally:
        await file.close()

    if len(contents) > _MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Dataset file must be 5 MB or smaller",
        )

    try:
        dataset = SyntheticAbstractDataset.model_validate_json(contents)
    except ValidationError as error:
        raise HTTPException(
            status_code=422,
            detail="JSON does not match the synthetic abstracts dataset format",
        ) from error

    records = records_from_dataset(dataset)
    retriever = _get_rag_retriever(request)

    records_indexed = await run_in_threadpool(
        partial(retriever.index_records, records, replace=True)
    )
    return DatasetUploadResponse(
        status="ready_to_screen",
        records_indexed=records_indexed,
        collection=retriever.collection_name,
        message="Dataset validated and indexed in Qdrant. Ready to screen.",
    )
