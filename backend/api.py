from functools import partial
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from backend.agents.chat_agent import EvidenceChatAgent
from backend.config import get_settings
from backend.database import MySQLStore
from backend.models import (
    ChatRequest,
    ChatResponse,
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
from backend.retrieval.errors import RetrievalError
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
    filename: str | None = None
    message: str


class DatasetStatusResponse(BaseModel):
    ready: bool
    records_indexed: int = Field(ge=0)
    filename: str | None = None


class GmailIntegrationStatus(BaseModel):
    connected: bool
    credentials_present: bool
    token_present: bool
    status_label: str


class PubMedIntegrationStatus(BaseModel):
    configured: bool
    api_key_configured: bool
    timeout_seconds: int = Field(ge=1)
    result_limit: int = Field(ge=1)


class LLMIntegrationStatus(BaseModel):
    provider: str
    model: str
    api_key_configured: bool
    timeout_seconds: int = Field(ge=1)


class VectorDBIntegrationStatus(BaseModel):
    provider: str = "Qdrant (local)"
    collection: str
    embedding_model: str
    top_k: int = Field(ge=1)
    records_indexed: int = Field(ge=0)


class ObservabilityIntegrationStatus(BaseModel):
    provider: str = "LangSmith"
    tracing_enabled: bool
    api_key_configured: bool
    project: str


class AgentRetrySettings(BaseModel):
    revision_limit: int = Field(ge=0)
    environment: str


class IntegrationsSettingsResponse(BaseModel):
    gmail: GmailIntegrationStatus
    pubmed: PubMedIntegrationStatus
    llm: LLMIntegrationStatus
    vector_db: VectorDBIntegrationStatus
    observability: ObservabilityIntegrationStatus
    agents: AgentRetrySettings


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
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)
app.state.rag_retriever = QdrantRAGRetriever()
app.state.workflow_runs = {}
app.state.workflow_orchestrators = {}
app.state.uploaded_dataset_filename = None
app.state.mysql_store = None
app.state.database_error = None


@app.on_event("startup")
async def initialize_database() -> None:
    store = MySQLStore(settings)
    try:
        await run_in_threadpool(store.initialize)
        persisted_runs = await run_in_threadpool(store.list_runs)
        app.state.mysql_store = store
        app.state.workflow_runs.update(
            {run.run_id: run for run in persisted_runs}
        )
    except RuntimeError as error:
        app.state.database_error = str(error)


def _save_workflow_run(request: Request, run: WorkflowRun) -> None:
    store = getattr(request.app.state, "mysql_store", None)
    if store is None:
        detail = getattr(request.app.state, "database_error", None)
        if detail is None:
            return
        raise HTTPException(
            status_code=503,
            detail=detail,
        )
    try:
        store.save_run(run)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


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
    _save_workflow_run(request, run)
    request.app.state.workflow_runs[run.run_id] = run
    return run


@app.get(
    "/api/v1/screenings",
    response_model=list[WorkflowRun],
    tags=["screenings"],
)
async def list_screenings(request: Request) -> list[WorkflowRun]:
    store = getattr(request.app.state, "mysql_store", None)
    if store is not None:
        try:
            persisted_runs = await run_in_threadpool(store.list_runs)
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        request.app.state.workflow_runs.update(
            {run.run_id: run for run in persisted_runs}
        )
    runs = request.app.state.workflow_runs.values()
    return sorted(runs, key=lambda run: run.search_date, reverse=True)


def _get_workflow_run(request: Request, run_id: str) -> WorkflowRun:
    run = request.app.state.workflow_runs.get(run_id)
    if run is None:
        store = getattr(request.app.state, "mysql_store", None)
        if store is not None:
            run = store.get_run(run_id)
            if run is not None:
                request.app.state.workflow_runs[run_id] = run
    if run is None:
        raise HTTPException(status_code=404, detail="Screening run was not found")
    return run


@app.delete(
    "/api/v1/screenings/{run_id}",
    status_code=204,
    tags=["screenings"],
)
async def delete_screening(request: Request, run_id: str) -> None:
    _get_workflow_run(request, run_id)
    store = getattr(request.app.state, "mysql_store", None)
    if store is not None:
        try:
            await run_in_threadpool(store.delete_run, run_id)
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
    request.app.state.workflow_runs.pop(run_id, None)
    request.app.state.workflow_orchestrators.pop(run_id, None)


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
            data_source=run.request.data_source,
            include_synthetic=run.request.include_synthetic,
        )
        completed_run = await run_in_threadpool(orchestrator.execute, run)
    except TimeoutError as error:
        request.app.state.workflow_runs[run_id] = run
        _save_workflow_run(request, run)
        raise HTTPException(status_code=504, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    request.app.state.workflow_runs[run_id] = completed_run
    request.app.state.workflow_orchestrators[run_id] = orchestrator
    _save_workflow_run(request, completed_run)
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
    _save_workflow_run(request, run)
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
    _save_workflow_run(request, run)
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
    _save_workflow_run(request, run)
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
    filename = (
        getattr(request.app.state, "uploaded_dataset_filename", None)
        if record_count > 0
        else None
    )
    return DatasetStatusResponse(
        ready=record_count > 0,
        records_indexed=record_count,
        filename=filename,
    )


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

    safe_filename = Path(file.filename).name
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
    request.app.state.uploaded_dataset_filename = safe_filename
    return DatasetUploadResponse(
        status="ready_to_screen",
        records_indexed=records_indexed,
        collection=retriever.collection_name,
        filename=safe_filename,
        message="Dataset validated and prepared. Ready to screen.",
    )


@app.delete(
    "/api/v1/datasets/synthetic",
    response_model=DatasetStatusResponse,
    tags=["datasets"],
)
async def delete_synthetic_dataset(request: Request) -> DatasetStatusResponse:
    retriever = _get_rag_retriever(request)
    await run_in_threadpool(retriever.clear_index)
    request.app.state.uploaded_dataset_filename = None
    return DatasetStatusResponse(ready=False, records_indexed=0, filename=None)


@app.post(
    "/api/v1/chat",
    response_model=ChatResponse,
    tags=["chat"],
)
async def chat_with_dataset(
    request: Request,
    chat_request: ChatRequest,
) -> ChatResponse:
    retriever = _get_rag_retriever(request)
    indexed_count = await run_in_threadpool(retriever.indexed_record_count)
    if indexed_count == 0:
        raise HTTPException(
            status_code=409,
            detail="No dataset indexed yet. Upload a JSON file first.",
        )

    try:
        records = await run_in_threadpool(retriever.search, chat_request.question)
    except RetrievalError as error:
        raise HTTPException(
            status_code=503,
            detail=f"Could not search Qdrant index: {error}",
        ) from error

    if not records:
        return ChatResponse(
            question=chat_request.question,
            answer="No matching records were found in the uploaded dataset for your question.",
            citations=[],
            records_searched=indexed_count,
        )

    try:
        chat_agent = EvidenceChatAgent()
        answer, citations = await run_in_threadpool(
            chat_agent.answer_question,
            chat_request.question,
            records,
        )
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    return ChatResponse(
        question=chat_request.question,
        answer=answer,
        citations=citations,
        records_searched=indexed_count,
    )


@app.get(
    "/api/v1/settings",
    response_model=IntegrationsSettingsResponse,
    tags=["system"],
)
async def get_integrations_settings(
    request: Request,
) -> IntegrationsSettingsResponse:
    current_settings = get_settings()
    retriever = _get_rag_retriever(request)
    records_indexed = await run_in_threadpool(retriever.indexed_record_count)

    credentials_present = current_settings.gmail_credentials_path.exists()
    token_present = current_settings.gmail_token_path.exists()
    gmail_connected = credentials_present and token_present
    if gmail_connected:
        gmail_label = "Connected"
    elif credentials_present:
        gmail_label = "OAuth token missing"
    else:
        gmail_label = "Credentials missing"

    return IntegrationsSettingsResponse(
        gmail=GmailIntegrationStatus(
            connected=gmail_connected,
            credentials_present=credentials_present,
            token_present=token_present,
            status_label=gmail_label,
        ),
        pubmed=PubMedIntegrationStatus(
            configured=bool(current_settings.pubmed_email.strip()),
            api_key_configured=bool(
                current_settings.pubmed_api_key.get_secret_value().strip()
            ),
            timeout_seconds=current_settings.pubmed_timeout_seconds,
            result_limit=8,
        ),
        llm=LLMIntegrationStatus(
            provider=current_settings.llm_provider,
            model=current_settings.groq_model,
            api_key_configured=bool(
                current_settings.groq_api_key.get_secret_value().strip()
            ),
            timeout_seconds=current_settings.llm_timeout_seconds,
        ),
        vector_db=VectorDBIntegrationStatus(
            collection=retriever.collection_name,
            embedding_model=current_settings.rag_embedding_model,
            top_k=current_settings.rag_top_k,
            records_indexed=records_indexed,
        ),
        observability=ObservabilityIntegrationStatus(
            tracing_enabled=current_settings.langsmith_tracing,
            api_key_configured=bool(
                current_settings.langsmith_api_key.get_secret_value().strip()
            ),
            project=current_settings.langsmith_project,
        ),
        agents=AgentRetrySettings(
            revision_limit=1,
            environment=current_settings.app_environment,
        ),
    )
