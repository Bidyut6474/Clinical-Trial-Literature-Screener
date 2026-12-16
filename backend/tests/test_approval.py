import pytest

from backend.models import (
    CriticReview,
    EvidenceRow,
    HumanReviewDecisionRequest,
    HumanReviewUpdate,
    ResearchRequest,
    SynthesisDraft,
    WorkflowRun,
)
from backend.tools.approval import (
    StaleReviewVersionError,
    create_review_payload,
    record_review_decision,
    update_review_details,
)


def _reviewable_run() -> WorkflowRun:
    return WorkflowRun(
        request=ResearchRequest(
            question="metformin cardiovascular outcomes",
            recipient="reviewer@example.org",
        ),
        draft=SynthesisDraft(
            summary="[SYN001] reports the outcomes.",
            synthetic_summary="[SYN001] reports the outcomes.",
            evidence=[
                EvidenceRow(
                    record_id="SYN001",
                    source_type="synthetic",
                    citation="[SYN001](https://example.test/SYN001)",
                    study_design="Randomized trial",
                    population="Adults with type 2 diabetes",
                    intervention="Metformin",
                    comparator="Placebo",
                    outcome="Cardiovascular events",
                    sample_size=120,
                    findings="The study reported events.",
                )
            ],
        ),
        critic=CriticReview(approved=True),
        status="approved_for_human_review",
        warnings=["Synthetic and live evidence are shown separately."],
    )


def test_review_payload_captures_version_hash_and_exact_display_fields() -> None:
    run = _reviewable_run()

    payload = create_review_payload(run)

    assert payload.run_id == run.run_id
    assert payload.version_id
    assert len(payload.payload_hash) == 64
    assert payload.recipient == "reviewer@example.org"
    assert payload.subject.startswith("Clinical literature review:")
    assert payload.summary == run.draft.summary
    assert payload.evidence[0].citation == run.draft.evidence[0].citation
    assert payload.evidence[0].url is None
    assert payload.critic_status == "approved"
    assert payload.warnings == run.warnings
    assert payload.available_decisions == ["approve", "reject", "request_changes"]


def test_approval_is_bound_to_the_exact_payload_and_records_decision() -> None:
    run = _reviewable_run()
    payload = create_review_payload(run)
    decision = HumanReviewDecisionRequest(
        version_id=payload.version_id,
        payload_hash=payload.payload_hash,
        decision="approve",
    )

    record = record_review_decision(run, decision)

    assert run.status == "human_approved"
    assert record.decision == "approved"
    assert record.review_version_id == payload.version_id
    assert record.payload_hash == payload.payload_hash
    assert record.recipient == payload.recipient
    assert run.approval_records == [record]


def test_changed_content_invalidates_the_displayed_review_version() -> None:
    run = _reviewable_run()
    payload = create_review_payload(run)
    run.draft = run.draft.model_copy(
        update={"summary": "[SYN001] now has different content."}
    )

    with pytest.raises(StaleReviewVersionError, match="content changed"):
        record_review_decision(
            run,
            HumanReviewDecisionRequest(
                version_id=payload.version_id,
                payload_hash=payload.payload_hash,
                decision="approve",
            ),
        )


def test_recipient_change_creates_a_new_version_and_invalidates_old_approval() -> None:
    run = _reviewable_run()
    old_payload = create_review_payload(run)
    record_review_decision(
        run,
        HumanReviewDecisionRequest(
            version_id=old_payload.version_id,
            payload_hash=old_payload.payload_hash,
            decision="approve",
        ),
    )

    updated_payload = update_review_details(
        run,
        HumanReviewUpdate(recipient="new-reviewer@example.org"),
    )

    assert run.status == "approved_for_human_review"
    assert updated_payload.recipient == "new-reviewer@example.org"
    assert updated_payload.version_id != old_payload.version_id
    assert updated_payload.payload_hash != old_payload.payload_hash
    assert len(run.approval_records) == 1
    with pytest.raises(StaleReviewVersionError, match="does not match"):
        record_review_decision(
            run,
            HumanReviewDecisionRequest(
                version_id=old_payload.version_id,
                payload_hash=old_payload.payload_hash,
                decision="approve",
            ),
        )


def test_rejection_is_recorded_and_marks_run_rejected() -> None:
    run = _reviewable_run()
    payload = create_review_payload(run)

    record = record_review_decision(
        run,
        HumanReviewDecisionRequest(
            version_id=payload.version_id,
            payload_hash=payload.payload_hash,
            decision="reject",
            comments="The evidence is not adequate.",
        ),
    )

    assert record.decision == "rejected"
    assert run.status == "rejected"
