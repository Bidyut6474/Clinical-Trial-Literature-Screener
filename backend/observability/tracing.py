from collections.abc import Iterator
from contextlib import contextmanager

from langsmith import Client, trace

from backend.config import get_settings
from backend.models import SearchConfiguration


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
