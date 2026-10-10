"""Canonical immutable ids: sequence ids, day-scoped ids, an idempotent allocator and the
never-renumber opportunity-window registry."""
from .allocator import DaySequenceAllocator, SequenceAllocator
from .ids import (
    format_day_id,
    format_sequence_id,
    normalize_day,
    parse_day_id,
    parse_sequence_id,
    short_day_id,
    short_sequence_id,
    valid_namespace,
)
from .opportunity_windows import (
    IDENTITY_FIELDS,
    build_opportunity_identity_registry,
    canonicalize_opportunity_rows,
    legacy_opportunity_id,
    opportunity_identity_issues,
)

__all__ = [
    "valid_namespace",
    "format_sequence_id",
    "parse_sequence_id",
    "short_sequence_id",
    "normalize_day",
    "format_day_id",
    "parse_day_id",
    "short_day_id",
    "SequenceAllocator",
    "DaySequenceAllocator",
    "IDENTITY_FIELDS",
    "legacy_opportunity_id",
    "canonicalize_opportunity_rows",
    "build_opportunity_identity_registry",
    "opportunity_identity_issues",
]
