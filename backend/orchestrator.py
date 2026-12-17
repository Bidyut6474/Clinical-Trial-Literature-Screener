import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from backend.agents.critic_agent import CriticAgent
from backend.agents.eligibility_agent import EligibilityAgent
from backend.agents.schemas import RetrievedRecord
from backend.agents.search_retrieval_agent import SearchRetrievalAgent
from backend.agents.summarizer_agent import SummarizerAgent
from backend.config import get_settings
from backend.models import (
    AgentExecutionRecord,
    CriticReview,
    DemonstrationScope,
    HumanReviewDecisionRequest,
    ResearchRequest,
    SearchConfiguration,
    SynthesisDraft,
    WorkflowRun,
)
from backend.observability.logger import diagnostic
from backend.observability.tracing import (
    screening_intake_span,
    workflow_stage_span,
)
from backend.retrieval.pubmed import PubMedRetriever, build_pubmed_query
from backend.retrieval.rag import QdrantRAGRetriever
from backend.tools.approval import create_review_payload, record_review_decision
from backend.tools.gmail import GmailDeliveryTool


Retriever = Callable[[str], Sequence[RetrievedRecord]]


class WorkflowTimeoutError(TimeoutError):
    """Raised when overall workflow execution exceeds max_run_duration_seconds."""


class WorkflowOrchestrator:
    def __init__(
        self,
        *,
        search_agent: SearchRetrievalAgent,
        eligibility_agent: EligibilityAgent,
        summarizer_agent: SummarizerAgent,
        critic_agent: CriticAgent,
        scope: DemonstrationScope | None = None,
        revision_limit: int = 1,
        gmail_delivery: GmailDeliveryTool | None = None,
        max_run_duration_seconds: float | None = None,
    ) -> None:
        if revision_limit < 0:
            raise ValueError("revision_limit must be zero or greater")
        resolved_duration = (
            float(get_settings().workflow_timeout_seconds)
            if max_run_duration_seconds is None
            else float(max_run_duration_seconds)
        )
        if resolved_duration <= 0:
            raise ValueError("max_run_duration_seconds must be greater than zero")
        self.search_agent = search_agent
        self.eligibility_agent = eligibility_agent
        self.summarizer_agent = summarizer_agent
        self.critic_agent = critic_agent
        self.scope = scope or DemonstrationScope()
        self.revision_limit = revision_limit
        self.gmail_delivery = gmail_delivery or GmailDeliveryTool()
        self.max_run_duration_seconds = resolved_duration

    @classmethod
    def prepare(
        cls,
        request: ResearchRequest | str,
        *,
        scope: DemonstrationScope | None = None,
    ) -> WorkflowRun:
        candidate_run_id = str(uuid4())
        try:
            normalized_request = (
                request
                if isinstance(request, ResearchRequest)
                else ResearchRequest(question=request)
            )
        except (TypeError, ValueError) as error:
            with workflow_stage_span(
                "user_input_validation",
                run_id=candidate_run_id,
                metadata={
                    "status": "failed",
                    "failure_category": "invalid_input",
                    "error_type": type(error).__name__,
                },
            ):
                pass
            raise
        selected_scope = scope or DemonstrationScope(
            intervention=normalized_request.intervention,
            comparator=normalized_request.comparator,
            outcome=normalized_request.outcome,
            population=normalized_request.population,
            study_type=normalized_request.study_type,
            publication_year_minimum=normalized_request.publication_year_minimum,
            publication_year_maximum=normalized_request.publication_year_maximum,
            minimum_total_sample_size_exclusive=normalized_request.minimum_total_sample_size_exclusive,
            recent_period=(
                f"{normalized_request.publication_year_minimum} through {normalized_request.publication_year_maximum}"
                if normalized_request.publication_year_maximum is not None
                else f"{normalized_request.publication_year_minimum} onward through the search date"
            ),
        )
        settings = get_settings()
        search_date = datetime.now(UTC)
        search_configuration = SearchConfiguration(
            pubmed_query=build_pubmed_query(
                selected_scope,
                search_date=search_date,
            ),
            pubmed_result_limit=selected_scope.result_limit,
            pubmed_timeout_seconds=settings.pubmed_timeout_seconds,
            synthetic_result_limit=settings.rag_top_k,
            recent_period=(
                f"{selected_scope.publication_year_minimum} through {selected_scope.publication_year_maximum}"
                if selected_scope.publication_year_maximum is not None
                else (
                    f"{selected_scope.publication_year_minimum} onward through "
                    f"{search_date.date().isoformat()}"
                )
            ),
        )
        run = WorkflowRun(
            request=normalized_request,
            scope=selected_scope,
            search_date=search_date,
            search_query=search_configuration.pubmed_query,
            search_configuration=search_configuration,
        )

        with workflow_stage_span(
            "user_input_validation",
            run_id=run.run_id,
            metadata={"status": "validated"},
        ):
            with screening_intake_span(
                run_id=run.run_id,
                search_configuration=search_configuration,
            ) as trace_id:
                run.trace_id = trace_id
        return run

    def run(self, request: ResearchRequest | str) -> WorkflowRun:
        run = self.prepare(request, scope=self.scope)
        try:
            return self.execute(run)
        except Exception as error:
            diagnostic(
                run_id=run.run_id,
                stage="orchestrator",
                event="workflow_failed",
                message=f"{type(error).__name__}: {error}",
                level=logging.ERROR,
            )
            raise

    def _check_run_deadline(self, run: WorkflowRun, deadline: float | None) -> None:
        if deadline is not None and perf_counter() > deadline:
            message = (
                f"Workflow execution exceeded the {self.max_run_duration_seconds:g}s "
                "run duration limit."
            )
            run.status = "failed"
            run.warnings.append(message)
            diagnostic(
                run_id=run.run_id,
                stage="orchestrator",
                event="workflow_timeout",
                message=message,
                level=logging.ERROR,
            )
            raise WorkflowTimeoutError(message)

    @contextmanager
    def _track_agent_execution(
        self,
        run: WorkflowRun,
        *,
        agent_name: str,
        stage: str,
        input_summary: dict[str, object],
    ) -> Iterator[AgentExecutionRecord]:
        entry = AgentExecutionRecord(
            agent_name=agent_name,
            stage=stage,
            status="running",
            input=input_summary,
        )
        run.agent_executions.append(entry)
        started = perf_counter()
        try:
            yield entry
        except Exception as error:
            entry.status = "failed"
            entry.error = f"{type(error).__name__}: {error}"
            entry.completed_at = datetime.now(UTC)
            entry.duration_ms = round((perf_counter() - started) * 1000, 3)
            run.status = "failed"
            raise
        else:
            entry.status = "completed"
            entry.completed_at = datetime.now(UTC)
            entry.duration_ms = round((perf_counter() - started) * 1000, 3)

    def execute(self, run: WorkflowRun) -> WorkflowRun:
        if run.status != "created":
            raise ValueError("Only a newly created workflow run can be executed")

        deadline = perf_counter() + self.max_run_duration_seconds
        diagnostic(
            run_id=run.run_id,
            stage="orchestrator",
            event="workflow_execute",
            message=f"Executing workflow status={run.status}",
        )
        with workflow_stage_span("retrieval", run_id=run.run_id):
            with self._track_agent_execution(
                run,
                agent_name="SearchRetrievalAgent",
                stage="retrieval",
                input_summary={"question": run.request.question},
            ) as agent_entry:
                if isinstance(self.search_agent, SearchRetrievalAgent):
                    run.retrieval = self.search_agent.retrieve(
                        run.request.question,
                        run_id=run.run_id,
                    )
                else:
                    run.retrieval = self.search_agent.retrieve(run.request.question)
                agent_entry.output = {
                    "record_count": len(run.retrieval.records),
                    "source_statuses": [
                        source.model_dump(mode="json")
                        for source in run.retrieval.source_statuses
                    ],
                }
        diagnostic(
            run_id=run.run_id,
            stage="retrieval",
            event="retrieval_completed",
            message=(
                f"records={len(run.retrieval.records)} "
                f"statuses={[source.status for source in run.retrieval.source_statuses]}"
            ),
        )
        run.search_date = run.retrieval.searched_at
        run.records = run.retrieval.records
        for source_status in run.retrieval.source_statuses:
            source_name = (
                "PubMed" if source_status.source_type == "live" else "Synthetic RAG"
            )
            source_enabled = (
                run.request.data_source in {"both", "pubmed"}
                if source_status.source_type == "live"
                else (
                    run.request.include_synthetic
                    and run.request.data_source in {"both", "synthetic"}
                )
            )
            if source_status.status == "failed":
                run.warnings.append(
                    f"{source_name} retrieval failed "
                    f"({source_status.error_type}); continuing with available sources."
                )
            elif source_status.status == "empty" and source_enabled:
                run.warnings.append(f"{source_name} returned no matching records.")
            if source_status.limit_reached:
                run.warnings.append(
                    f"{source_name} reached its configured "
                    f"{source_status.result_limit}-record retrieval limit after "
                    f"returning {source_status.result_count} unique records; "
                    "additional matching evidence may be unavailable."
                )

        if not run.records:
            any_failure = any(
                result.status == "failed"
                for result in run.retrieval.source_statuses
            )
            run.status = "failed" if any_failure else "retrieval_complete"
            run.warnings.append("No evidence was available for eligibility screening.")
            return run

        self._check_run_deadline(run, deadline)
        with workflow_stage_span("eligibility", run_id=run.run_id):
            with self._track_agent_execution(
                run,
                agent_name="EligibilityAgent",
                stage="eligibility",
                input_summary={
                    "record_count": len(run.records),
                    "scope": run.scope.model_dump(mode="json"),
                },
            ) as agent_entry:
                run.eligibility = self.eligibility_agent.run(run.records, run.scope)
                agent_entry.output = {
                    "included": sum(
                        1 for d in run.eligibility.decisions if d.status == "include"
                    ),
                    "excluded": sum(
                        1 for d in run.eligibility.decisions if d.status == "exclude"
                    ),
                    "needs_review": sum(
                        1 for d in run.eligibility.decisions if d.status == "needs_review"
                    ),
                }
        included_records = [
            record
            for record in run.records
            if any(
                decision.record_id == record.source_id
                and decision.decision == "include"
                for decision in run.eligibility.decisions
            )
        ]

        if not included_records:
            run.status = "draft_ready"
            run.warnings.append(
                "No records met all eligibility criteria. "
                "No evidence synthesis was generated."
            )
            return run

        self._check_run_deadline(run, deadline)
        draft, critic = self._synthesize_and_review(
            run,
            included_records,
            deadline=deadline,
        )
        run.draft = draft
        run.critic = critic
        if critic.approved:
            run.status = "approved_for_human_review"
            create_review_payload(run)
        else:
            self._mark_revision_required(run)
        return run

    def submit_human_decision(
        self,
        run: WorkflowRun,
        decision: HumanReviewDecisionRequest,
    ) -> WorkflowRun:
        with workflow_stage_span(
            "human_approval",
            run_id=run.run_id,
            metadata={"decision": decision.decision},
        ) as span:
            if decision.decision == "request_changes":
                revised_run = run.model_copy(deep=True)
                record_review_decision(revised_run, decision)
                return self.revise_for_human_review(
                    revised_run,
                    decision.comments or "",
                )
            record_review_decision(run, decision)
            if span is not None and hasattr(span, "metadata"):
                span.metadata["approval_status"] = run.status
        return run

    def revise_for_human_review(
        self,
        run: WorkflowRun,
        comments: str,
    ) -> WorkflowRun:
        if run.status != "changes_requested":
            raise ValueError("The workflow has no pending change request")
        if not comments.strip():
            raise ValueError("Human review changes require specific comments")
        included_records = [
            record
            for record in run.records
            if any(
                decision.record_id == record.source_id
                and decision.status == "include"
                for decision in run.eligibility.decisions
            )
        ]
        if not included_records:
            raise ValueError("The workflow has no included records to revise")

        run.revision_count = 0
        run.review_payload = None
        draft, critic = self._synthesize_and_review(
            run,
            included_records,
            revision_instructions=[comments],
        )
        run.draft = draft
        run.critic = critic
        if critic.approved:
            run.status = "approved_for_human_review"
            create_review_payload(run)
        else:
            self._mark_revision_required(run)
        return run

    def deliver_approved(self, run: WorkflowRun) -> WorkflowRun:
        with workflow_stage_span("gmail_delivery", run_id=run.run_id) as span:
            delivery = self.gmail_delivery.send(run)
            if span is not None and hasattr(span, "metadata"):
                span.metadata["delivery_status"] = delivery.status
        return run

    def _run_summarizer(
        self,
        run: WorkflowRun,
        included_records: Sequence[RetrievedRecord],
        *,
        revision_instructions: Sequence[str],
        recent_period: str,
        revision_metadata: dict[str, object] | None = None,
    ) -> SynthesisDraft:
        with workflow_stage_span(
            "summarization",
            run_id=run.run_id,
            metadata=revision_metadata,
        ) as span:
            with self._track_agent_execution(
                run,
                agent_name="SummarizerAgent",
                stage="summarization",
                input_summary={
                    "included_record_ids": [r.source_id for r in included_records],
                    "revision_count": run.revision_count,
                    "revision_instructions": list(revision_instructions),
                },
            ) as agent_entry:
                draft = self.summarizer_agent.run(
                    run.records,
                    run.eligibility,
                    revision_instructions=revision_instructions,
                    search_date=run.search_date,
                    recent_period=recent_period,
                )
                agent_entry.output = {
                    "evidence_count": len(draft.evidence),
                    "limitations_count": len(draft.limitations),
                }
            if span is not None and hasattr(span, "metadata"):
                span.metadata["tool_calls"] = 1
                span.metadata["revision_count"] = run.revision_count
                span.metadata["token_usage"] = getattr(
                    self.summarizer_agent,
                    "last_token_usage",
                    {},
                )
        return draft

    def _run_critic(
        self,
        run: WorkflowRun,
        draft: SynthesisDraft,
        included_records: Sequence[RetrievedRecord],
    ) -> CriticReview:
        with workflow_stage_span("critic_review", run_id=run.run_id) as span:
            with self._track_agent_execution(
                run,
                agent_name="CriticAgent",
                stage="critic_review",
                input_summary={
                    "evidence_count": len(draft.evidence),
                    "screened_count": len(run.records),
                    "revision_count": run.revision_count,
                },
            ) as agent_entry:
                critic = self.critic_agent.run(
                    draft,
                    included_records,
                    screened_records=run.records,
                    eligibility=run.eligibility,
                )
                agent_entry.output = {
                    "approved": critic.approved,
                    "status": critic.status,
                    "issues_count": len(critic.issues),
                }
            if span is not None and hasattr(span, "metadata"):
                span.metadata["tool_calls"] = 1
                span.metadata["token_usage"] = getattr(
                    self.critic_agent,
                    "last_token_usage",
                    {},
                )
        return critic

    def _synthesize_and_review(
        self,
        run: WorkflowRun,
        included_records: Sequence[RetrievedRecord],
        *,
        revision_instructions: Sequence[str] = (),
        deadline: float | None = None,
    ) -> tuple[SynthesisDraft, CriticReview]:
        recent_period = (
            f"{run.scope.publication_year_minimum} onward through "
            f"{run.search_date.date().isoformat()}"
        )
        draft = self._run_summarizer(
            run,
            included_records,
            revision_instructions=revision_instructions,
            recent_period=recent_period,
        )
        self._check_run_deadline(run, deadline)
        critic = self._run_critic(run, draft, included_records)

        while not critic.approved and run.revision_count < self.revision_limit:
            self._check_run_deadline(run, deadline)
            draft = self._run_summarizer(
                run,
                included_records,
                revision_instructions=critic.revision_instructions,
                recent_period=recent_period,
                revision_metadata={"revision": run.revision_count + 1},
            )
            run.revision_count += 1
            self._check_run_deadline(run, deadline)
            critic = self._run_critic(run, draft, included_records)

        return draft, critic

    def _mark_revision_required(self, run: WorkflowRun) -> None:
        run.status = "revision_required"
        run.warnings.append(
            "The critic still requires changes after the configured "
            f"revision limit ({self.revision_limit}); the draft is not approved."
        )
        run.warnings.extend(
            f"Unresolved critic instruction: {instruction}"
            for instruction in (run.critic.revision_instructions if run.critic else [])
        )


def build_default_orchestrator(
    *,
    scope: DemonstrationScope | None = None,
    rag_retriever: QdrantRAGRetriever | None = None,
    data_source: str = "both",
    include_synthetic: bool = True,
) -> WorkflowOrchestrator:
    selected_scope = scope or DemonstrationScope()
    settings = get_settings()
    use_live = data_source in {"both", "pubmed"}
    use_synthetic = include_synthetic and data_source in {"both", "synthetic"}
    live_search: Retriever = (
        PubMedRetriever(
            scope=selected_scope,
            timeout_seconds=settings.pubmed_timeout_seconds,
            max_results=selected_scope.result_limit,
        )
        if use_live
        else (lambda _query: [])
    )
    synthetic_search: Retriever = (
        (rag_retriever or QdrantRAGRetriever())
        if use_synthetic
        else (lambda _query: [])
    )
    search_agent = SearchRetrievalAgent(
        live_search=live_search,
        synthetic_search=synthetic_search,
        live_result_limit=selected_scope.result_limit,
        synthetic_result_limit=settings.rag_top_k,
    )
    return WorkflowOrchestrator(
        search_agent=search_agent,
        eligibility_agent=EligibilityAgent(),
        summarizer_agent=SummarizerAgent(),
        critic_agent=CriticAgent(),
        scope=selected_scope,
    )
