import re
from collections.abc import Sequence

from backend.agents.schemas import (
    EligibilityDecision,
    EligibilityResult,
    RetrievedRecord,
)
from backend.models import DemonstrationScope


_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+")
_SAMPLE_SIZE_PATTERNS = (
    re.compile(
        r"\b(?:enrolled|enrollment|randomized|randomised|recruited|included|"
        r"assigned|sample size(?: of)?|total of)\s+(?:exactly\s+)?"
        r"(?P<count>\d[\d,]*)\s+(?:adult\s+|human\s+)?"
        r"(?:participants|patients|subjects|people|adults)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?P<count>\d[\d,]*)\s+adults?\b[^.!?]{0,100}"
        r"\b(?:were\s+)?randomi[sz]ed\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:n|total\s+sample\s+size)\s*[=:]\s*(?P<count>\d[\d,]*)\b",
        re.IGNORECASE,
    ),
)
_ANIMAL_PATTERN = re.compile(
    r"\b(?:mice|mouse|rats?|rabbits?|dogs?|pigs?|non[- ]human primates?|"
    r"animal(?:s| model| models)?|in vitro|cell lines?)\b|"
    r"\bno human participants\b",
    re.IGNORECASE,
)
_NONRANDOMIZED_PATTERN = re.compile(
    r"\b(?:non[- ]randomi[sz]ed|not randomi[sz]ed|observational|retrospective|"
    r"prospective cohort|case[- ]control|cross[- ]sectional|"
    r"participants were not randomi[sz]ed|treatment as part of routine care|"
    r"clinicians selected treatment)\b",
    re.IGNORECASE,
)
_RANDOMIZED_PATTERN = re.compile(
    r"\b(?:randomi[sz]ed|randomi[sz]ation|random allocation|"
    r"allocated at random)\b",
    re.IGNORECASE,
)
_TYPE_2_DIABETES_PATTERN = re.compile(
    r"\b(?:type\s*2\s+diabet(?:es|ic)|t2d)\b",
    re.IGNORECASE,
)
_ADULT_PATTERN = re.compile(r"\badults?\b", re.IGNORECASE)
_PEDIATRIC_PATTERN = re.compile(
    r"\b(?:children|pediatric|paediatric|adolescen\w*|infant\w*)\b",
    re.IGNORECASE,
)
_TYPE_1_DIABETES_PATTERN = re.compile(
    r"\b(?:type\s*1\s+diabet(?:es|ic)|t1d)\b",
    re.IGNORECASE,
)
_CARDIOVASCULAR_PATTERN = re.compile(
    r"\b(?:cardiovascular|cardiac|myocardial infarction|heart attack|"
    r"stroke|cardiovascular death|heart failure|coronary)\b",
    re.IGNORECASE,
)


def _matching_sentence(text: str, pattern: re.Pattern[str]) -> str | None:
    for sentence in _SENTENCE_BOUNDARY.split(text):
        if pattern.search(sentence):
            return sentence.strip()
    return None


def _first_source_sentence(record: RetrievedRecord) -> str:
    return _SENTENCE_BOUNDARY.split(record.source_text.strip(), maxsplit=1)[0].strip()


def extract_total_sample_size(
    record: RetrievedRecord,
) -> tuple[int | None, str | None]:
    metadata_count = record.metadata.get("sample_size")
    if isinstance(metadata_count, int) and not isinstance(metadata_count, bool):
        return metadata_count, record.source_text

    text = record.source_text
    for pattern in _SAMPLE_SIZE_PATTERNS:
        match = pattern.search(text)
        if match:
            following_text = text[match.end() : match.end() + 120]
            group_phrase = re.search(
                r"\b(?:each arm|per arm|in each group|each group)\b",
                following_text,
                re.IGNORECASE,
            )
            has_separate_count = (
                group_phrase is not None
                and re.search(r"\d", following_text[: group_phrase.start()])
                is not None
            )
            if group_phrase is not None and not has_separate_count:
                continue
            return int(match.group("count").replace(",", "")), match.group(0)
    return None, None


class EligibilityAgent:
    """Apply explicit inclusion rules without relying on probabilistic judgments."""

    def run(
        self,
        records: Sequence[RetrievedRecord],
        scope: DemonstrationScope | None = None,
    ) -> EligibilityResult:
        record_list = [RetrievedRecord.model_validate(record) for record in records]
        if not record_list:
            return EligibilityResult(decisions=[])

        source_ids = [record.source_id for record in record_list]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("Retrieved records must have unique source IDs")

        selected_scope = scope or DemonstrationScope()
        return EligibilityResult(
            decisions=[
                self._evaluate(record, selected_scope) for record in record_list
            ]
        )

    def _evaluate(
        self,
        record: RetrievedRecord,
        scope: DemonstrationScope,
    ) -> EligibilityDecision:
        text = record.source_text

        definite_exclusions: list[tuple[str, str]] = []
        animal_evidence = _matching_sentence(record.source_text, _ANIMAL_PATTERN)
        if animal_evidence:
            definite_exclusions.append(
                ("Human study required; animal or non-human evidence", animal_evidence)
            )

        nonrandomized_evidence = _matching_sentence(
            record.source_text,
            _NONRANDOMIZED_PATTERN,
        )
        if nonrandomized_evidence:
            definite_exclusions.append(
                ("Randomized human study required; study is non-randomized",
                 nonrandomized_evidence)
            )

        year_evidence = self._year_evidence(record)
        if (
            record.publication_year is not None
            and record.publication_year < scope.publication_year_minimum
        ):
            definite_exclusions.append(
                (
                    f"Publication year must be {scope.publication_year_minimum} or later",
                    year_evidence,
                )
            )
        if (
            record.publication_year is not None
            and scope.publication_year_maximum is not None
            and record.publication_year > scope.publication_year_maximum
        ):
            definite_exclusions.append(
                (
                    f"Publication year must be {scope.publication_year_maximum} or earlier",
                    year_evidence,
                )
            )

        sample_size, sample_evidence = extract_total_sample_size(record)
        if (
            sample_size is not None
            and sample_size <= scope.minimum_total_sample_size_exclusive
        ):
            definite_exclusions.append(
                (
                    "Total sample size must be greater than "
                    f"{scope.minimum_total_sample_size_exclusive}",
                    sample_evidence or _first_source_sentence(record),
                )
            )

        if definite_exclusions:
            applied_rule, quote = definite_exclusions[0]
            return EligibilityDecision(
                record_id=record.source_id,
                status="exclude",
                applied_rule=applied_rule,
                supporting_quote=quote,
            )

        missing: list[str] = []
        supporting_quote: str | None = None

        if record.publication_year is None:
            missing.append("publication year")
        else:
            supporting_quote = year_evidence

        if not _RANDOMIZED_PATTERN.search(text):
            missing.append("randomized study design")
        elif supporting_quote is None:
            supporting_quote = _matching_sentence(
                record.source_text,
                _RANDOMIZED_PATTERN,
            )

        if not _TYPE_2_DIABETES_PATTERN.search(text):
            type_1_evidence = _matching_sentence(
                record.source_text,
                _TYPE_1_DIABETES_PATTERN,
            )
            if type_1_evidence:
                return self._exclude(
                    record,
                    "Population must be adults with type 2 diabetes",
                    type_1_evidence,
                )
            if _PEDIATRIC_PATTERN.search(text):
                return self._exclude(
                    record,
                    "Population must be adults with type 2 diabetes",
                    _matching_sentence(record.source_text, _PEDIATRIC_PATTERN),
                )
            missing.append("type 2 diabetes population")
        elif supporting_quote is None:
            supporting_quote = _matching_sentence(
                record.source_text,
                _TYPE_2_DIABETES_PATTERN,
            )

        if not _ADULT_PATTERN.search(text):
            if "adult population" not in missing:
                missing.append("adult population")
        elif supporting_quote is None:
            supporting_quote = _matching_sentence(record.source_text, _ADULT_PATTERN)

        intervention_pattern = re.compile(
            rf"\b(?:"
            rf"(?:received|assigned to|randomi[sz]ed(?: equally)? to|treated with|compared(?: with)?|"
            rf"events? occurred with|events? reported with)\s+"
            rf"{re.escape(scope.intervention)}"
            rf"|{re.escape(scope.intervention)}\s+(?:group|arm|treatment|therapy)"
            rf")\b",
            re.IGNORECASE,
        )
        if not intervention_pattern.search(text):
            missing.append(f"{scope.intervention} intervention")
        elif supporting_quote is None:
            supporting_quote = _matching_sentence(record.source_text, intervention_pattern)

        outcome_pattern = re.compile(
            rf"\b{re.escape(scope.outcome.replace(' outcomes', ''))}\b",
            re.IGNORECASE,
        )
        outcome_present = (
            _CARDIOVASCULAR_PATTERN.search(text)
            if scope.outcome.lower().startswith("cardiovascular")
            else outcome_pattern.search(text)
        )
        if not outcome_present:
            outcome_label = scope.outcome.replace(" outcomes", " outcome")
            missing.append(
                outcome_label
                if outcome_label.endswith(" outcome")
                else f"{outcome_label} outcome"
            )
        elif supporting_quote is None:
            supporting_quote = _matching_sentence(
                record.source_text,
                (
                    _CARDIOVASCULAR_PATTERN
                    if scope.outcome.lower().startswith("cardiovascular")
                    else outcome_pattern
                ),
            )

        if sample_size is None:
            missing.append("total sample size")
        elif supporting_quote is None:
            supporting_quote = sample_evidence

        if missing:
            missing_quote = self._missing_detail_evidence(record, missing)
            return EligibilityDecision(
                record_id=record.source_id,
                status="needs_review",
                applied_rule="Cannot confirm all eligibility criteria from the record",
                supporting_quote=(
                    missing_quote
                    or supporting_quote
                    or _first_source_sentence(record)
                ),
                missing_detail=", ".join(missing),
            )

        inclusion_evidence = (
            _matching_sentence(record.source_text, _RANDOMIZED_PATTERN)
            or _matching_sentence(record.source_text, _TYPE_2_DIABETES_PATTERN)
            or _first_source_sentence(record)
        )
        return EligibilityDecision(
            record_id=record.source_id,
            status="include",
            applied_rule=(
                "Record documents the required population, intervention, "
                "cardiovascular outcome, randomized design, publication year, "
                "and total sample size"
            ),
            supporting_quote=inclusion_evidence,
        )

    @staticmethod
    def _exclude(
        record: RetrievedRecord,
        applied_rule: str,
        quote: str | None,
    ) -> EligibilityDecision:
        return EligibilityDecision(
            record_id=record.source_id,
            status="exclude",
            applied_rule=applied_rule,
            supporting_quote=quote or _first_source_sentence(record),
        )

    @staticmethod
    def _year_evidence(record: RetrievedRecord) -> str:
        if record.publication_year is not None:
            year_text = str(record.publication_year)
            for sentence in _SENTENCE_BOUNDARY.split(record.source_text):
                if year_text in sentence:
                    return sentence.strip()
        return _first_source_sentence(record)

    @staticmethod
    def _missing_detail_evidence(
        record: RetrievedRecord,
        missing: list[str],
    ) -> str | None:
        if "total sample size" in missing:
            explicit_gap = re.compile(
                r"\b(?:does not state|does not report|not reported|not stated|"
                r"was not reported|sample size is unclear)\b",
                re.IGNORECASE,
            )
            sentence = _matching_sentence(record.source_text, explicit_gap)
            if sentence:
                return sentence

        if any("outcome" in detail for detail in missing):
            return _matching_sentence(
                record.source_text,
                re.compile(r"\b(?:primary|secondary)\s+(?:endpoint|outcome)\b", re.I),
            )
        return None
