from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from backend.agents.schemas import RetrievedRecord
from backend.models import (
    DemonstrationScope,
    RetrievalSourceStatus,
    SearchRetrievalResult,
)
from backend.config import get_settings
from backend.retrieval.errors import RetrievalError


Retriever = Callable[[str], Sequence[RetrievedRecord]]


class SearchRetrievalAgent:
    def __init__(
        self,
        *,
        live_search: Retriever,
        synthetic_search: Retriever,
        live_result_limit: int | None = None,
        synthetic_result_limit: int | None = None,
    ) -> None:
        settings = get_settings()
        self._live_result_limit = (
            live_result_limit
            if live_result_limit is not None
            else getattr(
                live_search,
                "max_results",
                DemonstrationScope().result_limit,
            )
        )
        self._synthetic_result_limit = (
            synthetic_result_limit
            if synthetic_result_limit is not None
            else getattr(synthetic_search, "top_k", settings.rag_top_k)
        )
        if not 1 <= self._live_result_limit <= 100:
            raise ValueError("live_result_limit must be between 1 and 100")
        if not 1 <= self._synthetic_result_limit <= 100:
            raise ValueError("synthetic_result_limit must be between 1 and 100")
        self._live_search = live_search
        self._synthetic_search = synthetic_search

    def run(self, question: str) -> list[RetrievedRecord]:
        return self.retrieve(question).records

    def retrieve(self, question: str) -> SearchRetrievalResult:
        normalized_question = question.strip()
        if not normalized_question:
            raise ValueError("Research question must not be empty")

        searched_at = datetime.now(UTC)
        combined: list[RetrievedRecord] = []
        seen: set[tuple[str, str]] = set()
        source_statuses: list[RetrievalSourceStatus] = []
        sources = (
            ("live", self._live_search, self._live_result_limit),
            ("synthetic", self._synthetic_search, self._synthetic_result_limit),
        )
        for expected_source, retrieve, result_limit in sources:
            try:
                retrieved_records = list(retrieve(normalized_question))
            except RetrievalError as error:
                source_statuses.append(
                    RetrievalSourceStatus(
                        source_type=expected_source,
                        status="failed",
                        result_limit=result_limit,
                        error_type=error.error_type,
                    )
                )
                continue

            source_count = 0
            for record in retrieved_records[:result_limit]:
                validated_record = RetrievedRecord.model_validate(record)
                if validated_record.source_type != expected_source:
                    raise ValueError(
                        f"{expected_source} retrieval returned a "
                        f"{validated_record.source_type} record"
                    )

                identity = (
                    validated_record.source_type,
                    validated_record.source_id,
                )
                if identity not in seen:
                    seen.add(identity)
                    combined.append(validated_record)
                    source_count += 1

            source_statuses.append(
                RetrievalSourceStatus(
                    source_type=expected_source,
                    status="completed" if source_count else "empty",
                    result_count=source_count,
                    result_limit=result_limit,
                    limit_reached=len(retrieved_records) >= result_limit,
                )
            )

        return SearchRetrievalResult(
            searched_at=searched_at,
            records=combined,
            source_statuses=source_statuses,
        )
