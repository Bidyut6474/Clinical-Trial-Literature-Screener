import base64
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.parser import BytesParser
from types import SimpleNamespace

import pytest
from googleapiclient.errors import HttpError

from backend.models import (
    CriticReview,
    EvidenceRow,
    HumanReviewDecisionRequest,
    ResearchRequest,
    SynthesisDraft,
    WorkflowRun,
)
from backend.tools import gmail as gmail_module
from backend.tools.approval import (
    ReviewStateError,
    create_review_payload,
    record_review_decision,
)
from backend.tools.gmail import GmailDeliveryTool


def _approved_run() -> WorkflowRun:
    run = WorkflowRun(
        request=ResearchRequest(
            question="metformin cardiovascular outcomes",
            recipient="reviewer@example.org",
            subject="Evidence review",
        ),
        draft=SynthesisDraft(
            summary="[SYN001] reported cardiovascular outcomes.",
            synthetic_summary="[SYN001] reported cardiovascular outcomes.",
            limitations=["No p-value was reported [SYN001]."],
            evidence=[
                EvidenceRow(
                    record_id="SYN001",
                    source_type="synthetic",
                    citation="[SYN001](https://example.test/SYN001)",
                    url="https://example.test/SYN001",
                    publication_year=2020,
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
    )
    review = create_review_payload(run)
    record_review_decision(
        run,
        HumanReviewDecisionRequest(
            version_id=review.version_id,
            payload_hash=review.payload_hash,
            decision="approve",
        ),
    )
    return run


class FakeGmailRequest:
    def __init__(self, response: dict[str, object] | Exception) -> None:
        self.response = response

    def execute(self) -> dict[str, object]:
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FakeGmailService:
    def __init__(self, response: dict[str, object] | Exception) -> None:
        self.response = response
        self.send_calls: list[dict[str, object]] = []

    def users(self) -> "FakeGmailService":
        return self

    def messages(self) -> "FakeGmailService":
        return self

    def send(
        self,
        *,
        userId: str,
        body: dict[str, str],
    ) -> FakeGmailRequest:
        self.send_calls.append({"userId": userId, "body": body})
        return FakeGmailRequest(self.response)


def test_gmail_sends_the_approved_payload_once_and_stores_message_id() -> None:
    run = _approved_run()
    service = FakeGmailService({"id": "gmail-message-123"})
    tool = GmailDeliveryTool(service_factory=lambda: service)

    first = tool.send(run)
    repeated = tool.send(run)

    assert first.status == "sent"
    assert first.message_id == "gmail-message-123"
    assert first.sent_at is not None
    assert first.payload_hash == run.review_payload.payload_hash
    assert first.delivery_key
    assert first.attempt == 1
    assert repeated is first
    assert len(service.send_calls) == 1
    raw_message = service.send_calls[0]["body"]["raw"]
    decoded = base64.urlsafe_b64decode(raw_message)
    email = BytesParser(policy=policy.default).parsebytes(decoded)
    email_body = email.get_body(preferencelist=("plain",)).get_content()
    assert email["To"] == "reviewer@example.org"
    assert email["Subject"] == "Evidence review"
    assert "Synthetic evidence" in email_body
    assert "https://example.test/SYN001" in email_body


def test_concurrent_send_requests_share_one_delivery() -> None:
    run = _approved_run()
    service = FakeGmailService({"id": "gmail-message-concurrent"})
    tool = GmailDeliveryTool(service_factory=lambda: service)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: tool.send(run), range(2)))

    assert results[0] is results[1]
    assert results[0].status == "sent"
    assert len(service.send_calls) == 1


def test_gmail_rejects_delivery_without_approval_or_with_changed_content() -> None:
    service = FakeGmailService({"id": "unused"})
    tool = GmailDeliveryTool(service_factory=lambda: service)
    unapproved_run = _approved_run()
    unapproved_run.approval_records.clear()

    with pytest.raises(ReviewStateError, match="No approval exists"):
        tool.send(unapproved_run)

    rejected_run = _approved_run()
    rejected_run.status = "rejected"

    with pytest.raises(ReviewStateError, match="human approval"):
        tool.send(rejected_run)
    assert service.send_calls == []

    stale_run = _approved_run()
    stale_run.draft = stale_run.draft.model_copy(
        update={"summary": "[SYN001] changed after approval."}
    )
    with pytest.raises(ReviewStateError, match="approval"):
        tool.send(stale_run)
    assert service.send_calls == []


def test_uncertain_gmail_result_is_recorded_and_never_resent() -> None:
    run = _approved_run()
    service = FakeGmailService(OSError("token=do-not-log-this"))
    tool = GmailDeliveryTool(service_factory=lambda: service)

    first = tool.send(run)
    repeated = tool.send(run)

    assert first.status == "uncertain"
    assert run.status == "delivery_uncertain"
    assert "do-not-log-this" not in (first.error or "")
    assert "do not resend automatically" in (first.error or "")
    assert repeated is first
    assert len(service.send_calls) == 1


def test_definite_gmail_failure_can_be_retried_but_success_cannot() -> None:
    run = _approved_run()
    definite_failure = HttpError(
        SimpleNamespace(status=400, reason="invalid request"),
        b"private response content",
    )
    service = FakeGmailService(definite_failure)
    tool = GmailDeliveryTool(service_factory=lambda: service)

    failed = tool.send(run)
    service.response = {"id": "gmail-message-after-retry"}
    sent = tool.send(run)
    repeated = tool.send(run)

    assert failed.status == "failed"
    assert sent.status == "sent"
    assert sent.attempt == 2
    assert sent.delivery_key == failed.delivery_key
    assert repeated is sent
    assert len(service.send_calls) == 2


@pytest.mark.parametrize(
    ("status_code", "expected_status"),
    [(400, "failed"), (503, "uncertain")],
)
def test_gmail_http_failures_are_classified_without_response_bodies(
    status_code,
    expected_status,
) -> None:
    run = _approved_run()
    failure = HttpError(
        SimpleNamespace(status=status_code, reason="test failure"),
        b"private response content",
    )
    service = FakeGmailService(failure)

    delivery = GmailDeliveryTool(service_factory=lambda: service).send(run)

    assert delivery.status == expected_status
    assert str(status_code) in (delivery.error or "")
    assert "private response content" not in (delivery.error or "")
    assert run.status == (
        "delivery_uncertain" if expected_status == "uncertain" else "human_approved"
    )


def test_missing_oauth_files_fail_without_attempting_a_gmail_request(
    monkeypatch,
    tmp_path,
) -> None:
    settings = gmail_module.Settings(
        gmail_credentials_path=tmp_path / "missing-client.json",
        gmail_token_path=tmp_path / "missing-token.json",
    )
    monkeypatch.setattr(gmail_module, "get_settings", lambda: settings)
    run = _approved_run()

    delivery = GmailDeliveryTool().send(run)

    assert delivery.status == "failed"
    assert "OAuth client credentials are missing" in (delivery.error or "")
    assert run.status == "human_approved"
    assert delivery.message_id is None
