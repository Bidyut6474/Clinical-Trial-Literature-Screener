from collections.abc import Sequence

from pydantic import BaseModel, Field

from backend.agents.base import GroqJSONAgent
from backend.models import ChatCitation, RetrievedRecord


class _LLMChatCitation(BaseModel):
    record_id: str = Field(min_length=1)
    excerpt: str = Field(min_length=1)


class _LLMChatOutput(BaseModel):
    answer: str = Field(min_length=1)
    cited_records: list[_LLMChatCitation] = Field(default_factory=list)


_CHAT_SYSTEM_PROMPT = """You are LitScope's clinical evidence assistant.
Answer the user's question strictly using the provided retrieved abstract records.
Do not invent facts, numbers, or citations that are not present in the records.
Cite supporting records inline using their record ID in brackets, for example [SYN001].
If the provided records do not contain enough information to answer, state that clearly.

Return valid JSON with this exact shape:
{
  "answer": "Concise, clear answer grounded in the retrieved records with inline [record_id] citations.",
  "cited_records": [
    {
      "record_id": "SYN001",
      "excerpt": "Short relevant quote or finding from that record's source_text."
    }
  ]
}"""


def _format_citation_label(record: RetrievedRecord) -> str:
    year_suffix = f" ({record.publication_year})" if record.publication_year else ""
    return f"[{record.source_id}] {record.title}{year_suffix}"


def _build_citation(record: RetrievedRecord, excerpt: str | None = None) -> ChatCitation:
    clean_excerpt = (excerpt or "").strip()
    if not clean_excerpt:
        text = record.source_text.strip()
        clean_excerpt = text if len(text) <= 240 else f"{text[:237].rstrip()}..."
    return ChatCitation(
        record_id=record.source_id,
        title=record.title,
        citation=_format_citation_label(record),
        source_type=record.source_type,
        publication_year=record.publication_year,
        excerpt=clean_excerpt,
        url=record.url,
    )


class EvidenceChatAgent(GroqJSONAgent):
    """Generates grounded answers with verified citations from retrieved records."""

    def answer_question(
        self,
        question: str,
        records: Sequence[RetrievedRecord],
    ) -> tuple[str, list[ChatCitation]]:
        if not records:
            return (
                "No matching records were found in the uploaded dataset for your question.",
                [],
            )

        records_by_id = {record.source_id: record for record in records}
        payload = {
            "question": question,
            "records": [
                {
                    "record_id": record.source_id,
                    "title": record.title,
                    "publication_year": record.publication_year,
                    "source_type": record.source_type,
                    "source_text": record.source_text,
                    "url": record.url,
                }
                for record in records
            ],
        }
        result = self._generate(
            system_prompt=_CHAT_SYSTEM_PROMPT,
            payload=payload,
            output_model=_LLMChatOutput,
        )

        citations: list[ChatCitation] = []
        seen_ids: set[str] = set()
        for item in result.cited_records:
            record = records_by_id.get(item.record_id)
            if record is None or item.record_id in seen_ids:
                continue
            seen_ids.add(item.record_id)
            citations.append(_build_citation(record, item.excerpt))

        if not citations:
            citations = [_build_citation(record) for record in records[:3]]

        return result.answer.strip(), citations
