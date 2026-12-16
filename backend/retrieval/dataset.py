from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.agents.schemas import RetrievedRecord


class SyntheticAbstract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_id: str = Field(min_length=1)
    pmid: str | None
    source_type: Literal["synthetic"]
    title: str = Field(min_length=1)
    publication_year: int
    publication_types: list[str]
    abstract: str = Field(min_length=1)


class SyntheticAbstractDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_name: str = Field(min_length=1)
    description: str
    usage: str
    records: list[SyntheticAbstract] = Field(min_length=1)

    @model_validator(mode="after")
    def require_unique_record_ids(self) -> "SyntheticAbstractDataset":
        record_ids = [record.record_id for record in self.records]
        if len(record_ids) != len(set(record_ids)):
            raise ValueError("Synthetic dataset contains duplicate record IDs")
        return self


def load_synthetic_records(dataset_path: Path) -> list[RetrievedRecord]:
    dataset = SyntheticAbstractDataset.model_validate_json(
        dataset_path.read_text(encoding="utf-8")
    )
    return records_from_dataset(dataset)


def records_from_dataset(
    dataset: SyntheticAbstractDataset,
) -> list[RetrievedRecord]:
    return [
        RetrievedRecord(
            source_type="synthetic",
            source_id=record.record_id,
            title=record.title,
            source_text=record.abstract,
            publication_year=record.publication_year,
            metadata={
                "pmid": record.pmid,
                "publication_types": record.publication_types,
            },
        )
        for record in dataset.records
    ]
