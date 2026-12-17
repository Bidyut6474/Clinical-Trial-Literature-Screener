import base64
import hashlib
import json
from _thread import LockType
from collections.abc import Callable
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path
from threading import Lock
from typing import Protocol, cast

from google.auth.exceptions import GoogleAuthError
from googleapiclient.errors import HttpError
from httplib2 import HttpLib2Error

from backend.config import Settings, get_settings
from backend.models import DeliveryRecord, HumanReviewPayload, WorkflowRun
from backend.tools.approval import (
    ReviewStateError,
    render_review_email_body,
    verify_approved_review_for_delivery,
)


GMAIL_SEND_SCOPES = ("https://www.googleapis.com/auth/gmail.send",)
_DELIVERY_LOCKS_GUARD: LockType = Lock()
_DELIVERY_LOCKS: dict[str, LockType] = {}


class GmailConfigurationError(RuntimeError):
    """Raised when local Gmail OAuth files or permissions are not ready."""


class GmailDeliveryRequest(Protocol):
    def execute(self) -> dict[str, object]: ...


class GmailMessagesResource(Protocol):
    def send(
        self,
        *,
        userId: str,
        body: dict[str, str],
    ) -> GmailDeliveryRequest: ...


class GmailUsersResource(Protocol):
    def messages(self) -> GmailMessagesResource: ...


class GmailService(Protocol):
    def users(self) -> GmailUsersResource: ...


def _save_credentials(credentials: object, token_path: Path) -> None:
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_json = getattr(credentials, "to_json")()
    token_path.write_text(token_json, encoding="utf-8")


def _load_credentials(
    settings: Settings,
    *,
    interactive: bool,
) -> object:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    credentials_path = settings.gmail_credentials_path
    token_path = settings.gmail_token_path
    if not credentials_path.is_file():
        raise GmailConfigurationError(
            "Gmail OAuth client credentials are missing. Set "
            "GMAIL_CREDENTIALS_PATH to your downloaded OAuth client JSON."
        )

    if token_path.is_file():
        credentials = Credentials.from_authorized_user_file(
            str(token_path),
            scopes=list(GMAIL_SEND_SCOPES),
        )
    elif interactive:
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(
            str(credentials_path),
            scopes=list(GMAIL_SEND_SCOPES),
        )
        credentials = flow.run_local_server(port=0)
    else:
        raise GmailConfigurationError(
            "Gmail OAuth token is missing. Run "
            "`python -m backend.cli --gmail-auth` to authorize Gmail sending."
        )

    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
        _save_credentials(credentials, token_path)
    elif not credentials.valid and interactive:
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(
            str(credentials_path),
            scopes=list(GMAIL_SEND_SCOPES),
        )
        credentials = flow.run_local_server(port=0)
        _save_credentials(credentials, token_path)
    elif not credentials.valid:
        raise GmailConfigurationError(
            "Gmail OAuth token is invalid or expired. Reauthorize with "
            "`python -m backend.cli --gmail-auth`."
        )

    granted_scopes = set(credentials.scopes or ())
    if granted_scopes != set(GMAIL_SEND_SCOPES):
        raise GmailConfigurationError(
            "The Gmail OAuth token must grant only the gmail.send scope. "
            "Remove the old token and authorize again."
        )

    if interactive or not token_path.is_file():
        _save_credentials(credentials, token_path)
    return credentials


def authorize_gmail() -> None:
    """Run the local OAuth consent flow and save a send-only token."""
    settings = get_settings()
    _load_credentials(settings, interactive=True)


def _build_gmail_service() -> GmailService:
    from googleapiclient.discovery import build

    credentials = _load_credentials(get_settings(), interactive=False)
    return cast(
        GmailService,
        build("gmail", "v1", credentials=credentials, cache_discovery=False),
    )


def _delivery_key(run: WorkflowRun, review: HumanReviewPayload) -> str:
    key_material = json.dumps(
        {
            "run_id": run.run_id,
            "review_version_id": review.version_id,
            "payload_hash": review.payload_hash,
            "recipient": review.recipient,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(key_material.encode("utf-8")).hexdigest()


def _delivery_lock(delivery_key: str) -> LockType:
    with _DELIVERY_LOCKS_GUARD:
        lock = _DELIVERY_LOCKS.get(delivery_key)
        if lock is None:
            lock = Lock()
            _DELIVERY_LOCKS[delivery_key] = lock
        return lock


def _render_email(review: HumanReviewPayload) -> EmailMessage:
    if not review.recipient:
        raise ReviewStateError(
            "A recipient must be set and approved before Gmail delivery"
        )
    message = EmailMessage()
    message["To"] = review.recipient
    message["Subject"] = review.subject
    body = review.body or render_review_email_body(
        summary=review.summary,
        evidence=review.evidence,
        synthetic_summary=review.synthetic_summary,
        live_summary=review.live_summary,
        limitations=review.limitations,
        search_date=review.search_date,
        recent_period=review.recent_period,
        critic_status=review.critic_status,
        warnings=review.warnings,
    )
    message.set_content(body)
    return message


def _mark_outcome(
    run: WorkflowRun,
    delivery: DeliveryRecord,
    *,
    status: str,
    error: str | None = None,
    message_id: str | None = None,
) -> DeliveryRecord:
    delivery.error = error
    delivery.message_id = message_id
    if status == "sent":
        delivery.sent_at = datetime.now(UTC)
    delivery.status = status
    if status == "sent":
        run.status = "completed"
    elif status == "uncertain":
        run.status = "delivery_uncertain"
    return delivery


class GmailDeliveryTool:
    def __init__(
        self,
        *,
        service_factory: Callable[[], GmailService] | None = None,
    ) -> None:
        self._service_factory = service_factory or _build_gmail_service

    def send(self, run: WorkflowRun) -> DeliveryRecord:
        review = verify_approved_review_for_delivery(run)
        expected_version_id = review.version_id
        expected_payload_hash = review.payload_hash
        delivery_key = _delivery_key(run, review)
        with _delivery_lock(delivery_key):
            return self._send_locked(
                run,
                expected_version_id,
                expected_payload_hash,
                delivery_key,
            )

    def _send_locked(
        self,
        run: WorkflowRun,
        expected_version_id: str,
        expected_payload_hash: str,
        delivery_key: str,
    ) -> DeliveryRecord:
        review = verify_approved_review_for_delivery(run)
        if (
            review.version_id != expected_version_id
            or review.payload_hash != expected_payload_hash
        ):
            raise ReviewStateError("The approved review payload changed before sending")
        previous_attempts = [
            delivery
            for delivery in run.delivery_records
            if delivery.delivery_key == delivery_key
        ]
        for delivery in reversed(previous_attempts):
            if delivery.status in {"sent", "uncertain", "approved_pending_send"}:
                return delivery

        delivery = DeliveryRecord(
            run_id=run.run_id,
            approved_version_id=review.version_id,
            payload_hash=review.payload_hash,
            delivery_key=delivery_key,
            attempt=len(previous_attempts) + 1,
            status="approved_pending_send",
            recipient=review.recipient,
            subject=review.subject,
        )
        run.delivery_records.append(delivery)

        try:
            raw_message = base64.urlsafe_b64encode(
                _render_email(review).as_bytes()
            ).decode("ascii")
        except (TypeError, ValueError):
            return _mark_outcome(
                run,
                delivery,
                status="failed",
                error="The approved email content could not be formatted; no message was sent.",
            )

        try:
            service = self._service_factory()
        except (GmailConfigurationError, GoogleAuthError, OSError, ValueError) as error:
            return _mark_outcome(
                run,
                delivery,
                status="failed",
                error=(
                    str(error)
                    if isinstance(error, GmailConfigurationError)
                    else f"Gmail setup failed ({type(error).__name__}); no message was sent."
                ),
            )

        try:
            response = (
                service.users()
                .messages()
                .send(userId="me", body={"raw": raw_message})
                .execute()
            )
        except HttpError as error:
            status_code = int(error.resp.status)
            outcome = (
                "uncertain"
                if status_code == 408 or status_code >= 500
                else "failed"
            )
            message = (
                f"Gmail API returned HTTP {status_code}; "
                f"delivery is {outcome}."
            )
            return _mark_outcome(
                run,
                delivery,
                status=outcome,
                error=message,
            )
        except (HttpLib2Error, OSError, TimeoutError) as error:
            return _mark_outcome(
                run,
                delivery,
                status="uncertain",
                error=(
                    "Gmail transport failed after submission "
                    f"({type(error).__name__}); do not resend automatically."
                ),
            )

        message_id = response.get("id")
        if not isinstance(message_id, str) or not message_id.strip():
            return _mark_outcome(
                run,
                delivery,
                status="uncertain",
                error=(
                    "Gmail returned no message ID after submission; "
                    "delivery outcome is uncertain."
                ),
            )
        return _mark_outcome(
            run,
            delivery,
            status="sent",
            message_id=message_id,
        )
