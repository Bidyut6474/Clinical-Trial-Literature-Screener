import re
from time import perf_counter
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from langsmith import Client, trace

from backend.config import get_settings
from backend.models import SearchConfiguration


_SENSITIVE_NAME = re.compile(
    r"(?:^|[_-])(api[_-]?key|token|secret|password|authorization|credential)"
    r"(?:$|[_-])",
    re.IGNORECASE,
)
_CREDENTIAL_TEXT = re.compile(
    r"(bearer\s+[A-Za-z0-9._~-]+|(?:oauth|access|refresh)[_-]?token"
    r"[=:]\s*[^\s,&]+)",
    re.IGNORECASE,
)


def redact_observability(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]"
            if _SENSITIVE_NAME.search(str(key))
            else redact_observability(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_observability(item) for item in value]
    if not isinstance(value, str):
        return value

    text = _CREDENTIAL_TEXT.sub("[REDACTED]", value)
    if "://" not in text:
        return text
    try:
        parts = urlsplit(text)
        host = parts.hostname or ""
        if parts.port:
            host = f"{host}:{parts.port}"
        netloc = host
        if parts.username:
            netloc = "[REDACTED]@" + host
        query = urlencode(
            [
                (key, "[REDACTED]" if _SENSITIVE_NAME.search(key) else item)
                for key, item in parse_qsl(parts.query, keep_blank_values=True)
            ]
        )
        return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))
    except (TypeError, ValueError):
        return "[REDACTED]"


@contextmanager
def workflow_stage_span(
    stage: str,
    *,
    run_id: str,
    metadata: dict[str, object] | None = None,
) -> Iterator[object | None]:
    settings = get_settings()
    if not settings.langsmith_tracing:
        yield None
        return

    api_key = settings.langsmith_api_key.get_secret_value()
    if not api_key:
        raise RuntimeError(
            "LangSmith tracing is enabled but LANGSMITH_API_KEY is not configured"
        )

    client = Client(api_key=api_key)
    started_at = perf_counter()
    try:
        with trace(
            stage,
            run_type="chain",
            inputs={"run_id": run_id, "stage": stage},
            metadata={
                "run_id": run_id,
                "stage": stage,
                **redact_observability(metadata or {}),
            },
            project_name=settings.langsmith_project,
            client=client,
        ) as span:
            try:
                yield span
            except BaseException as error:
                duration_ms = round((perf_counter() - started_at) * 1000, 3)
                if hasattr(span, "end"):
                    span.end(
                        outputs={
                            "status": "failed",
                            "duration_ms": duration_ms,
                            "error_type": type(error).__name__,
                        },
                        error=type(error).__name__,
                    )
                raise
            else:
                duration_ms = round((perf_counter() - started_at) * 1000, 3)
                if hasattr(span, "end"):
                    span.end(
                        outputs={
                            "status": "completed",
                            "duration_ms": duration_ms,
                        }
                    )
    finally:
        client.flush()


@contextmanager
def screening_intake_span(
    *,
    run_id: str,
    search_configuration: SearchConfiguration,
) -> Iterator[str | None]:
    settings = get_settings()
    if not settings.langsmith_tracing:
        yield None
        return

    api_key = settings.langsmith_api_key.get_secret_value()
    if not api_key:
        raise RuntimeError(
            "LangSmith tracing is enabled but LANGSMITH_API_KEY is not configured"
        )

    client = Client(api_key=api_key)
    try:
        with trace(
            "screening_intake",
            run_type="chain",
            inputs={"run_id": run_id},
            extra={
                "metadata": {
                    "search_configuration": search_configuration.model_dump(
                        mode="json"
                    ),
                }
            },
            project_name=settings.langsmith_project,
            client=client,
        ) as span:
            yield str(span.id) if span is not None else None
    finally:
        client.flush()
