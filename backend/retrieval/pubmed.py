import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import UTC, datetime

import httpx

from backend.agents.schemas import RetrievedRecord
from backend.config import get_settings
from backend.models import DemonstrationScope
from backend.retrieval.errors import RetrievalError


def build_pubmed_query(
    scope: DemonstrationScope,
    *,
    search_date: datetime | None = None,
) -> str:
    outcome_term = scope.outcome.replace(" outcomes", "")
    through_year = (
        scope.publication_year_maximum
        if scope.publication_year_maximum is not None
        else (search_date or datetime.now(UTC)).year
    )
    return (
        f"({scope.intervention}[Title/Abstract]) "
        f"AND ({outcome_term}[Title/Abstract]) "
        "AND (randomized controlled trial[Publication Type]) "
        f"AND ({scope.publication_year_minimum}:{through_year}[pdat])"
    )


class PubMedRetriever:
    BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
    MAX_RETRIES = 5

    def __init__(
        self,
        *,
        email: str | None = None,
        api_key: str | None = None,
        timeout_seconds: int | None = None,
        max_results: int | None = None,
        max_retries: int = 2,
        scope: DemonstrationScope | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        settings = get_settings()
        self.scope = scope or DemonstrationScope()
        resolved_max_results = (
            max_results
            if max_results is not None
            else self.scope.result_limit
        )
        if not 1 <= resolved_max_results <= 100:
            raise ValueError("PubMed max_results must be between 1 and 100")
        if not 0 <= max_retries <= self.MAX_RETRIES:
            raise ValueError(
                f"PubMed max_retries must be between 0 and {self.MAX_RETRIES}"
            )
        self.email = email if email is not None else settings.pubmed_email
        self.api_key = api_key if api_key is not None else settings.pubmed_api_key.get_secret_value()
        self.timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else settings.pubmed_timeout_seconds
        )
        if not 1 <= self.timeout_seconds <= 120:
            raise ValueError("PubMed timeout_seconds must be between 1 and 120")
        self.max_results = resolved_max_results
        self.max_retries = max_retries
        self.last_retry_count = 0
        self._client = client
        self._owns_client = client is None

    def __call__(self, question: str) -> list[RetrievedRecord]:
        return self.search(question)

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()

    def search(self, question: str) -> list[RetrievedRecord]:
        normalized_question = question.strip()
        if not normalized_question:
            raise ValueError("Research question must not be empty")

        search_date = datetime.now(UTC)
        term = build_pubmed_query(self.scope, search_date=search_date)
        params = {
            "db": "pubmed",
            "term": term,
            "retmode": "json",
            "retmax": str(self.max_results),
        }
        if self.email:
            params["email"] = self.email
        if self.api_key:
            params["api_key"] = self.api_key

        try:
            search_payload = self._get_json("esearch.fcgi", params)
        except httpx.HTTPError as error:
            raise RetrievalError(self._error_type(error)) from error
        except json.JSONDecodeError as error:
            raise RetrievalError("InvalidJSONResponse") from error

        search_result = search_payload.get("esearchresult")
        if not isinstance(search_result, dict):
            raise RetrievalError("InvalidESearchResponse")
        raw_pmids = search_result.get("idlist", [])
        if not isinstance(raw_pmids, list) or not all(
            isinstance(pmid, str) and pmid for pmid in raw_pmids
        ):
            raise RetrievalError("InvalidESearchResponse")
        pmids = list(dict.fromkeys(raw_pmids))[: self.max_results]
        if not pmids:
            return []

        fetch_params = {
            "db": "pubmed",
            "id": ",".join(pmids),
            "rettype": "abstract",
            "retmode": "xml",
        }
        if self.email:
            fetch_params["email"] = self.email
        if self.api_key:
            fetch_params["api_key"] = self.api_key
        try:
            response = self._get_xml("efetch.fcgi", fetch_params)
            return self._parse_articles(response, search_date, term)
        except httpx.HTTPError as error:
            raise RetrievalError(self._error_type(error)) from error
        except ET.ParseError as error:
            raise RetrievalError("InvalidEFetchXML") from error

    def _get_json(self, endpoint: str, params: dict[str, str]) -> dict[str, object]:
        response = self._request(endpoint, params)
        payload = response.json()
        if not isinstance(payload, dict):
            raise RetrievalError("InvalidJSONResponse")
        return payload

    def _get_xml(self, endpoint: str, params: dict[str, str]) -> bytes:
        return self._request(endpoint, params).content

    def _request(self, endpoint: str, params: dict[str, str]) -> httpx.Response:
        client = self._get_client()
        url = f"{self.BASE_URL}/{endpoint}"
        for attempt in range(self.max_retries + 1):
            try:
                response = client.get(
                    url,
                    params=params,
                    timeout=self.timeout_seconds,
                )
            except httpx.TransportError:
                if attempt >= self.max_retries:
                    raise
                self.last_retry_count += 1
                time.sleep(0.25 * (2**attempt))
                continue

            if response.status_code in (408, 425, 429, 500, 502, 503, 504):
                if attempt >= self.max_retries:
                    response.raise_for_status()
                self.last_retry_count += 1
                time.sleep(0.25 * (2**attempt))
                continue
            response.raise_for_status()
            return response
        raise RuntimeError("PubMed request exhausted retry attempts")

    @staticmethod
    def _error_type(error: httpx.HTTPError) -> str:
        if isinstance(error, httpx.HTTPStatusError):
            return f"HTTPStatus{error.response.status_code}"
        return type(error).__name__

    def _get_client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client()
        return self._client

    def _parse_articles(
        self,
        xml_data: bytes,
        search_date: datetime,
        search_query: str,
    ) -> list[RetrievedRecord]:
        root = ET.fromstring(xml_data)
        records: list[RetrievedRecord] = []
        seen_pmids: set[str] = set()
        for article in root.findall(".//PubmedArticle"):
            pmid = article.findtext("./MedlineCitation/PMID")
            if not pmid or pmid in seen_pmids:
                continue
            seen_pmids.add(pmid)

            title = (
                article.findtext("./MedlineCitation/Article/ArticleTitle")
                or f"PubMed article PMID:{pmid}"
            )
            abstract_parts = [
                " ".join(text.itertext())
                for text in article.findall(
                    "./MedlineCitation/Article/Abstract/AbstractText"
                )
            ]
            abstract = " ".join(part.strip() for part in abstract_parts if part.strip())
            source_text = abstract or title

            publication_date_node = article.find(
                "./MedlineCitation/Article/Journal/JournalIssue/PubDate/Year"
            )
            pub_date = article.find(
                "./MedlineCitation/Article/Journal/JournalIssue/PubDate"
            )
            year_text = (
                publication_date_node.text
                if publication_date_node is not None
                else None
            )
            medline_date = (
                pub_date.findtext("MedlineDate") if pub_date is not None else None
            )
            if year_text is None and medline_date:
                match = re.search(r"\b(?:19|20)\d{2}\b", medline_date)
                year_text = match.group(0) if match else None
            publication_year = (
                int(year_text)
                if year_text and year_text.isdigit()
                else None
            )
            month = pub_date.findtext("Month") if pub_date is not None else None
            day = pub_date.findtext("Day") if pub_date is not None else None
            publication_date = (
                "-".join(part for part in (year_text, month, day) if part)
                if year_text
                else medline_date
            )
            records.append(
                RetrievedRecord(
                    source_type="live",
                    source_id=f"PMID:{pmid}",
                    title=title,
                    source_text=source_text,
                    publication_year=publication_year,
                    publication_date=publication_date,
                    url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                    metadata={
                        "pmid": pmid,
                        "search_date": search_date.isoformat(),
                        "recent_period": (
                            f"{self.scope.publication_year_minimum} onward through "
                            f"{search_date.date().isoformat()}"
                        ),
                        "search_query": search_query,
                    },
                )
            )
        return records
