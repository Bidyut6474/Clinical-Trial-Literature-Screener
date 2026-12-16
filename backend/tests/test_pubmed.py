from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from backend.models import DemonstrationScope
from backend.retrieval.errors import RetrievalError
from backend.retrieval.pubmed import PubMedRetriever, build_pubmed_query


_EFETCH_XML = b"""\
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID>123</PMID>
      <Article>
        <ArticleTitle>Metformin trial title</ArticleTitle>
        <Abstract>
          <AbstractText Label="BACKGROUND">First part.</AbstractText>
          <AbstractText Label="RESULTS">Second part.</AbstractText>
        </Abstract>
        <Journal><JournalIssue><PubDate><Year>2022</Year><Month>Jun</Month></PubDate></JournalIssue></Journal>
      </Article>
    </MedlineCitation>
  </PubmedArticle>
  <PubmedArticle>
    <MedlineCitation>
      <PMID>123</PMID>
      <Article><ArticleTitle>Duplicate result</ArticleTitle></Article>
    </MedlineCitation>
  </PubmedArticle>
</PubmedArticleSet>
"""


def test_pubmed_query_is_bounded_to_scope_and_search_year() -> None:
    query = build_pubmed_query(
        DemonstrationScope(),
        search_date=datetime(2026, 12, 16, tzinfo=UTC),
    )

    assert "(metformin[Title/Abstract])" in query
    assert "(cardiovascular[Title/Abstract])" in query
    assert "randomized controlled trial[Publication Type]" in query
    assert "(2015:2026[pdat])" in query


def test_pubmed_search_fetches_and_deduplicates_live_records() -> None:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("esearch.fcgi"):
            return httpx.Response(
                200,
                json={"esearchresult": {"idlist": ["123", "123"]}},
            )
        return httpx.Response(200, content=_EFETCH_XML)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    retriever = PubMedRetriever(
        client=client,
        scope=DemonstrationScope(result_limit=4),
        max_retries=0,
    )

    records = retriever.search("metformin cardiovascular trials")

    assert len(requests) == 2
    assert len(records) == 1
    record = records[0]
    assert record.source_type == "live"
    assert record.source_id == "PMID:123"
    assert record.title == "Metformin trial title"
    assert record.source_text == "First part. Second part."
    assert record.publication_year == 2022
    assert record.publication_date == "2022-Jun"
    assert record.url == "https://pubmed.ncbi.nlm.nih.gov/123/"
    assert record.metadata["pmid"] == "123"
    assert record.metadata["search_date"]
    assert record.metadata["recent_period"].startswith("2015 onward through ")

    search_params = parse_qs(urlparse(str(requests[0].url)).query)
    fetch_params = parse_qs(urlparse(str(requests[1].url)).query)
    assert search_params["retmax"] == ["4"]
    assert search_params["term"][0].endswith(
        f"(2015:{datetime.now(UTC).year}[pdat])"
    )
    assert fetch_params["id"] == ["123"]


def test_pubmed_handles_empty_esearch_results_distinctly() -> None:
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={"esearchresult": {"idlist": []}},
            )
        )
    )
    retriever = PubMedRetriever(client=client, max_retries=0)

    assert retriever.search("metformin outcomes") == []


def test_pubmed_does_not_send_empty_questions() -> None:
    attempts = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(200, json={"esearchresult": {"idlist": []}})

    retriever = PubMedRetriever(
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(ValueError, match="must not be empty"):
        retriever.search("   ")
    assert attempts == 0


def test_pubmed_retries_transient_transport_failure(monkeypatch) -> None:
    attempts = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ConnectTimeout("temporary timeout")
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr("backend.retrieval.pubmed.time.sleep", lambda _: None)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    retriever = PubMedRetriever(client=client, max_retries=1)

    response = retriever._request("esearch.fcgi", {})

    assert response.status_code == 200
    assert attempts == 2


def test_pubmed_retries_transient_status_with_bounded_attempts(monkeypatch) -> None:
    attempts = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(503 if attempts < 3 else 200)

    monkeypatch.setattr("backend.retrieval.pubmed.time.sleep", lambda _: None)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    retriever = PubMedRetriever(client=client, max_retries=2)

    assert retriever._request("esearch.fcgi", {}).status_code == 200
    assert attempts == 3


def test_pubmed_does_not_retry_permanent_auth_failure(monkeypatch) -> None:
    attempts = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(401)

    monkeypatch.setattr("backend.retrieval.pubmed.time.sleep", lambda _: None)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    retriever = PubMedRetriever(client=client, max_retries=3)

    with pytest.raises(httpx.HTTPStatusError):
        retriever._request("esearch.fcgi", {})
    assert attempts == 1


def test_pubmed_wraps_persistent_failure_without_exposing_request_details() -> None:
    client = httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(503)),
    )
    retriever = PubMedRetriever(
        client=client,
        api_key="sensitive-test-token",
        max_retries=0,
    )

    with pytest.raises(RetrievalError, match="HTTPStatus503") as error:
        retriever.search("metformin outcomes")

    assert "sensitive-test-token" not in str(error.value)
