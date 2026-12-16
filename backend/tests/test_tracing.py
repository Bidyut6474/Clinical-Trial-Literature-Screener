from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import backend.observability.tracing as tracing
from backend.models import SearchConfiguration


def test_screening_span_records_only_run_and_search_configuration(monkeypatch) -> None:
    settings = SimpleNamespace(
        langsmith_tracing=True,
        langsmith_api_key=SimpleNamespace(get_secret_value=lambda: "test-key"),
        langsmith_project="test-project",
    )
    client = MagicMock()
    trace_arguments = {}

    @contextmanager
    def fake_trace(*args, **kwargs):
        trace_arguments["args"] = args
        trace_arguments["kwargs"] = kwargs
        yield SimpleNamespace(id="trace-123")

    monkeypatch.setattr(tracing, "get_settings", lambda: settings)
    monkeypatch.setattr(tracing, "Client", lambda **_: client)
    monkeypatch.setattr(tracing, "trace", fake_trace)

    with tracing.screening_intake_span(
        run_id="run-123",
        search_configuration=SearchConfiguration(
            pubmed_query="safe fixed query",
        ),
    ) as trace_id:
        assert trace_id == "trace-123"

    assert trace_arguments["kwargs"]["inputs"] == {"run_id": "run-123"}
    assert "question" not in str(trace_arguments["kwargs"])
    client.flush.assert_called_once_with()


def test_enabled_tracing_requires_api_key(monkeypatch) -> None:
    settings = SimpleNamespace(
        langsmith_tracing=True,
        langsmith_api_key=SimpleNamespace(get_secret_value=lambda: ""),
        langsmith_project="test-project",
    )
    monkeypatch.setattr(tracing, "get_settings", lambda: settings)

    with pytest.raises(RuntimeError, match="LANGSMITH_API_KEY is not configured"):
        with tracing.screening_intake_span(
            run_id="run-123",
            search_configuration=SearchConfiguration(pubmed_query="fixed query"),
        ):
            pass
