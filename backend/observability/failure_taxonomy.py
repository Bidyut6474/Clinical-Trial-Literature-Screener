from typing import Literal


FailureCategory = Literal[
    "invalid_input",
    "transient_failure",
    "empty_result",
    "bad_credential",
    "persistent_failure",
]


def classify_failure(error_type: str | None = None) -> FailureCategory:
    value = (error_type or "").lower()
    if any(token in value for token in ("invalid", "validation", "malformed")):
        return "invalid_input"
    if "401" in value or "403" in value or "credential" in value or "auth" in value:
        return "bad_credential"
    if "empty" in value or "no result" in value or "noresults" in value:
        return "empty_result"
    if any(
        token in value
        for token in (
            "timeout",
            "connect",
            "transport",
            "429",
            "408",
            "502",
            "503",
            "504",
        )
    ):
        return "transient_failure"
    return "persistent_failure"
