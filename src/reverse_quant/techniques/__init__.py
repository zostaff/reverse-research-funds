"""Six techniques for interrogating regulatory / disclosure documents."""

from reverse_quant.techniques.adversarial import (
    FactualWeakness,
    adversarial_interrogation,
)
from reverse_quant.techniques.document_map import DocumentMap, extract_document_map
from reverse_quant.techniques.ensemble import EnsembleHypothesis, run_ensemble
from reverse_quant.techniques.hostile_review import (
    Contradiction,
    HostileReviewResult,
    hostile_review,
)
from reverse_quant.techniques.temporal_diff import (
    LanguageChange,
    multi_version_evolution,
    temporal_diff,
)
from reverse_quant.techniques.triangulation import (
    TriangulationResult,
    triangulate_all_claims,
    triangulate_claim,
)

__all__ = [
    "Contradiction",
    "DocumentMap",
    "EnsembleHypothesis",
    "FactualWeakness",
    "HostileReviewResult",
    "LanguageChange",
    "TriangulationResult",
    "adversarial_interrogation",
    "extract_document_map",
    "hostile_review",
    "multi_version_evolution",
    "run_ensemble",
    "temporal_diff",
    "triangulate_all_claims",
    "triangulate_claim",
]
