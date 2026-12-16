from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from backend.retrieval.dataset import load_synthetic_records
from backend.retrieval.errors import RetrievalError
from backend.retrieval.rag import QdrantRAGRetriever


class FakeEncoder:
    def get_sentence_embedding_dimension(self) -> int:
        return 2

    def encode(
        self,
        sentences: list[str],
        *,
        normalize_embeddings: bool,
        convert_to_numpy: bool,
    ) -> list[list[float]]:
        _ = normalize_embeddings, convert_to_numpy
        return [
            [1.0, float("cardiovascular" in sentence.lower())]
            for sentence in sentences
        ]


def test_dataset_loader_preserves_all_synthetic_records() -> None:
    dataset_path = (
        Path(__file__).resolve().parents[1]
        / "data"
        / "synthetic_clinical_abstracts.json"
    )

    records = load_synthetic_records(dataset_path)

    assert len(records) == 8
    assert {record.source_type for record in records} == {"synthetic"}
    assert {record.source_id for record in records} == {
        f"SYN{number:03}"
        for number in range(1, 9)
    }


def test_qdrant_rag_retriever_indexes_and_returns_source_records(
    tmp_path: Path,
) -> None:
    index_path = tmp_path / "qdrant"
    retriever = QdrantRAGRetriever(
        dataset_path=(
            Path(__file__).resolve().parents[1]
            / "data"
            / "synthetic_clinical_abstracts.json"
        ),
        index_path=index_path,
        top_k=3,
        encoder=FakeEncoder(),
    )

    try:
        records = retriever.search("metformin cardiovascular outcomes")
    finally:
        retriever.close()

    assert len(records) == 3
    assert all(record.source_type == "synthetic" for record in records)
    assert all(record.source_text for record in records)

    client = QdrantClient(path=str(index_path))
    try:
        point_count = client.count(
            collection_name="synthetic_clinical_abstracts",
            exact=True,
        )
    finally:
        client.close()
    assert point_count.count == 8


def test_qdrant_rag_retriever_rejects_empty_question() -> None:
    retriever = QdrantRAGRetriever(encoder=FakeEncoder())

    with pytest.raises(ValueError, match="must not be empty"):
        retriever.search(" ")


def test_qdrant_rag_retriever_wraps_storage_failures_for_source_reporting(
    monkeypatch,
) -> None:
    retriever = QdrantRAGRetriever(encoder=FakeEncoder())

    def fail_index() -> None:
        raise RuntimeError("local index unavailable")

    monkeypatch.setattr(retriever, "_ensure_index", fail_index)

    with pytest.raises(RetrievalError, match="RuntimeError"):
        retriever.search("metformin outcomes")
