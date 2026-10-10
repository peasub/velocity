"""Model-promotion gates (offline). Pure standard library."""
from .walk_forward_gate import (
    FoldResult,
    GateResult,
    brier,
    constant_base_rate_fit,
    evaluate_walk_forward,
    purged_walk_forward_splits,
    roc_auc,
)

__all__ = [
    "purged_walk_forward_splits",
    "evaluate_walk_forward",
    "constant_base_rate_fit",
    "brier",
    "roc_auc",
    "FoldResult",
    "GateResult",
]
