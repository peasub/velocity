"""Idempotent, monotonic, never-reused ID allocation with a persistable high-water mark.

STATUS: PROVEN pattern in V1 -> PORTED+TESTED (generic re-statement)

PROVENANCE
    V1 path:   trade_identity.py (ensure_active_trade_id, canonicalize_ledger_rows,
               inspect_trade_identity_state) and the trade_id_namespace / trade_sequence /
               active_trade_id fields V1 persisted in state.json
    V1 commit: a454538f
    V1 tests:  tests/test_trade_identity.py (13 passed on unchanged code), in particular
               "mixed native and legacy ids advance after the high-water mark", "confirmed
               fill identity recovers by exchange order" and "ids are stable before range
               filtering".

THE PATTERN
    * One namespace per allocator (for Velocity: a deployment name, NOT a version - V1's
      lesson is that version bumps must never reset evidence).
    * ``assign(key)`` is idempotent: the same business key (broker ``order_ref``,
      ``decision_id`` ...) always gets the same id, including after a restart when the state
      is reloaded with ``from_state``.
    * New ids are ``high_water + 1``; ids are never reused. ``observe(ids)`` raises the
      high-water from ids found elsewhere (a ledger replay) so a lost state file cannot
      cause renumbering.
    * ``from_state`` fails closed (``ValueError``) on any inconsistency: wrong schema or
      namespace, an id above the high-water, two keys sharing one id.

CHANGES MADE IN EXTRACTION
    * Business-key idempotency replaces V1's ledger-scanning recovery (exchange order id,
      then a side/price fuzzy match over open trades). The fuzzy match was specific to V1's
      ledger and is intentionally not carried over: Velocity assigns ids at creation.
    * A namespace mismatch on reload raises instead of silently resetting the sequence
      (V1 reset to the ledger high-water).
    * ``DaySequenceAllocator`` adds per-day sequences for day-scoped ids.

KNOWN LIMITATIONS
    * In-memory; persist ``to_state()`` with ``persistence.DurableJsonStore`` BEFORE using
      a new id externally (for example before submitting an order that carries it).
    * Not thread-safe; use one allocator per writer.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

from .ids import (
    TzLike,
    format_day_id,
    format_sequence_id,
    normalize_day,
    parse_day_id,
    parse_sequence_id,
    valid_namespace,
)

__all__ = ["SequenceAllocator", "DaySequenceAllocator"]

SCHEMA = "velocity_resources.sequence_allocator.v1"
DAY_SCHEMA = "velocity_resources.day_sequence_allocator.v1"


def _check_key(key: object) -> str:
    if not isinstance(key, str) or not key.strip():
        raise ValueError("key must be a non-empty string")
    return key


class SequenceAllocator:
    """``<namespace>-<prefix><NNN>`` ids, one per business key."""

    def __init__(self, namespace: str, *, prefix: str = "T", width: int = 3) -> None:
        if not valid_namespace(namespace):
            raise ValueError("invalid namespace")
        if not format_sequence_id(namespace, 1, prefix=prefix, width=width):
            raise ValueError("invalid prefix or width")
        self.namespace = namespace
        self.prefix = prefix
        self.width = int(width)
        self._high_water = 0
        self._by_key: Dict[str, str] = {}

    @property
    def high_water(self) -> int:
        return self._high_water

    def _parse(self, value: object) -> Optional[int]:
        return parse_sequence_id(value, self.namespace, prefix=self.prefix, width=self.width)

    def observe(self, ids: Iterable[object]) -> int:
        """Raise the high-water from existing ids of THIS namespace; others are ignored."""
        for value in ids:
            seq = self._parse(value)
            if seq is not None and seq > self._high_water:
                self._high_water = seq
        return self._high_water

    def lookup(self, key: str) -> Optional[str]:
        return self._by_key.get(key)

    def assign(self, key: str) -> str:
        """Return the id for ``key``, allocating ``high_water + 1`` the first time."""
        _check_key(key)
        existing = self._by_key.get(key)
        if existing is not None:
            return existing
        self._high_water += 1
        new_id = format_sequence_id(self.namespace, self._high_water, prefix=self.prefix, width=self.width)
        self._by_key[key] = new_id
        return new_id

    def to_state(self) -> Dict[str, Any]:
        return {"schema": SCHEMA, "namespace": self.namespace, "prefix": self.prefix, "width": self.width,
                "high_water": self._high_water, "assigned": dict(self._by_key)}

    @classmethod
    def from_state(cls, state: Mapping[str, Any], *, namespace: Optional[str] = None) -> "SequenceAllocator":
        if not isinstance(state, Mapping) or state.get("schema") != SCHEMA:
            raise ValueError("allocator_state_schema")
        if namespace is not None and state.get("namespace") != namespace:
            raise ValueError("allocator_namespace_mismatch")
        alloc = cls(str(state.get("namespace")), prefix=str(state.get("prefix", "T")),
                    width=int(state.get("width", 3)))
        high = state.get("high_water")
        if isinstance(high, bool) or not isinstance(high, int) or high < 0:
            raise ValueError("allocator_high_water_invalid")
        assigned = state.get("assigned")
        if not isinstance(assigned, Mapping):
            raise ValueError("allocator_assigned_invalid")
        seen: Dict[str, str] = {}
        for key, value in assigned.items():
            _check_key(key)
            seq = alloc._parse(value)
            if seq is None or seq > high:
                raise ValueError(f"allocator_id_invalid:{value}")
            if value in seen:
                raise ValueError(f"allocator_duplicate_id:{value}")
            seen[value] = key
        alloc._high_water = high
        alloc._by_key = dict(assigned)
        return alloc


class DaySequenceAllocator:
    """``<namespace>-<YYYYMMDD>-<prefix><NNN>`` ids with a high-water per market-local day."""

    def __init__(self, namespace: str, *, tz: TzLike, prefix: str = "D", width: int = 3) -> None:
        if not valid_namespace(namespace):
            raise ValueError("invalid namespace")
        if not format_day_id(namespace, "20000101", 1, tz=tz, prefix=prefix, width=width):
            raise ValueError("invalid prefix or width")
        self.namespace = namespace
        self.tz = tz
        self.prefix = prefix
        self.width = int(width)
        self._high_water: Dict[str, int] = {}
        self._by_key: Dict[str, str] = {}

    def high_water(self, day: object) -> int:
        return self._high_water.get(normalize_day(day, tz=self.tz), 0)

    def _parse(self, value: object) -> Optional[Tuple[str, int]]:
        return parse_day_id(value, self.namespace, prefix=self.prefix, width=self.width)

    def observe(self, ids: Iterable[object]) -> None:
        for value in ids:
            parsed = self._parse(value)
            if parsed is not None:
                day, seq = parsed
                self._high_water[day] = max(self._high_water.get(day, 0), seq)

    def lookup(self, key: str) -> Optional[str]:
        return self._by_key.get(key)

    def assign(self, key: str, day: object) -> str:
        """Id for ``key`` on ``day``. Re-assigning a key to a DIFFERENT day raises."""
        _check_key(key)
        normalized = normalize_day(day, tz=self.tz)
        if not normalized:
            raise ValueError("invalid day")
        existing = self._by_key.get(key)
        if existing is not None:
            parsed = self._parse(existing)
            if parsed is None or parsed[0] != normalized:
                raise ValueError(f"key_already_assigned_on_another_day:{existing}")
            return existing
        seq = self._high_water.get(normalized, 0) + 1
        self._high_water[normalized] = seq
        new_id = format_day_id(self.namespace, normalized, seq, tz=self.tz, prefix=self.prefix, width=self.width)
        self._by_key[key] = new_id
        return new_id

    def to_state(self) -> Dict[str, Any]:
        return {"schema": DAY_SCHEMA, "namespace": self.namespace, "prefix": self.prefix, "width": self.width,
                "tz": str(self.tz), "high_water": dict(self._high_water), "assigned": dict(self._by_key)}

    @classmethod
    def from_state(cls, state: Mapping[str, Any], *, namespace: Optional[str] = None) -> "DaySequenceAllocator":
        if not isinstance(state, Mapping) or state.get("schema") != DAY_SCHEMA:
            raise ValueError("allocator_state_schema")
        if namespace is not None and state.get("namespace") != namespace:
            raise ValueError("allocator_namespace_mismatch")
        alloc = cls(str(state.get("namespace")), tz=str(state.get("tz")), prefix=str(state.get("prefix", "D")),
                    width=int(state.get("width", 3)))
        high = state.get("high_water")
        assigned = state.get("assigned")
        if not isinstance(high, Mapping) or not isinstance(assigned, Mapping):
            raise ValueError("allocator_state_invalid")
        for day, seq in high.items():
            if normalize_day(day, tz=alloc.tz) != day or isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
                raise ValueError(f"allocator_high_water_invalid:{day}")
        seen = set()
        for key, value in assigned.items():
            _check_key(key)
            parsed = alloc._parse(value)
            if parsed is None or parsed[1] > high.get(parsed[0], 0):
                raise ValueError(f"allocator_id_invalid:{value}")
            if value in seen:
                raise ValueError(f"allocator_duplicate_id:{value}")
            seen.add(value)
        alloc._high_water = dict(high)
        alloc._by_key = dict(assigned)
        return alloc
