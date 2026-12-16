from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from backend.agents.critic_agent import CriticAgent
from backend.agents.eligibility_agent import EligibilityAgent
from backend.agents.schemas import RetrievedRecord
from backend.agents.search_retrieval_agent import SearchRetrievalAgent
from backend.agents.summarizer_agent import SummarizerAgent
from backend.config import get_settings
from backend.models import (
    CriticReview,
    DemonstrationScope,
    HumanReviewDecisionRequest,
    ResearchRequest,
    SearchConfiguration,
    SynthesisDraft,
    WorkflowRun,
)
from backend.observability.tracing import screening_intake_span
from backend.retrieval.pubmed import PubMedRetriever, build_pubmed_query
from backend.retrieval.rag import QdrantRAGRetriever
from backend.tools.approval import create_review_payload, record_review_decision
from backend.tools.gmail import GmailDeliveryTool


Retriever = Callable[[str], Sequence[RetrievedRecord]]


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
    ) -> None:
        if revision_limit < 0:
            raise ValueError("revision_limit must be zero or greater")
        self.search_agent = search_agent
        self.eligibility_agent = eligibility_agent
        self.summarizer_agent = summarizer_agent
        self.critic_agent = critic_agent
        self.scope = scope or DemonstrationScope()
        self.revision_limit = revision_limit
        self.gmail_delivery = gmail_delivery or GmailDeliveryTool()

    @classmethod
    def prepare(
        cls,
        request: ResearchRequest | str,
        *,
        scope: DemonstrationScope | None = None,
    ) -> WorkflowRun:
        normalized_request = (
            request
            if isinstance(request, ResearchRequest)
            else ResearchRequest(question=request)
        )
        selected_scope = scope or DemonstrationScope()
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
                f"{selected_scope.publication_year_minimum} onward through "
                f"{search_date.date().isoformat()}"
            ),
        )
        run = WorkflowRun(
            request=normalized_request,
            scope=selected_scope,
            search_date=search_date,
            search_query=search_configuration.pubmed_query,
            search_configuration=search_configuration,
        )

        with screening_intake_span(
            run_id=run.run_id,
            search_configuration=search_configuration,
        ) as trace_id:
            run.trace_id = trace_id
        return run

    def run(self, request: ResearchRequest | str) -> WorkflowRun:
        return self.execute(self.prepare(request, scope=self.scope))

    def execute(self, run: WorkflowRun) -> WorkflowRun:
        if run.status != "created":
            raise ValueError("Only a newly created workflow run can be executed")

        run.retrieval = self.search_agent.retrieve(run.request.question)
        run.search_date = run.retrieval.searched_at
        run.records = run.retrieval.records
        for source_status in run.retrieval.source_statuses:
            source_name = (
                "PubMed" if source_status.source_type == "live" else "Synthetic RAG"
            )
            if source_status.status == "failed":
                run.warnings.append(
                    f"{source_name} retrieval failed "
                    f"({source_status.error_type}); continuing with available sources."
                )
            elif source_status.status == "empty":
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

        run.eligibility = self.eligibility_agent.run(run.records, run.scope)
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

        draft, critic = self._synthesize_and_review(run, included_records)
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
        if decision.decision == "request_changes":
            revised_run = run.model_copy(deep=True)
            record_review_decision(revised_run, decision)
            return self.revise_for_human_review(
                revised_run,
                decision.comments or "",
            )
        record_review_decision(run, decision)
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
        self.gmail_delivery.send(run)
        return run

    def _synthesize_and_review(
        self,
        run: WorkflowRun,
        included_records: Sequence[RetrievedRecord],
        *,
        revision_instructions: Sequence[str] = (),
    ) -> tuple[SynthesisDraft, CriticReview]:
        recent_period = (
            f"{run.scope.publication_year_minimum} onward through "
            f"{run.search_date.date().isoformat()}"
        )
        draft = self.summarizer_agent.run(
            run.records,
            run.eligibility,
            revision_instructions=revision_instructions,
            search_date=run.search_date,
            recent_period=recent_period,
        )
        critic = self.critic_agent.run(
            draft,
            included_records,
            screened_records=run.records,
            eligibility=run.eligibility,
        )

        while not critic.approved and run.revision_count < self.revision_limit:
            draft = self.summarizer_agent.run(
                run.records,
                run.eligibility,
                revision_instructions=critic.revision_instructions,
                search_date=run.search_date,
                recent_period=recent_period,
            )
            run.revision_count += 1
            critic = self.critic_agent.run(
                draft,
                included_records,
                screened_records=run.records,
                eligibility=run.eligibility,
            )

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
) -> WorkflowOrchestrator:
    selected_scope = scope or DemonstrationScope()
    settings = get_settings()
    pubmed_retriever = PubMedRetriever(
        scope=selected_scope,
        timeout_seconds=settings.pubmed_timeout_seconds,
        max_results=selected_scope.result_limit,
    )
    selected_rag_retriever = rag_retriever or QdrantRAGRetriever()
    search_agent = SearchRetrievalAgent(
        live_search=pubmed_retriever,
        synthetic_search=selected_rag_retriever,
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
