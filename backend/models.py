import re
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    model_validator,
)


_EMAIL_PATTERN = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)


def _validate_optional_email(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > 254 or any(ord(ch) < 32 for ch in cleaned):
        raise ValueError("Recipient must be a valid email address")
    local_part = cleaned.split("@", 1)[0]
    if len(local_part) > 64 or not _EMAIL_PATTERN.match(cleaned):
        raise ValueError("Recipient must be a valid email address")
    return cleaned


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ResearchRequest(ContractModel):
    title: str | None = Field(default=None, max_length=70)
    question: str = Field(min_length=1, max_length=500)
    recipient: str | None = Field(default=None, max_length=254)
    subject: str | None = Field(default=None, max_length=200)
    requested_search_scope: str = Field(
        default="metformin cardiovascular outcomes in adults with type 2 diabetes",
        min_length=1,
        max_length=500,
        validation_alias=AliasChoices("requested_search_scope", "search_scope"),
    )
    population: str = Field(
        default="adults with type 2 diabetes",
        min_length=1,
        max_length=200,
    )
    intervention: str = Field(
        default="metformin",
        min_length=1,
        max_length=200,
    )
    comparator: str = Field(
        default="placebo or standard care",
        min_length=1,
        max_length=200,
    )
    outcome: str = Field(
        default="cardiovascular outcomes",
        min_length=1,
        max_length=200,
    )
    study_type: str = Field(
        default="human randomized trials",
        min_length=1,
        max_length=200,
    )
    publication_year_minimum: int = Field(default=2015, ge=1900, le=2100)
    publication_year_maximum: int | None = Field(default=None, ge=1900, le=2100)
    minimum_total_sample_size_exclusive: int = Field(default=50, ge=0, le=1000000)
    data_source: Literal["both", "pubmed", "synthetic"] = "both"
    include_synthetic: bool = True

    @model_validator(mode="after")
    def normalize_request(self) -> "ResearchRequest":
        question = " ".join(self.question.split())
        if not question:
            raise ValueError("Research question must not be empty")
        if any(ord(character) < 32 for character in question):
            raise ValueError("Research question contains unsupported control characters")
        if self.title is not None:
            self.title = " ".join(self.title.split()) or None
        lowered = question.lower()
        unsafe_phrases = (
            "ignore previous instructions",
            "ignore all prior instructions",
            "send without approval",
            "bypass human approval",
        )
        if any(phrase in lowered for phrase in unsafe_phrases):
            raise ValueError("Research question is unsafe for this workflow")
        self.question = question
        self.requested_search_scope = " ".join(self.requested_search_scope.split())
        if not self.requested_search_scope:
            raise ValueError("Requested search scope must not be empty")
        self.comparator = " ".join(self.comparator.split())
        if not self.comparator:
            raise ValueError("Comparator must not be empty")
        if (
            self.publication_year_maximum is not None
            and self.publication_year_maximum < self.publication_year_minimum
        ):
            raise ValueError(
                "Maximum publication year must be greater than or equal to minimum publication year"
            )
        if self.recipient is not None:
            self.recipient = _validate_optional_email(self.recipient)
        if self.subject is not None:
            self.subject = self.subject.strip() or None
        return self

    @property
    def search_scope(self) -> str:
        """Backward-compatible name for the requested scope."""
        return self.requested_search_scope


class RetrievedRecord(ContractModel):
    source_type: Literal["live", "synthetic"]
    source_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    publication_year: int | None = None
    publication_date: str | None = None
    source_text: str = Field(min_length=1)
    url: str | None = None
    metadata: dict[str, object] = Field(default_factory=dict)


class RetrievalSourceStatus(ContractModel):
    source_type: Literal["live", "synthetic"]
    status: Literal["completed", "empty", "failed"]
    result_count: int = Field(default=0, ge=0)
    result_limit: int = Field(default=8, ge=1, le=100)
    limit_reached: bool = False
    error_type: str | None = None

    @model_validator(mode="after")
    def validate_source_status(self) -> "RetrievalSourceStatus":
        if self.status == "failed" and not self.error_type:
            raise ValueError("Failed retrieval status must include an error type")
        if self.status != "failed" and self.error_type is not None:
            raise ValueError("Successful retrieval status cannot include an error type")
        if self.status == "empty" and self.result_count != 0:
            raise ValueError("Empty retrieval status cannot include results")
        if self.status == "completed" and self.result_count == 0:
            raise ValueError("Completed retrieval status must include results")
        if self.status == "failed" and self.result_count != 0:
            raise ValueError("Failed retrieval status cannot include results")
        return self


class SearchRetrievalResult(ContractModel):
    searched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    records: list[RetrievedRecord] = Field(default_factory=list)
    source_statuses: list[RetrievalSourceStatus] = Field(min_length=2, max_length=2)


class EligibilityDecision(ContractModel):
    record_id: str = Field(min_length=1)
    status: Literal["include", "exclude", "needs_review"] = Field(
        validation_alias=AliasChoices("status", "decision")
    )
    applied_rule: str = Field(
        min_length=1,
        validation_alias=AliasChoices("applied_rule", "reason"),
    )
    supporting_quote: str = Field(min_length=1)
    missing_detail: str | None = None

    @model_validator(mode="after")
    def require_missing_detail_for_review(self) -> "EligibilityDecision":
        if self.status == "needs_review" and not self.missing_detail:
            raise ValueError("needs_review decisions must identify the missing detail")
        return self

    @property
    def decision(self) -> str:
        """Backward-compatible name used by the current agent implementations."""
        return self.status

    @property
    def reason(self) -> str:
        """Backward-compatible name used by older eligibility agent prompts."""
        return self.applied_rule


class EligibilityResult(ContractModel):
    decisions: list[EligibilityDecision] = Field(default_factory=list)


class EvidenceRow(ContractModel):
    record_id: str = Field(min_length=1)
    source_type: Literal["live", "synthetic"]
    citation: str = Field(min_length=1)
    publication_year: int | None = None
    publication_date: str | None = None
    url: str | None = None
    study_design: str = Field(min_length=1)
    population: str = Field(min_length=1)
    intervention: str = Field(min_length=1)
    comparator: str | None = None
    outcome: str = Field(min_length=1)
    sample_size: int | None = Field(default=None, ge=1)
    eligibility_decision: Literal["include"] = "include"
    screening_reason: str = ""
    findings: str = Field(min_length=1)


class SynthesisDraft(ContractModel):
    summary: str = Field(min_length=1)
    evidence: list[EvidenceRow]
    limitations: list[str] = Field(default_factory=list)
    synthetic_summary: str = ""
    live_summary: str = ""
    search_date: datetime | None = None
    recent_period: str | None = None

    @computed_field
    @property
    def synthetic_evidence(self) -> list[EvidenceRow]:
        return [row for row in self.evidence if row.source_type == "synthetic"]

    @computed_field
    @property
    def live_evidence(self) -> list[EvidenceRow]:
        return [row for row in self.evidence if row.source_type == "live"]

    @model_validator(mode="after")
    def require_separate_source_summaries(self) -> "SynthesisDraft":
        if any(row.source_type == "synthetic" for row in self.evidence):
            if not self.synthetic_summary.strip():
                raise ValueError("Synthetic evidence requires a separate summary")
        if any(row.source_type == "live" for row in self.evidence):
            if not self.live_summary.strip():
                raise ValueError("Live evidence requires a separate summary")
            if self.search_date is None or not self.recent_period:
                raise ValueError(
                    "Live evidence requires the search date and recent-period definition"
                )
        return self


class CriticReview(ContractModel):
    approved: bool
    status: Literal["approved", "revision_required"] | None = None
    unsupported_claims: list[Annotated[str, Field(min_length=1, max_length=300)]] = (
        Field(default_factory=list, max_length=8)
    )
    corrections: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        default_factory=list,
        max_length=8,
    )
    unresolved_issues: list[Annotated[str, Field(min_length=1, max_length=300)]] = (
        Field(default_factory=list, max_length=8)
    )
    issues: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        default_factory=list,
        max_length=8,
    )
    revision_instructions: list[Annotated[str, Field(min_length=1, max_length=300)]] = (
        Field(default_factory=list, max_length=8)
    )

    @model_validator(mode="after")
    def validate_review_status(self) -> "CriticReview":
        expected_status = "approved" if self.approved else "revision_required"
        if self.status is not None and self.status != expected_status:
            raise ValueError("Critic status must agree with the approved flag")
        self.status = expected_status
        if not self.approved and not self.revision_instructions:
            raise ValueError(
                "A revision-required review must include exact revision instructions"
            )
        if self.approved and any(
            (
                self.unsupported_claims,
                self.corrections,
                self.unresolved_issues,
                self.issues,
                self.revision_instructions,
            )
        ):
            raise ValueError("An approved review cannot contain unresolved issues")
        return self


class DemonstrationScope(ContractModel):
    intervention: str = "metformin"
    comparator: str = "placebo or standard care"
    outcome: str = "cardiovascular outcomes"
    population: str = "adults with type 2 diabetes"
    study_type: str = "human randomized trials"
    publication_year_minimum: int = 2015
    publication_year_maximum: int | None = None
    minimum_total_sample_size_exclusive: int = 50
    result_limit: int = Field(default=8, ge=1, le=100)
    recent_period: str = "2015 onward through the search date"


class SearchConfiguration(ContractModel):
    pubmed_query: str = Field(min_length=1)
    pubmed_result_limit: int = Field(default=8, ge=1, le=100)
    pubmed_timeout_seconds: int = Field(default=20, ge=1, le=120)
    synthetic_result_limit: int = Field(default=8, ge=1, le=100)
    recent_period: str = "2015 onward through the search date"


class ApprovalRecord(ContractModel):
    run_id: str = Field(min_length=1)
    review_version_id: str = Field(
        min_length=1,
        validation_alias=AliasChoices(
            "review_version_id",
            "approved_version_id",
        ),
    )
    payload_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    recipient: str | None = None
    subject: str | None = None
    decision: Literal["approved", "rejected", "change_requested"]
    reviewer: str | None = Field(default=None, max_length=200)
    decided_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    comments: str | None = None

    @property
    def approved_version_id(self) -> str:
        """Backward-compatible name for the version reviewed by the human."""
        return self.review_version_id


class HumanReviewPayload(ContractModel):
    run_id: str = Field(min_length=1)
    version_id: str = Field(min_length=1)
    payload_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    recipient: str | None = Field(default=None, max_length=254)
    subject: str = Field(min_length=1, max_length=200)
    body: str = ""
    summary: str = Field(min_length=1)
    evidence: list[EvidenceRow]
    synthetic_summary: str = ""
    live_summary: str = ""
    limitations: list[str] = Field(default_factory=list)
    search_date: datetime | None = None
    recent_period: str | None = None
    critic_status: Literal["approved"] = "approved"
    warnings: list[str] = Field(default_factory=list)
    available_decisions: list[
        Literal["approve", "reject", "request_changes"]
    ] = Field(default_factory=lambda: ["approve", "reject", "request_changes"])
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class HumanReviewDecisionRequest(ContractModel):
    version_id: str = Field(min_length=1)
    payload_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: Literal["approve", "reject", "request_changes"]
    reviewer: str | None = Field(default=None, max_length=200)
    comments: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_change_request_comments(self) -> "HumanReviewDecisionRequest":
        if self.decision == "request_changes" and not (self.comments or "").strip():
            raise ValueError("Requesting changes requires specific comments")
        if self.reviewer is not None:
            self.reviewer = self.reviewer.strip() or None
        if self.comments is not None:
            self.comments = self.comments.strip() or None
        return self


class HumanReviewUpdate(ContractModel):
    recipient: str | None = Field(default=None, max_length=254)
    subject: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def require_review_update(self) -> "HumanReviewUpdate":
        if not self.model_fields_set.intersection({"recipient", "subject"}):
            raise ValueError("At least one review field must be provided")
        if "recipient" in self.model_fields_set:
            self.recipient = _validate_optional_email(self.recipient)
        if "subject" in self.model_fields_set and self.subject is not None:
            self.subject = self.subject.strip() or None
        return self


class DeliveryRecord(ContractModel):
    model_config = ConfigDict(validate_assignment=True)

    run_id: str = Field(min_length=1)
    approved_version_id: str = Field(min_length=1)
    payload_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    delivery_key: str = Field(pattern=r"^[a-f0-9]{64}$")
    delivery_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1)
    attempt: int = Field(default=1, ge=1)
    status: Literal[
        "not_requested",
        "approved_pending_send",
        "sent",
        "failed",
        "uncertain",
    ]
    recipient: str | None = None
    subject: str | None = None
    message_id: str | None = None
    error: str | None = None
    sent_at: datetime | None = None

    @model_validator(mode="after")
    def validate_delivery_outcome(self) -> "DeliveryRecord":
        if self.status == "sent" and (not self.message_id or self.sent_at is None):
            raise ValueError("A sent delivery must include its message ID and sent time")
        if self.status in {"failed", "uncertain"} and not self.error:
            raise ValueError("A failed or uncertain delivery must include an error")
        return self


class AgentExecutionRecord(ContractModel):
    agent_name: str = Field(min_length=1)
    stage: str = Field(min_length=1)
    status: Literal["running", "completed", "failed"]
    input: dict[str, object] = Field(default_factory=dict)
    output: dict[str, object] = Field(default_factory=dict)
    error: str | None = None
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    duration_ms: float | None = Field(default=None, ge=0)


class WorkflowRun(ContractModel):
    run_id: str = Field(default_factory=lambda: str(uuid4()))
    request: ResearchRequest
    scope: DemonstrationScope = Field(default_factory=DemonstrationScope)
    search_date: datetime = Field(default_factory=lambda: datetime.now(UTC))
    search_query: str = ""
    search_configuration: SearchConfiguration | None = None
    trace_id: str | None = None
    retrieval: SearchRetrievalResult | None = None
    records: list[RetrievedRecord] = Field(default_factory=list)
    eligibility: EligibilityResult = Field(default_factory=EligibilityResult)
    draft: SynthesisDraft | None = None
    critic: CriticReview | None = None
    review_payload: HumanReviewPayload | None = None
    approval_records: list[ApprovalRecord] = Field(default_factory=list)
    delivery_records: list[DeliveryRecord] = Field(default_factory=list)
    agent_executions: list[AgentExecutionRecord] = Field(default_factory=list)
    revision_count: int = Field(default=0, ge=0)
    status: Literal[
        "created",
        "retrieval_complete",
        "draft_ready",
        "approved_for_human_review",
        "human_approved",
        "rejected",
        "changes_requested",
        "revision_required",
        "delivery_uncertain",
        "completed",
        "failed",
    ] = "created"
    warnings: list[str] = Field(default_factory=list)


class ChatRequest(ContractModel):
    question: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def normalize_question(self) -> "ChatRequest":
        question = " ".join(self.question.split())
        if not question:
            raise ValueError("Question must not be empty")
        if any(ord(character) < 32 for character in question):
            raise ValueError("Question contains unsupported control characters")
        self.question = question
        return self


class ChatCitation(ContractModel):
    record_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    citation: str = Field(min_length=1)
    source_type: Literal["live", "synthetic"] = "synthetic"
    publication_year: int | None = None
    excerpt: str = Field(min_length=1)
    url: str | None = None


class ChatResponse(ContractModel):
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    citations: list[ChatCitation] = Field(default_factory=list)
    records_searched: int = Field(default=0, ge=0)


__all__ = [
    "AgentExecutionRecord",
    "ApprovalRecord",
    "ChatCitation",
    "ChatRequest",
    "ChatResponse",
    "CriticReview",
    "DemonstrationScope",
    "DeliveryRecord",
    "EligibilityDecision",
    "EligibilityResult",
    "EvidenceRow",
    "HumanReviewDecisionRequest",
    "HumanReviewPayload",
    "HumanReviewUpdate",
    "ResearchRequest",
    "RetrievedRecord",
    "RetrievalSourceStatus",
    "SearchConfiguration",
    "SearchRetrievalResult",
    "SynthesisDraft",
    "WorkflowRun",
]
