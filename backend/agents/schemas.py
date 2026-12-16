"""Compatibility exports for the shared agent and workflow contracts."""

from backend.models import (
    ContractModel as AgentSchema,
)
from backend.models import (
    CriticReview,
    EligibilityDecision,
    EligibilityResult,
    EvidenceRow,
    RetrievedRecord,
    SynthesisDraft,
)

__all__ = [
    "AgentSchema",
    "CriticReview",
    "EligibilityDecision",
    "EligibilityResult",
    "EvidenceRow",
    "RetrievedRecord",
    "SynthesisDraft",
]
