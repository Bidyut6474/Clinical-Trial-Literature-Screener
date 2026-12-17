from collections.abc import Sequence
from pathlib import Path
import sqlite3
from threading import RLock
from typing import Any, Protocol, cast
from uuid import NAMESPACE_URL, uuid5

import httpx
from pydantic import ValidationError
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import (
    ApiException,
    ResponseHandlingException,
    UnexpectedResponse,
)
from requests import RequestException

from backend.agents.schemas import RetrievedRecord
from backend.config import get_settings
from backend.retrieval.dataset import load_synthetic_records
from backend.retrieval.errors import RetrievalError


_COLLECTION_NAME = "synthetic_clinical_abstracts"


class TextEncoder(Protocol):
    def get_sentence_embedding_dimension(self) -> int | None: ...

    def encode(
        self,
        sentences: list[str],
        *,
        normalize_embeddings: bool,
        convert_to_numpy: bool,
    ) -> Any: ...


class QdrantRAGRetriever:
    def __init__(
        self,
        *,
        dataset_path: Path | None = None,
        index_path: Path | None = None,
        embedding_model: str | None = None,
        top_k: int | None = None,
        client: QdrantClient | None = None,
        encoder: TextEncoder | None = None,
    ) -> None:
        settings = get_settings()
        self._dataset_path = dataset_path or settings.rag_dataset_path
        self._index_path = index_path or settings.rag_index_path
        self._embedding_model = embedding_model or settings.rag_embedding_model
        self._top_k = top_k if top_k is not None else settings.rag_top_k
        if not 1 <= self._top_k <= 100:
            raise ValueError("top_k must be between 1 and 100")

        self._client = client
        self._owns_client = client is None
        self._encoder = encoder
        self._indexed = False
        self._lock = RLock()

    @property
    def collection_name(self) -> str:
        return _COLLECTION_NAME

    @property
    def top_k(self) -> int:
        return self._top_k

    def __call__(self, question: str) -> list[RetrievedRecord]:
        return self.search(question)

    def close(self) -> None:
        with self._lock:
            if self._owns_client and self._client is not None:
                self._client.close()
                self._client = None

    def indexed_record_count(self) -> int:
        with self._lock:
            client = self._get_client()
            if not client.collection_exists(_COLLECTION_NAME):
                return 0
            return client.count(
                collection_name=_COLLECTION_NAME,
                exact=True,
            ).count

    def clear_index(self) -> None:
        with self._lock:
            client = self._get_client()
            if client.collection_exists(_COLLECTION_NAME):
                client.delete_collection(_COLLECTION_NAME)
            self._indexed = False

    def search(self, question: str) -> list[RetrievedRecord]:
        normalized_question = question.strip()
        if not normalized_question:
            raise ValueError("Research question must not be empty")

        with self._lock:
            try:
                self._ensure_index()
                query_vector = self._encode([normalized_question])[0]
                result = self._get_client().query_points(
                    collection_name=_COLLECTION_NAME,
                    query=query_vector,
                    limit=self._top_k,
                    with_payload=True,
                )
                return [
                    RetrievedRecord.model_validate(point.payload)
                    for point in result.points
                    if point.payload is not None
                ]
            except (
                ApiException,
                ResponseHandlingException,
                UnexpectedResponse,
                httpx.HTTPError,
                OSError,
                RequestException,
                RuntimeError,
                sqlite3.Error,
                ValidationError,
            ) as error:
                raise RetrievalError(type(error).__name__) from error

    def index_records(
        self,
        records: Sequence[RetrievedRecord],
        *,
        replace: bool = False,
    ) -> int:
        record_list = [RetrievedRecord.model_validate(record) for record in records]
        if not record_list:
            raise ValueError("Cannot index an empty synthetic dataset")
        if any(record.source_type != "synthetic" for record in record_list):
            raise ValueError("Only synthetic records can be uploaded to the RAG collection")

        record_ids = [record.source_id for record in record_list]
        if len(record_ids) != len(set(record_ids)):
            raise ValueError("Synthetic records must have unique source IDs")

        with self._lock:
            self._write_index(record_list, replace=replace)
        return len(record_list)

    def _ensure_index(self) -> None:
        if self._indexed:
            return

        client = self._get_client()
        if client.collection_exists(_COLLECTION_NAME):
            stored_count = client.count(
                collection_name=_COLLECTION_NAME,
                exact=True,
            ).count
            if stored_count:
                self._indexed = True
                return

        records = load_synthetic_records(self._dataset_path)
        if not records:
            raise ValueError("Synthetic dataset contains no records")
        self.index_records(records)

    def _write_index(
        self,
        records: Sequence[RetrievedRecord],
        *,
        replace: bool,
    ) -> None:
        encoder = self._get_encoder()
        vector_size = encoder.get_sentence_embedding_dimension()
        if vector_size is None or vector_size < 1:
            raise RuntimeError("Embedding model did not report a valid vector size")

        vectors = self._encode(
            [f"{record.title}\n{record.source_text}" for record in records]
        )
        client = self._get_client()
        collection_exists = client.collection_exists(_COLLECTION_NAME)
        if replace and collection_exists:
            client.delete_collection(_COLLECTION_NAME)
            collection_exists = False

        if not collection_exists:
            client.create_collection(
                collection_name=_COLLECTION_NAME,
                vectors_config=models.VectorParams(
                    size=vector_size,
                    distance=models.Distance.COSINE,
                ),
            )

        points = [
            models.PointStruct(
                id=str(uuid5(NAMESPACE_URL, f"litscope:{record.source_id}")),
                vector=vector,
                payload=record.model_dump(mode="json"),
            )
            for record, vector in zip(records, vectors, strict=True)
        ]
        client.upsert(
            collection_name=_COLLECTION_NAME,
            points=points,
            wait=True,
        )
        self._indexed = True

    def _encode(self, sentences: list[str]) -> list[list[float]]:
        vectors = self._get_encoder().encode(
            sentences,
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
        return [[float(value) for value in vector] for vector in vectors]

    def _get_client(self) -> QdrantClient:
        with self._lock:
            if self._client is None:
                self._index_path.mkdir(parents=True, exist_ok=True)
                self._client = QdrantClient(path=str(self._index_path))
            return self._client

    def _get_encoder(self) -> TextEncoder:
        if self._encoder is None:
            from sentence_transformers import SentenceTransformer

            self._encoder = cast(
                TextEncoder,
                SentenceTransformer(self._embedding_model),
            )
        return self._encoder
