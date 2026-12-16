import pytest
from pydantic import ValidationError

from backend.models import (
    ApprovalRecord,
    CriticReview,
    DeliveryRecord,
    EligibilityDecision,
    EvidenceRow,
    HumanReviewDecisionRequest,
    HumanReviewUpdate,
    ResearchRequest,
    RetrievedRecord,
    SynthesisDraft,
)


def test_research_request_accepts_search_scope_alias_and_normalizes_values() -> None:
    request = ResearchRequest(
        question="  metformin outcomes\nin adults ",
        recipient="  reviewer@example.org ",
        subject="  Screening results ",
        search_scope="  randomized trials  ",
    )

    assert request.question == "metformin outcomes in adults"
    assert request.recipient == "reviewer@example.org"
    assert request.subject == "Screening results"
    assert request.requested_search_scope == "randomized trials"
    assert request.model_dump()["requested_search_scope"] == "randomized trials"


def test_retrieved_record_keeps_source_and_publication_metadata_serializable() -> None:
    record = RetrievedRecord(
        source_type="live",
        source_id="PMID:12345",
        title="Trial title",
        publication_year=2022,
        publication_date="2022",
        source_text="Trial abstract",
        url="https://pubmed.ncbi.nlm.nih.gov/12345/",
        metadata={"study_type": "randomized"},
    )

    serialized = record.model_dump(mode="json")

    assert serialized["source_type"] == "live"
    assert serialized["publication_date"] == "2022"
    assert serialized["metadata"]["study_type"] == "randomized"


def test_eligibility_decision_serializes_canonical_contract_fields() -> None:
    decision = EligibilityDecision(
        record_id="SYN001",
        decision="needs_review",
        reason="Sample size rule",
        supporting_quote="The abstract does not report enrollment.",
        missing_detail="Total sample size",
    )

    serialized = decision.model_dump()

    assert serialized["status"] == "needs_review"
    assert serialized["applied_rule"] == "Sample size rule"
    assert decision.decision == "needs_review"
    assert decision.reason == "Sample size rule"


def test_eligibility_review_requires_missing_detail() -> None:
    with pytest.raises(ValidationError, match="must identify the missing detail"):
        EligibilityDecision(
            record_id="SYN001",
            status="needs_review",
            applied_rule="Sample size is unclear",
            supporting_quote="The abstract does not report enrollment.",
        )


def test_critic_review_records_status_and_requires_actionable_feedback() -> None:
    review = CriticReview(
        approved=False,
        unsupported_claims=["Claim A is not supported."],
        corrections=["Remove the causal wording."],
        revision_instructions=["Replace the causal sentence with a cited result."],
    )

    assert review.status == "revision_required"
    assert review.model_dump()["unsupported_claims"] == [
        "Claim A is not supported."
    ]

    with pytest.raises(ValidationError, match="exact revision instructions"):
        CriticReview(approved=False, issues=["The evidence is unsupported."])
    with pytest.raises(ValidationError, match="cannot contain unresolved issues"):
        CriticReview(approved=True, issues=["An issue remains."])
    with pytest.raises(ValidationError, match="at most 8 items"):
        CriticReview(
            approved=False,
            revision_instructions=[f"Correction {index}" for index in range(9)],
        )


def test_approval_delivery_and_synthesis_contracts_serialize() -> None:
    evidence = EvidenceRow(
        record_id="SYN001",
        source_type="synthetic",
        citation="[SYN001]",
        study_design="Randomized trial",
        population="Adults with type 2 diabetes",
        intervention="Metformin",
        comparator="Placebo",
        outcome="Cardiovascular events",
        sample_size=120,
        findings="The abstract reports events in both groups.",
    )
    draft = SynthesisDraft(
        summary="Synthetic evidence: [SYN001] reports the findings.",
        synthetic_summary="[SYN001] reports the findings.",
        evidence=[evidence],
    )
    approval = ApprovalRecord(
        run_id="run-1",
        approved_version_id="version-1",
        payload_hash="a" * 64,
        decision="approved",
    )
    delivery = DeliveryRecord(
        run_id="run-1",
        approved_version_id="version-1",
        payload_hash="a" * 64,
        delivery_key="b" * 64,
        status="approved_pending_send",
        recipient="reviewer@example.org",
    )

    assert draft.model_dump(mode="json")["evidence"][0]["source_type"] == "synthetic"
    assert draft.model_dump(mode="json")["synthetic_evidence"][0]["record_id"] == "SYN001"
    assert approval.model_dump(mode="json")["decision"] == "approved"
    assert approval.approved_version_id == "version-1"
    assert delivery.model_dump(mode="json")["status"] == "approved_pending_send"


def test_human_review_decisions_require_specific_change_comments() -> None:
    with pytest.raises(ValidationError, match="requires specific comments"):
        HumanReviewDecisionRequest(
            version_id="review-1",
            payload_hash="a" * 64,
            decision="request_changes",
        )

    update = HumanReviewUpdate(recipient=None)
    assert update.model_fields_set == {"recipient"}

    with pytest.raises(ValidationError, match="At least one review field"):
        HumanReviewUpdate()
