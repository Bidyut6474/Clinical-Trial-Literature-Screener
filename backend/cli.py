import argparse
import logging
from pydantic import ValidationError

from backend.config import get_settings
from backend.observability.logger import diagnostic


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="litscope",
        description="Clinical literature screening backend.",
    )
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="Validate local configuration without displaying secret values.",
    )
    parser.add_argument(
        "--question",
        help="Create a screening request from this research question.",
    )
    parser.add_argument("--recipient", help="Optional review recipient email.")
    parser.add_argument("--subject", help="Optional email subject.")
    parser.add_argument(
        "--search-scope",
        help="Optional requested search scope.",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Run screening and present the critic-approved draft for human review.",
    )
    parser.add_argument(
        "--decision",
        choices=("approve", "reject", "request_changes"),
        help="Human review decision to apply after displaying the review payload.",
    )
    parser.add_argument(
        "--comments",
        help="Specific changes requested from the Summarizer.",
    )
    parser.add_argument(
        "--send",
        action="store_true",
        help="Send through Gmail after an explicit human approval.",
    )
    parser.add_argument(
        "--gmail-auth",
        action="store_true",
        help="Authorize the configured Gmail account with gmail.send scope.",
    )
    args = parser.parse_args()

    if args.gmail_auth and any(
        (
            args.question,
            args.recipient,
            args.subject,
            args.search_scope,
            args.execute,
            args.decision,
            args.comments,
            args.send,
        )
    ):
        parser.error("--gmail-auth cannot be combined with screening options")
    if args.send and not args.execute:
        parser.error("--send requires --execute")

    try:
        settings = get_settings()
    except ValidationError as error:
        print(f"Configuration is invalid: {error}")
        return 2

    if args.check_config:
        print(
            "Configuration is valid. "
            f"Environment: {settings.app_environment}. "
            f"LLM provider: {settings.llm_provider}. "
            f"LangSmith tracing: {'enabled' if settings.langsmith_tracing else 'disabled'}."
        )
        return 0

    if args.gmail_auth:
        from google.auth.exceptions import GoogleAuthError

        from backend.tools.gmail import GmailConfigurationError, authorize_gmail

        try:
            authorize_gmail()
        except GmailConfigurationError as error:
            print(f"Gmail OAuth setup failed: {error}")
            return 2
        except (GoogleAuthError, OSError, ValueError) as error:
            print(f"Gmail OAuth setup failed ({type(error).__name__}).")
            return 2
        print("Gmail send-only OAuth token saved to the configured token path.")
        return 0

    if args.question is not None:
        from backend.models import HumanReviewDecisionRequest, ResearchRequest
        from backend.orchestrator import (
            WorkflowOrchestrator,
            build_default_orchestrator,
        )

        try:
            request = ResearchRequest(
                question=args.question,
                recipient=args.recipient,
                subject=args.subject,
                requested_search_scope=args.search_scope
                or "metformin cardiovascular outcomes in adults with type 2 diabetes",
            )
        except ValidationError as error:
            print(f"Research request is invalid: {error}")
            return 2

        if args.execute:
            try:
                orchestrator = build_default_orchestrator()
                diagnostic(
                    run_id="pending",
                    stage="cli",
                    event="workflow_start",
                    message="CLI workflow execution started",
                )
                run = orchestrator.run(request)
            except (RuntimeError, ValueError) as error:
                diagnostic(
                    run_id="pending",
                    stage="cli",
                    event="workflow_failed",
                    message=f"{type(error).__name__}: {error}",
                    level=logging.ERROR,
                )
                print(f"Could not execute screening: {error}")
                return 2

            if run.review_payload is not None:
                print("Human review payload (approval does not send an email):")
                print(run.review_payload.model_dump_json(indent=2))
                decision = args.decision
                while decision is None:
                    try:
                        decision = input(
                            "Choose approve, reject, or request_changes: "
                        ).strip().lower()
                    except EOFError:
                        print("Human review cancelled; no decision was recorded.")
                        return 2
                    if decision not in run.review_payload.available_decisions:
                        print("Choose approve, reject, or request_changes.")
                        decision = None

                comments = args.comments
                if decision == "request_changes" and not (comments or "").strip():
                    try:
                        comments = input("Describe the requested changes: ").strip()
                    except EOFError:
                        print("Human review cancelled; no decision was recorded.")
                        return 2
                try:
                    review_decision = HumanReviewDecisionRequest(
                        version_id=run.review_payload.version_id,
                        payload_hash=run.review_payload.payload_hash,
                        decision=decision,
                        comments=comments,
                    )
                    run = orchestrator.submit_human_decision(run, review_decision)
                except (ValidationError, ValueError, RuntimeError) as error:
                    print(f"Could not record human review: {error}")
                    return 2
            if args.send:
                if run.status != "human_approved":
                    print("Not sent: this run does not have a current human approval.")
                    return 2
                run = orchestrator.deliver_approved(run)
            print(run.model_dump_json(indent=2))
            if args.send and (
                not run.delivery_records
                or run.delivery_records[-1].status != "sent"
            ):
                return 2
            return 0

        if args.decision is not None or args.comments is not None:
            parser.error("--decision and --comments require --execute")

        try:
            run = WorkflowOrchestrator.prepare(request)
        except RuntimeError as error:
            print(f"Could not create screening request: {error}")
            return 2

        print(run.model_dump_json(indent=2))
        return 0

    if (
        args.recipient
        or args.subject
        or args.search_scope
        or args.execute
        or args.decision
        or args.comments
        or args.send
        or args.gmail_auth
    ):
        parser.error(
            "--recipient, --subject, --search-scope, --execute, --decision, "
            "--comments, and --send require --question"
        )

    print(
        "LitScope backend setup is ready. "
        "Pass --question to create a screening request."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
