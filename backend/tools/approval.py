import hashlib
import json
from collections.abc import Sequence
from datetime import datetime
from uuid import uuid4

from backend.models import (
    ApprovalRecord,
    EvidenceRow,
    HumanReviewDecisionRequest,
    HumanReviewPayload,
    HumanReviewUpdate,
    WorkflowRun,
)


class ReviewStateError(ValueError):
    """Raised when a human-review action is invalid for the current run."""


class StaleReviewVersionError(ReviewStateError):
    """Raised when review content changed after the displayed version was made."""


def render_review_email_body(
    *,
    summary: str,
    evidence: Sequence[EvidenceRow],
    synthetic_summary: str = "",
    live_summary: str = "",
    limitations: Sequence[str] = (),
    search_date: datetime | None = None,
    recent_period: str | None = None,
    critic_status: str = "approved",
    warnings: Sequence[str] = (),
) -> str:
    lines = [
        "Clinical literature review",
        "",
        "Summary",
        summary,
        "",
    ]
    for source_type, title, source_summary in (
        ("synthetic", "Synthetic evidence", synthetic_summary),
        ("live", "Live PubMed evidence", live_summary),
    ):
        if source_summary:
            lines.extend((title, source_summary, ""))
        source_rows = [row for row in evidence if row.source_type == source_type]
        if source_rows:
            lines.append(f"{title} - evidence")
            for row in source_rows:
                lines.extend(
                    (
                        f"Record: {row.record_id}",
                        "Publication year: "
                        f"{row.publication_year if row.publication_year is not None else 'Not reported'}",
                        f"Study design: {row.study_design}",
                        f"Population: {row.population}",
                        f"Intervention: {row.intervention}",
                        f"Comparator: {row.comparator or 'Not reported'}",
                        f"Outcome: {row.outcome}",
                        "Sample size: "
                        f"{row.sample_size if row.sample_size is not None else 'Not reported'}",
                        f"Findings: {row.findings}",
                        f"Citation: {row.citation}",
                        f"Source URL: {row.url or 'Not provided'}",
                        "",
                    )
                )
    if limitations:
        lines.extend(("Limitations", *[f"- {item}" for item in limitations], ""))
    if search_date is not None:
        lines.append(f"Search date: {search_date.isoformat()}")
    if recent_period:
        lines.append(f"Recent window: {recent_period}")
    lines.append(f"Critic status: {critic_status}")
    if warnings:
        lines.extend(("Warnings", *[f"- {item}" for item in warnings]))
    return "\n".join(lines)


def _review_content(run: WorkflowRun) -> dict[str, object]:
    if run.draft is None:
        raise ReviewStateError("A synthesis draft is required for human review")
    if run.critic is None or not run.critic.approved:
        raise ReviewStateError("Only a critic-approved draft can be sent for review")

    subject = run.request.subject or (
        f"Clinical literature review: {run.request.question[:172]}"
    )
    body = render_review_email_body(
        summary=run.draft.summary,
        evidence=run.draft.evidence,
        synthetic_summary=run.draft.synthetic_summary,
        live_summary=run.draft.live_summary,
        limitations=run.draft.limitations,
        search_date=run.draft.search_date,
        recent_period=run.draft.recent_period,
        critic_status="approved",
        warnings=run.warnings,
    )
    return {
        "run_id": run.run_id,
        "recipient": run.request.recipient,
        "subject": subject,
        "body": body,
        "summary": run.draft.summary,
        "evidence": [
            row.model_dump(mode="json") for row in run.draft.evidence
        ],
        "synthetic_summary": run.draft.synthetic_summary,
        "live_summary": run.draft.live_summary,
        "limitations": list(run.draft.limitations),
        "search_date": (
            run.draft.search_date.isoformat()
            if run.draft.search_date is not None
            else None
        ),
        "recent_period": run.draft.recent_period,
        "critic_status": "approved",
        "warnings": list(run.warnings),
    }


def _content_hash(content: dict[str, object]) -> str:
    canonical_content = json.dumps(
        content,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical_content.encode("utf-8")).hexdigest()


def create_review_payload(run: WorkflowRun) -> HumanReviewPayload:
    if run.status != "approved_for_human_review":
        raise ReviewStateError("The workflow is not ready for human review")
    content = _review_content(run)
    review_payload = HumanReviewPayload(
        version_id=str(uuid4()),
        payload_hash=_content_hash(content),
        **content,
    )
    run.review_payload = review_payload
    return review_payload


def refresh_review_payload(run: WorkflowRun) -> HumanReviewPayload:
    if run.critic is None or not run.critic.approved:
        raise ReviewStateError("Only a critic-approved draft can be sent for review")
    run.status = "approved_for_human_review"
    return create_review_payload(run)


def update_review_details(
    run: WorkflowRun,
    update: HumanReviewUpdate,
) -> HumanReviewPayload:
    if run.status not in {"approved_for_human_review", "human_approved"}:
        raise ReviewStateError("The workflow has no editable human-review payload")
    request_values = run.request.model_dump()
    request_values.update(update.model_dump(exclude_unset=True))
    run.request = type(run.request).model_validate(request_values)
    return refresh_review_payload(run)


def _validate_current_review(
    run: WorkflowRun,
    decision: HumanReviewDecisionRequest,
) -> HumanReviewPayload:
    review_payload = run.review_payload
    if run.status != "approved_for_human_review" or review_payload is None:
        raise ReviewStateError("The workflow has no pending human review")
    if (
        decision.version_id != review_payload.version_id
        or decision.payload_hash != review_payload.payload_hash
    ):
        raise StaleReviewVersionError(
            "The review version or payload hash does not match the current draft"
        )
    if _content_hash(_review_content(run)) != review_payload.payload_hash:
        raise StaleReviewVersionError(
            "Review content changed; create a new review version before deciding"
        )
    return review_payload


def record_review_decision(
    run: WorkflowRun,
    decision: HumanReviewDecisionRequest,
) -> ApprovalRecord:
    review_payload = _validate_current_review(run, decision)
    stored_decision = {
        "approve": "approved",
        "reject": "rejected",
        "request_changes": "change_requested",
    }[decision.decision]
    approval_record = ApprovalRecord(
        run_id=run.run_id,
        review_version_id=review_payload.version_id,
        payload_hash=review_payload.payload_hash,
        recipient=review_payload.recipient,
        subject=review_payload.subject,
        decision=stored_decision,
        reviewer=decision.reviewer or "human_reviewer",
        comments=decision.comments,
    )
    run.approval_records.append(approval_record)
    run.status = {
        "approve": "human_approved",
        "reject": "rejected",
        "request_changes": "changes_requested",
    }[decision.decision]
    return approval_record


def verify_approved_review_for_delivery(
    run: WorkflowRun,
) -> HumanReviewPayload:
    if run.status not in {"human_approved", "completed", "delivery_uncertain"}:
        raise ReviewStateError("A current human approval is required before delivery")
    review_payload = run.review_payload
    if review_payload is None:
        raise ReviewStateError("The approved review payload is missing")
    if _content_hash(_review_content(run)) != review_payload.payload_hash:
        raise StaleReviewVersionError(
            "The approved content changed; a new human approval is required"
        )
    matching_approval = any(
        approval.decision == "approved"
        and approval.review_version_id == review_payload.version_id
        and approval.payload_hash == review_payload.payload_hash
        and approval.recipient == review_payload.recipient
        and approval.subject == review_payload.subject
        for approval in run.approval_records
    )
    if not matching_approval:
        raise ReviewStateError("No approval exists for the current review version")
    if not review_payload.recipient:
        raise ReviewStateError(
            "A recipient must be set and approved before Gmail delivery"
        )
    return review_payload
