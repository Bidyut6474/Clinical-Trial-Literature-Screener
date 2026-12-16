from datetime import UTC, datetime
import json
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import MagicMock

import pytest
from groq import Groq

from backend.agents.critic_agent import CriticAgent
from backend.agents.eligibility_agent import EligibilityAgent
from backend.agents.search_retrieval_agent import SearchRetrievalAgent
from backend.agents.schemas import EligibilityResult, RetrievedRecord
from backend.agents.summarizer_agent import SummarizerAgent
from backend.models import DemonstrationScope, EvidenceRow, SynthesisDraft
from backend.retrieval.dataset import load_synthetic_records
from backend.retrieval.errors import RetrievalError


def _groq_client_with_json(response: dict[str, object]) -> Groq:
    client = MagicMock()
    client.chat.completions.create.return_value = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=json.dumps(response))
            )
        ]
    )
    return cast(Groq, client)


def _record(source_type: str, source_id: str) -> RetrievedRecord:
    return RetrievedRecord(
        source_type=source_type,
        source_id=source_id,
        title=f"Record {source_id}",
        source_text=f"Evidence for {source_id}",
    )


def _included_synthetic_record() -> RetrievedRecord:
    return RetrievedRecord(
        source_type="synthetic",
        source_id="SYN001",
        title="Metformin and cardiovascular events in adults with type 2 diabetes",
        publication_year=2019,
        source_text=(
            "This synthetic randomized, placebo-controlled trial enrolled 240 "
            "adults aged 40 to 75 years with type 2 diabetes. Participants were "
            "randomized to metformin (120 participants) or placebo (120 "
            "participants) in addition to usual care. The primary outcome was a "
            "composite of cardiovascular death, myocardial infarction and stroke "
            "at 18 months. The composite outcome occurred in 12 participants "
            "receiving metformin and 20 receiving placebo. No confidence interval "
            "or p value is reported in this abstract."
        ),
    )


def test_search_agent_combines_sources_and_removes_duplicate_ids() -> None:
    agent = SearchRetrievalAgent(
        live_search=lambda _: [_record("live", "PMID1"), _record("live", "PMID1")],
        synthetic_search=lambda _: [_record("synthetic", "SYN001")],
    )

    records = agent.run("  metformin outcomes  ")

    assert [(record.source_type, record.source_id) for record in records] == [
        ("live", "PMID1"),
        ("synthetic", "SYN001"),
    ]

    result = agent.retrieve("metformin outcomes")
    assert [source.status for source in result.source_statuses] == [
        "completed",
        "completed",
    ]


def test_search_agent_marks_empty_and_failed_sources_and_keeps_available_records() -> None:
    agent = SearchRetrievalAgent(
        live_search=lambda _: (_ for _ in ()).throw(
            RetrievalError("HTTPStatus503")
        ),
        synthetic_search=lambda _: [_record("synthetic", "SYN001")],
    )

    result = agent.retrieve("metformin outcomes")

    assert [(record.source_type, record.source_id) for record in result.records] == [
        ("synthetic", "SYN001")
    ]
    assert [(source.status, source.error_type) for source in result.source_statuses] == [
        ("failed", "HTTPStatus503"),
        ("completed", None),
    ]


def test_search_agent_distinguishes_empty_sources() -> None:
    result = SearchRetrievalAgent(
        live_search=lambda _: [],
        synthetic_search=lambda _: [],
    ).retrieve("metformin outcomes")

    assert [source.status for source in result.source_statuses] == ["empty", "empty"]


def test_search_agent_enforces_source_limit_and_marks_possible_truncation() -> None:
    agent = SearchRetrievalAgent(
        live_search=lambda _: [
            _record("live", "PMID1"),
            _record("live", "PMID2"),
            _record("live", "PMID3"),
        ],
        synthetic_search=lambda _: [],
        live_result_limit=2,
    )

    result = agent.retrieve("metformin outcomes")

    assert [record.source_id for record in result.records] == ["PMID1", "PMID2"]
    assert result.source_statuses[0].limit_reached is True


def test_search_agent_rejects_records_from_wrong_source() -> None:
    agent = SearchRetrievalAgent(
        live_search=lambda _: [_record("synthetic", "SYN001")],
        synthetic_search=lambda _: [],
    )

    with pytest.raises(ValueError, match="live retrieval returned a synthetic record"):
        agent.run("metformin outcomes")


def test_search_agent_rejects_empty_question() -> None:
    agent = SearchRetrievalAgent(
        live_search=lambda _: [],
        synthetic_search=lambda _: [],
    )

    with pytest.raises(ValueError, match="must not be empty"):
        agent.run("  ")


def test_eligibility_agent_classifies_all_synthetic_fixture_records() -> None:
    dataset_path = (
        Path(__file__).resolve().parents[1]
        / "data"
        / "synthetic_clinical_abstracts.json"
    )
    records = load_synthetic_records(dataset_path)

    result = EligibilityAgent().run(records)
    decisions = {decision.record_id: decision for decision in result.decisions}

    assert len(decisions) == 8
    assert {
        record_id: decisions[record_id].status for record_id in decisions
    } == {
        "SYN001": "include",
        "SYN002": "include",
        "SYN003": "needs_review",
        "SYN004": "exclude",
        "SYN005": "exclude",
        "SYN006": "exclude",
        "SYN007": "exclude",
        "SYN008": "include",
    }
    assert decisions["SYN003"].missing_detail == "total sample size"
    assert "does not state how many participants" in decisions[
        "SYN003"
    ].supporting_quote
    assert "publication year" in decisions["SYN004"].applied_rule.lower()
    assert "animal" in decisions["SYN005"].applied_rule.lower()
    assert "greater than 50" in decisions["SYN006"].applied_rule
    assert "non-randomized" in decisions["SYN007"].applied_rule.lower()
    for decision in result.decisions:
        record = next(item for item in records if item.source_id == decision.record_id)
        assert decision.supporting_quote in record.source_text


def test_eligibility_agent_is_deterministic_for_same_records() -> None:
    record = RetrievedRecord(
        source_type="live",
        source_id="PMID:1",
        title="Trial of metformin",
        publication_year=2021,
        source_text=(
            "This randomized trial enrolled 100 adults with type 2 diabetes. "
            "Participants received metformin. The primary outcome was stroke."
        ),
    )
    agent = EligibilityAgent()

    first = agent.run([record]).model_dump(mode="json")
    second = agent.run([record]).model_dump(mode="json")

    assert first == second
    assert first["decisions"][0]["status"] == "include"


@pytest.mark.parametrize(
    ("source_text", "publication_year", "expected_status", "expected_missing"),
    [
        (
            "A randomized study enrolled adults. Participants received metformin.",
            2020,
            "needs_review",
            "type 2 diabetes population, cardiovascular outcome, total sample size",
        ),
        (
            "A randomized study enrolled 100 adults with type 1 diabetes. "
            "Participants received metformin and the outcome was stroke.",
            2020,
            "exclude",
            None,
        ),
        (
            "A randomized study enrolled 80 adults with type 2 diabetes. "
            "Participants received metformin and the outcome was stroke.",
            None,
            "needs_review",
            "publication year",
        ),
    ],
)
def test_eligibility_agent_does_not_infer_missing_required_facts(
    source_text: str,
    publication_year: int | None,
    expected_status: str,
    expected_missing: str | None,
) -> None:
    record = RetrievedRecord(
        source_type="live",
        source_id="PMID:edge",
        title="Clinical study",
        publication_year=publication_year,
        source_text=source_text,
    )

    decision = EligibilityAgent().run([record]).decisions[0]

    assert decision.status == expected_status
    if expected_missing is not None:
        assert decision.missing_detail == expected_missing


def test_eligibility_agent_uses_requested_demonstration_scope() -> None:
    record = RetrievedRecord(
        source_type="live",
        source_id="PMID:custom",
        title="A randomized trial of treatment X",
        publication_year=2022,
        source_text=(
            "This randomized trial enrolled 120 adults with type 2 diabetes. "
            "Participants received treatment X. The primary outcome was stroke."
        ),
    )

    decision = EligibilityAgent().run(
        [record],
        DemonstrationScope(intervention="treatment X"),
    ).decisions[0]

    assert decision.status == "include"


def test_eligibility_agent_does_not_treat_per_arm_count_as_total_sample_size() -> None:
    record = RetrievedRecord(
        source_type="live",
        source_id="PMID:per-arm",
        title="Randomized study",
        publication_year=2022,
        source_text=(
            "This randomized trial enrolled adults with type 2 diabetes. "
            "Thirty adults were randomized to each arm, metformin or placebo. "
            "The primary outcome was stroke."
        ),
    )

    decision = EligibilityAgent().run([record]).decisions[0]

    assert decision.status == "needs_review"
    assert "total sample size" in (decision.missing_detail or "")


def test_summarizer_only_sends_included_records_to_groq() -> None:
    included = _included_synthetic_record()
    excluded = _record("live", "PMID1")
    client = _groq_client_with_json(
        {
            "summary": (
                "Synthetic evidence: [SYN001] reports 12/120 metformin events "
                "and 20/120 placebo events."
            ),
            "synthetic_summary": (
                "[SYN001] reports 12/120 metformin events and 20/120 placebo events."
            ),
            "evidence": [
                {
                    "record_id": "SYN001",
                    "source_type": "synthetic",
                    "citation": "[SYN001]",
                    "publication_year": 2019,
                    "study_design": "Randomized trial",
                    "population": "Adults with type 2 diabetes",
                    "intervention": "Metformin",
                    "comparator": "Placebo",
                    "outcome": "Cardiovascular events",
                    "sample_size": 240,
                    "findings": (
                        "The composite outcome occurred in 12 participants "
                        "receiving metformin and 20 receiving placebo."
                    ),
                }
            ],
            "limitations": [],
        }
    )
    agent = SummarizerAgent(client=client, model="test-model")
    eligibility = EligibilityResult(
        decisions=[
            {
                "record_id": "SYN001",
                "decision": "include",
                "reason": "Eligible.",
                "supporting_quote": "Evidence for SYN001",
            },
            {
                "record_id": "PMID1",
                "decision": "exclude",
                "reason": "Out of scope.",
                "supporting_quote": "Evidence for PMID1",
            },
        ]
    )

    draft = agent.run([included, excluded], eligibility)

    assert [row.record_id for row in draft.evidence] == ["SYN001"]
    row = draft.evidence[0]
    assert row.publication_year == 2019
    assert row.eligibility_decision == "include"
    assert row.screening_reason == "Eligible."
    assert [item.record_id for item in draft.synthetic_evidence] == ["SYN001"]
    assert draft.live_evidence == []
    assert any("confidence interval" in note.lower() for note in draft.limitations)
    assert any("p-value" in note.lower() for note in draft.limitations)
    sent_payload = client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
    assert "PMID1" not in sent_payload


def test_summarizer_includes_expected_fixture_findings_and_no_other_records() -> None:
    dataset_path = (
        Path(__file__).resolve().parents[1]
        / "data"
        / "synthetic_clinical_abstracts.json"
    )
    records = load_synthetic_records(dataset_path)
    eligibility = EligibilityAgent().run(records)
    included = {
        "SYN001": (2019, 240, "12/120 metformin and 20/120 placebo"),
        "SYN002": (2022, 320, "24/160 metformin and 16/160 placebo"),
        "SYN008": (2020, 160, "6/80 metformin and 7/80 placebo"),
    }
    summary = (
        "Synthetic evidence: [SYN001] reports 12/120 metformin events and "
        "20/120 placebo events. [SYN002] reports 24/160 and 16/160 events. "
        "[SYN008] reports 6/80 and 7/80 events. Confidence intervals and "
        "p-values were not reported [SYN001], [SYN002], and [SYN008]."
    )
    evidence = []
    for record_id, (year, sample_size, finding) in included.items():
        evidence.append(
            {
                "record_id": record_id,
                "source_type": "synthetic",
                "citation": f"[{record_id}]",
                "publication_year": year,
                "study_design": "Randomized trial",
                "population": "Adults with type 2 diabetes",
                "intervention": "Metformin",
                "comparator": "Placebo",
                "outcome": "Cardiovascular events",
                "sample_size": sample_size,
                "findings": {
                    "SYN001": (
                        "The composite outcome occurred in 12 participants "
                        "receiving metformin and 20 receiving placebo."
                    ),
                    "SYN002": (
                        "Events occurred in 24 of 160 participants assigned "
                        "metformin and 16 of 160 assigned placebo."
                    ),
                    "SYN008": (
                        "Six events occurred with metformin and seven with placebo."
                    ),
                }[record_id],
            }
        )
    client = _groq_client_with_json(
        {
            "summary": summary,
            "synthetic_summary": summary,
            "evidence": evidence,
            "limitations": [],
        }
    )

    draft = SummarizerAgent(client=client, model="test-model").run(
        records,
        eligibility,
    )

    assert {row.record_id for row in draft.evidence} == set(included)
    assert all(row.eligibility_decision == "include" for row in draft.evidence)
    assert "confidence interval" in " ".join(draft.limitations).lower()
    assert "p-value" in " ".join(draft.limitations).lower()
    payload = client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
    assert all(record_id in payload for record_id in included)
    assert all(f"SYN{number:03}" not in payload for number in (3, 4, 5, 6, 7))


def test_summarizer_rejects_unsupported_sample_size_and_event_count() -> None:
    record = _included_synthetic_record()
    eligibility = EligibilityAgent().run([record])
    client = _groq_client_with_json(
        {
            "summary": "Synthetic evidence: [SYN001] reports 99 events.",
            "synthetic_summary": "[SYN001] reports 99 events.",
            "evidence": [
                {
                    "record_id": "SYN001",
                    "source_type": "synthetic",
                    "citation": "[SYN001]",
                    "study_design": "Randomized trial",
                    "population": "Adults with type 2 diabetes",
                    "intervention": "Metformin",
                    "comparator": "Placebo",
                    "outcome": "Cardiovascular events",
                    "sample_size": 999,
                    "findings": (
                        "The composite outcome occurred in 12 participants "
                        "receiving metformin and 20 receiving placebo."
                    ),
                }
            ],
        }
    )

    with pytest.raises(ValueError, match="sample size.*not supported"):
        SummarizerAgent(client=client, model="test-model").run(
            [record],
            eligibility,
        )


def test_summarizer_requires_verbatim_evidence_findings() -> None:
    record = _included_synthetic_record()
    response = {
        "summary": "[SYN001] reported 12 events with metformin and 20 with placebo.",
        "synthetic_summary": (
            "[SYN001] reported 12 events with metformin and 20 with placebo."
        ),
        "evidence": [
            {
                "record_id": "SYN001",
                "source_type": "synthetic",
                "citation": "[SYN001]",
                "study_design": "Randomized trial",
                "population": "Adults with type 2 diabetes",
                "intervention": "Metformin",
                "comparator": "Placebo",
                "outcome": "Cardiovascular events",
                "sample_size": 240,
                "findings": "Metformin had fewer events than placebo.",
            }
        ],
    }

    with pytest.raises(ValueError, match="must quote the source text"):
        SummarizerAgent(
            client=_groq_client_with_json(response),
            model="test-model",
        ).run([record], EligibilityAgent().run([record]))


def test_summarizer_rejects_uncited_summary_claims() -> None:
    record = _included_synthetic_record()
    response = {
        "summary": "[SYN001] reported the outcome. The effect was significant.",
        "synthetic_summary": "[SYN001] reported the outcome.",
        "evidence": [
            {
                "record_id": "SYN001",
                "source_type": "synthetic",
                "citation": "[SYN001]",
                "study_design": "Randomized trial",
                "population": "Adults with type 2 diabetes",
                "intervention": "Metformin",
                "comparator": "Placebo",
                "outcome": "Cardiovascular events",
                "sample_size": 240,
                "findings": (
                    "The composite outcome occurred in 12 participants "
                    "receiving metformin and 20 receiving placebo."
                ),
            }
        ],
    }

    with pytest.raises(ValueError, match="Each substantive synthesis sentence"):
        SummarizerAgent(
            client=_groq_client_with_json(response),
            model="test-model",
        ).run([record], EligibilityAgent().run([record]))


def test_summarizer_separates_live_and_synthetic_evidence_and_dates_search() -> None:
    search_date = datetime(2026, 12, 16, tzinfo=UTC)
    recent_period = "2015 onward through 2026-12-16"
    record = RetrievedRecord(
        source_type="live",
        source_id="PMID:42",
        title="Metformin and cardiovascular outcomes",
        publication_year=2022,
        publication_date="2022",
        url="https://pubmed.ncbi.nlm.nih.gov/42/",
        source_text=(
            "This randomized trial enrolled 100 adults with type 2 diabetes. "
            "Participants were randomized to metformin or placebo. The primary "
            "outcome was stroke during follow-up."
        ),
        metadata={
            "pmid": "42",
            "search_date": search_date.isoformat(),
            "recent_period": recent_period,
        },
    )
    eligibility = EligibilityResult(
        decisions=[
            {
                "record_id": record.source_id,
                "status": "include",
                "applied_rule": "All required criteria are reported.",
                "supporting_quote": "This randomized trial enrolled 100 adults with type 2 diabetes.",
            }
        ]
    )
    response = {
        "summary": (
            f"Live evidence: [PMID:42] reports a randomized trial. "
            f"Search date: 2026-12-16; recent window: {recent_period} [PMID:42]."
        ),
        "live_summary": (
            f"[PMID:42] reports a randomized trial. Search date: 2026-12-16; "
            f"recent window: {recent_period} [PMID:42]."
        ),
        "evidence": [
            {
                "record_id": "PMID:42",
                "source_type": "live",
                "citation": "[PMID:42](https://pubmed.ncbi.nlm.nih.gov/42/)",
                "publication_year": 2022,
                "publication_date": "2022",
                "url": "https://pubmed.ncbi.nlm.nih.gov/42/",
                "study_design": "Randomized trial",
                "population": "Adults with type 2 diabetes",
                "intervention": "Metformin",
                "comparator": "Placebo",
                "outcome": "Stroke",
                "sample_size": 100,
                "findings": "The primary outcome was stroke during follow-up.",
            }
        ],
        "limitations": [],
        "search_date": search_date.isoformat(),
        "recent_period": recent_period,
    }

    draft = SummarizerAgent(
        client=_groq_client_with_json(response),
        model="test-model",
    ).run([record], eligibility)

    assert draft.synthetic_evidence == []
    assert [row.record_id for row in draft.live_evidence] == ["PMID:42"]
    assert draft.evidence[0].publication_date == "2022"
    assert draft.evidence[0].url == record.url
    assert draft.evidence[0].screening_reason == "All required criteria are reported."
    assert draft.search_date == search_date
    assert draft.recent_period == recent_period
    assert "2026-12-16" in draft.live_summary
    assert recent_period in draft.live_summary


def test_summarizer_reports_no_included_studies_without_calling_groq() -> None:
    record = _record("synthetic", "SYN001")
    client = _groq_client_with_json({})
    eligibility = EligibilityResult(
        decisions=[
            {
                "record_id": "SYN001",
                "status": "exclude",
                "applied_rule": "Not eligible",
                "supporting_quote": "Evidence for SYN001",
            }
        ]
    )

    draft = SummarizerAgent(client=client, model="test-model").run(
        [record],
        eligibility,
    )

    assert draft.summary == "No studies met all of the stated eligibility criteria."
    assert draft.evidence == []
    client.chat.completions.create.assert_not_called()


def test_critic_returns_bounded_revision_feedback() -> None:
    record = _included_synthetic_record()
    draft = SummarizerAgent(client=_groq_client_with_json(
        {
            "summary": "Synthetic evidence: [SYN001] reports the outcomes.",
            "synthetic_summary": "[SYN001] reports the outcomes.",
            "evidence": [
                {
                    "record_id": "SYN001",
                    "source_type": "synthetic",
                    "citation": "[SYN001]",
                    "publication_year": 2019,
                    "study_design": "Randomized trial",
                    "population": "Adults",
                    "intervention": "Metformin",
                    "comparator": "Placebo",
                    "outcome": "Cardiovascular events",
                    "sample_size": 240,
                    "findings": (
                        "The composite outcome occurred in 12 participants "
                        "receiving metformin and 20 receiving placebo."
                    ),
                }
            ],
            "limitations": [],
        }
    ), model="test-model").run(
        [record],
        EligibilityResult(
            decisions=[
                {
                    "record_id": "SYN001",
                    "decision": "include",
                    "reason": "Eligible.",
                    "supporting_quote": "Evidence for SYN001",
                }
            ]
        ),
    )
    critic = CriticAgent(
        client=_groq_client_with_json(
            {
                "approved": False,
                "issues": ["The finding needs a direct citation."],
                "revision_instructions": ["Add the source ID to the finding."],
            }
        ),
        model="test-model",
    )

    review = critic.run(draft, [record])

    assert not review.approved
    assert review.revision_instructions == ["Add the source ID to the finding."]


def test_critic_sees_screened_records_and_blocks_excluded_evidence() -> None:
    included = _included_synthetic_record()
    excluded = RetrievedRecord(
        source_type="synthetic",
        source_id="SYN004",
        title="Excluded record",
        source_text="This excluded record must not support the synthesis.",
    )
    eligibility = EligibilityResult(
        decisions=[
            {
                "record_id": "SYN001",
                "status": "include",
                "applied_rule": "Eligible.",
                "supporting_quote": "Adults with type 2 diabetes.",
            },
            {
                "record_id": "SYN004",
                "status": "exclude",
                "applied_rule": "Outside the publication window.",
                "supporting_quote": "Publication year 2014.",
            },
        ]
    )
    draft = SummarizerAgent(
        client=_groq_client_with_json(
            {
                "summary": "[SYN001] reports cardiovascular outcomes.",
                "synthetic_summary": "[SYN001] reports cardiovascular outcomes.",
                "evidence": [
                    {
                        "record_id": "SYN001",
                        "source_type": "synthetic",
                        "citation": "[SYN001]",
                        "study_design": "Randomized trial",
                        "population": "Adults with type 2 diabetes",
                        "intervention": "Metformin",
                        "comparator": "Placebo",
                        "outcome": "Cardiovascular events",
                        "sample_size": 240,
                        "findings": (
                            "The composite outcome occurred in 12 participants "
                            "receiving metformin and 20 receiving placebo."
                        ),
                    }
                ],
            }
        ),
        model="test-model",
    ).run(
        [included],
        EligibilityResult(
            decisions=[
                {
                    "record_id": "SYN001",
                    "status": "include",
                    "applied_rule": "Eligible.",
                    "supporting_quote": "Adults with type 2 diabetes.",
                }
            ]
        ),
    )
    draft = draft.model_copy(
        update={"summary": f"{draft.summary} [SYN004] supports the conclusion."}
    )
    client = _groq_client_with_json({"approved": True})

    review = CriticAgent(client=client, model="test-model").run(
        draft,
        [included],
        screened_records=[included, excluded],
        eligibility=eligibility,
    )

    assert not review.approved
    assert any("excluded or needs_review" in issue for issue in review.issues)
    assert review.revision_instructions
    payload = json.loads(
        client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
    )
    assert [record["source_id"] for record in payload["included_records"]] == [
        "SYN001"
    ]
    assert {record["source_id"] for record in payload["screened_records"]} == {
        "SYN001",
        "SYN004",
    }
    assert payload["eligibility_decisions"][1]["status"] == "exclude"


def test_critic_blocks_an_unverifiable_total_sample_size() -> None:
    record = _record("synthetic", "SYN099")
    draft = SynthesisDraft(
        summary="[SYN099] reports cardiovascular outcomes.",
        synthetic_summary="[SYN099] reports cardiovascular outcomes.",
        evidence=[
            EvidenceRow(
                record_id="SYN099",
                source_type="synthetic",
                citation="[SYN099]",
                study_design="Randomized trial",
                population="Adults",
                intervention="Metformin",
                comparator="Placebo",
                outcome="Cardiovascular events",
                findings=record.source_text,
            )
        ],
    )

    review = CriticAgent(
        client=_groq_client_with_json({"approved": True}),
        model="test-model",
    ).run(draft, [record])

    assert not review.approved
    assert any("total sample size is not verifiable" in issue for issue in review.issues)
