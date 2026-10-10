"""Stable ids for retrospectively labelled windows (missed opportunities, market events):
reruns never renumber, late-discovered earlier windows get the NEXT serial, overlapping
rows of one wave share one id, persisted ids are never merged.

STATUS: PROVEN in V1 -> PORTED+TESTED (generalised: explicit time zone, optional symbol)

PROVENANCE
    V1 path:   opportunity_identity.py (canonicalize_opportunity_rows,
               build_opportunity_identity_registry, opportunity_identity_issues,
               legacy_opportunity_id)
    V1 commit: a454538f
    V1 tests:  tests/test_opportunity_identity.py (12 passed on unchanged code before
               extraction); 11 are ported to tests/test_identity.py (the 12th tested V1's
               trade-to-opportunity matcher, which is not extracted).

ROW FIELDS (mappings; the input is never mutated, order is preserved)
    start: ``_start_ts`` | ``start_ts`` | ``start_iso`` | ``onset_epoch``
    end:   ``_end_ts`` | ``end_ts`` | ``end_iso`` | ``end_epoch`` (defaults to start)
    side:  ``expected_side`` | ``side`` (buy/long/bid -> buy, sell/short/ask -> sell)
    optional: ``symbol``, ``opportunity_id``, ``opportunity_day``, ``annotation_id(s)``,
              ``legacy_opportunity_id``, ``opportunity_aliases``, ``source``,
              ``expected_move_bps``, ``actual_bot_action``
    Output adds ``opportunity_id`` (``<ns>-YYYYMMDD-O001``), ``opportunity_code``,
    ``opportunity_day``, ``opportunity_number``, ``legacy_opportunity_id`` and
    ``opportunity_aliases``.

CHANGES MADE IN EXTRACTION
    * ``tz`` is a required keyword (V1 hard-coded America/Los_Angeles). Offset-less
      timestamps are interpreted in ``tz``, never the host zone.
    * Optional ``symbol``: rows of different symbols never share a window, and the computed
      legacy alias includes the symbol (``opp_cluster_<SYMBOL>_<side>_<UTC onset>``) so two
      symbols with the same onset do not collide. Rows without a symbol behave exactly as
      in V1 (same alias format).
    * Uses ``identity.ids`` for formatting/parsing (namespace charset now validated).

KNOWN LIMITATIONS
    * ``merge_gap_seconds`` (default 600 s, V1's 15m/60m miner value) decides when two rows
      are one wave; choose it for your bar length (for daily windows, e.g. 1-2 days).
    * Grouping is greedy in start order; it never merges two persisted ids even if a new
      row bridges them (by design: identity stability over tidiness).
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

from .ids import TzLike, format_day_id, normalize_day, parse_day_id, short_day_id

__all__ = [
    "IDENTITY_FIELDS",
    "legacy_opportunity_id",
    "canonicalize_opportunity_rows",
    "build_opportunity_identity_registry",
    "opportunity_identity_issues",
]

PREFIX = "O"
REGISTRY_SOURCE = "canonical_opportunity_identity_registry"

IDENTITY_FIELDS = [
    "opportunity_id", "opportunity_code", "opportunity_day", "opportunity_number", "symbol",
    "expected_side", "start_iso", "end_iso", "onset_epoch", "end_epoch", "annotation_ids",
    "legacy_opportunity_id", "opportunity_aliases", "expected_move_bps", "actual_bot_action", "source",
]


def _zone(tz: TzLike) -> ZoneInfo:
    return tz if isinstance(tz, ZoneInfo) else ZoneInfo(str(tz))


def _normal_side(value: object) -> str:
    text = str(value or "").strip().lower()
    if text in {"long", "buy", "bid"}:
        return "buy"
    if text in {"short", "sell", "ask"}:
        return "sell"
    return text


def _symbol(row: Mapping[str, object]) -> str:
    return str(row.get("symbol") or "").strip().upper()


def _parse_ts(value: object, zone: ZoneInfo) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        try:
            dt = value.replace(tzinfo=zone) if value.tzinfo is None else value
            stamp = dt.timestamp()
            return stamp if math.isfinite(stamp) else None
        except (OverflowError, OSError, ValueError):
            return None
    try:
        text = str(value if value is not None else "").strip()
        if not text:
            return None
        stamp = float(text)
        return stamp if math.isfinite(stamp) else None
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=zone)
            stamp = dt.timestamp()
            return stamp if math.isfinite(stamp) else None
        except (OverflowError, OSError, ValueError):
            return None


def _row_start(row: Mapping[str, object], zone: ZoneInfo) -> Optional[float]:
    return _parse_ts(row.get("_start_ts") or row.get("start_ts") or row.get("start_iso")
                     or row.get("onset_epoch"), zone)


def _row_end(row: Mapping[str, object], zone: ZoneInfo) -> Optional[float]:
    value = _parse_ts(row.get("_end_ts") or row.get("end_ts") or row.get("end_iso")
                      or row.get("end_epoch"), zone)
    return value if value is not None else _row_start(row, zone)


def _local_iso(value: object, zone: ZoneInfo) -> str:
    ts = _parse_ts(value, zone)
    return datetime.fromtimestamp(ts, tz=zone).isoformat(timespec="seconds") if ts is not None else ""


def _interval_distance(start: float, end: float, group_start: object, group_end: object) -> float:
    if group_start is None or group_end is None:
        return float("inf")
    left, right = float(group_start), float(group_end)  # type: ignore[arg-type]
    if end < left:
        return left - end
    if start > right:
        return start - right
    return 0.0


def _expand_group(group: Dict[str, Any], start: object, end: object) -> None:
    if start is not None:
        group["start"] = min(float(group["start"]), float(start)) if group.get("start") is not None else float(start)  # type: ignore[arg-type]
    if end is not None:
        group["end"] = max(float(group["end"]), float(end)) if group.get("end") is not None else float(end)  # type: ignore[arg-type]


def legacy_opportunity_id(side: object, start_ts: object, symbol: str = "", *, tz: TzLike = "UTC") -> str:
    """Pre-canonical onset alias kept for backward compatibility:
    ``opp_cluster_<side>_<UTC onset>`` (V1) or ``opp_cluster_<SYMBOL>_<side>_<UTC onset>``."""
    normalized_side = _normal_side(side)
    ts = _parse_ts(start_ts, _zone(tz))
    if normalized_side not in {"buy", "sell"} or ts is None:
        return ""
    onset = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    sym = str(symbol or "").strip().upper()
    return f"opp_cluster_{sym}_{normalized_side}_{onset}" if sym else f"opp_cluster_{normalized_side}_{onset}"


def _aliases_of(row: Mapping[str, object]) -> set:
    return {a for a in ";".join([str(row.get("legacy_opportunity_id") or ""),
                                 str(row.get("opportunity_aliases") or "")]).split(";") if a}


def canonicalize_opportunity_rows(rows: Sequence[Mapping[str, object]], namespace: str, *, tz: TzLike,
                                  merge_gap_seconds: float = 10 * 60) -> List[Dict[str, object]]:
    """Attach stable ids to registry/snapshot rows without renumbering (see module doc)."""
    zone = _zone(tz)
    copied = [dict(row) for row in rows]
    ns = str(namespace or "").strip()
    if not copied or not ns:
        return copied

    meta: List[Dict[str, Any]] = []
    high_water: Dict[str, int] = {}
    groups: List[Dict[str, Any]] = []
    groups_by_id: Dict[str, Dict[str, Any]] = {}

    for index, row in enumerate(copied):
        start_ts = _row_start(row, zone)
        end_ts = _parse_ts(row.get("_end_ts") or row.get("end_ts") or row.get("end_iso") or row.get("end_epoch"), zone)
        side = _normal_side(row.get("expected_side") or row.get("side"))
        symbol = _symbol(row)
        day = normalize_day(row.get("opportunity_day") or row.get("start_iso") or row.get("start_ts"), tz=zone)
        if start_ts is not None and end_ts is None:
            end_ts = start_ts
        if start_ts is not None and end_ts is not None and end_ts < start_ts:
            start_ts, end_ts = end_ts, start_ts
        persisted = str(row.get("opportunity_id") or row.get("opportunity_code") or "").strip()
        parsed = parse_day_id(persisted, ns, prefix=PREFIX)
        legacy_aliases = _aliases_of(row)
        if not legacy_aliases and str(row.get("annotation_id") or "").startswith("opp_cluster_"):
            legacy_aliases.add(str(row.get("annotation_id") or "").strip())
        item = {"index": index, "start": start_ts, "end": end_ts, "side": side, "symbol": symbol, "day": day,
                "persisted": persisted if parsed else "", "legacy_aliases": legacy_aliases,
                "legacy_primary": str(row.get("legacy_opportunity_id") or "").strip(),
                "source": str(row.get("source") or "").strip()}
        meta.append(item)
        if parsed is None:
            continue
        parsed_day, sequence = parsed
        high_water[parsed_day] = max(high_water.get(parsed_day, 0), sequence)
        group = groups_by_id.get(persisted)
        if group is None:
            group = {"id": persisted, "day": parsed_day, "side": side, "symbol": symbol, "start": start_ts,
                     "end": end_ts, "indexes": [], "aliases": set(), "primary_alias_weights": defaultdict(int)}
            groups_by_id[persisted] = group
            groups.append(group)
        group["indexes"].append(index)
        group["aliases"].update(legacy_aliases)
        primary_alias = str(item.get("legacy_primary") or "")
        if primary_alias:
            # The persisted registry's primary alias is an immutable migration key: weight its
            # authority above later raw/member aliases so a rerun cannot change it.
            group["primary_alias_weights"][primary_alias] += 1000 if item.get("source") == REGISTRY_SOURCE else 1
        _expand_group(group, start_ts, end_ts)

    unassigned = [item for item in meta if not item["persisted"] and item["start"] is not None
                  and item["end"] is not None and item["side"] in {"buy", "sell"} and item["day"]]
    unassigned.sort(key=lambda item: (float(item["start"]), int(item["index"])))

    for item in unassigned:
        compatible = []
        for group_index, group in enumerate(groups):
            if (group.get("day") != item["day"] or group.get("side") != item["side"]
                    or group.get("symbol", "") != item["symbol"]):
                continue
            if set(item.get("legacy_aliases", set())) & set(group.get("aliases", set())):
                compatible.append((-1.0, 0.0, group_index, group))
                continue
            distance = _interval_distance(float(item["start"]), float(item["end"]), group.get("start"), group.get("end"))
            if distance > float(merge_gap_seconds):
                continue
            group_start = float(group.get("start") if group.get("start") is not None else item["start"])
            compatible.append((distance, abs(float(item["start"]) - group_start), group_index, group))
        if compatible:
            group = min(compatible, key=lambda candidate: candidate[:3])[3]
        else:
            group = {"id": "", "day": item["day"], "side": item["side"], "symbol": item["symbol"],
                     "start": item["start"], "end": item["end"], "indexes": [], "aliases": set(),
                     "primary_alias_weights": defaultdict(int)}
            groups.append(group)
        group["indexes"].append(int(item["index"]))
        group["aliases"].update(set(item.get("legacy_aliases", set())))
        _expand_group(group, item["start"], item["end"])

    for group in sorted((g for g in groups if not g.get("id")),
                        key=lambda g: (str(g.get("day") or ""), float(g.get("start") or 0.0), str(g.get("symbol") or ""))):
        day = str(group.get("day") or "")
        sequence = high_water.get(day, 0) + 1
        high_water[day] = sequence
        group["id"] = format_day_id(ns, day, sequence, tz=zone, prefix=PREFIX)

    for group in groups:
        opportunity_id = str(group.get("id") or "")
        parsed = parse_day_id(opportunity_id, ns, prefix=PREFIX)
        if parsed is None:
            continue
        day, sequence = parsed
        for index in group.get("indexes", []):
            row = copied[int(index)]
            row["opportunity_id"] = opportunity_id
            row["opportunity_code"] = short_day_id(opportunity_id, prefix=PREFIX)
            row["opportunity_day"] = day
            row["opportunity_number"] = sequence

    # Every canonical wave keeps its old onset alias so frozen reports and links can be
    # upgraded without losing their original foreign key.
    for group in groups:
        opportunity_id = str(group.get("id") or "")
        if parse_day_id(opportunity_id, ns, prefix=PREFIX) is None:
            continue
        aliases = sorted(str(alias) for alias in group.get("aliases", set()) if alias)
        computed_alias = legacy_opportunity_id(group.get("side"), group.get("start"), group.get("symbol", ""), tz=zone)
        if computed_alias and computed_alias not in aliases:
            aliases.append(computed_alias)
        weights = group.get("primary_alias_weights", {})
        persisted_primary = min(weights, key=lambda a: (-int(weights[a]), str(a))) if weights else ""
        primary_alias = persisted_primary or computed_alias or (aliases[0] if aliases else "")
        aliases = [primary_alias, *(a for a in sorted(aliases) if a != primary_alias)] if primary_alias else []
        for index in group.get("indexes", []):
            if primary_alias:
                copied[int(index)]["legacy_opportunity_id"] = primary_alias
            if aliases:
                copied[int(index)]["opportunity_aliases"] = ";".join(aliases)

    return copied


def build_opportunity_identity_registry(rows: Sequence[Mapping[str, object]], namespace: str, *,
                                        tz: TzLike, merge_gap_seconds: float = 10 * 60) -> List[Dict[str, str]]:
    """Collapse canonical member rows into one durable row per window."""
    zone = _zone(tz)
    canonical = canonicalize_opportunity_rows(rows, namespace, tz=zone, merge_gap_seconds=merge_gap_seconds)
    grouped: Dict[str, List[Dict[str, object]]] = defaultdict(list)
    for row in canonical:
        opportunity_id = str(row.get("opportunity_id") or "")
        if parse_day_id(opportunity_id, namespace, prefix=PREFIX) is not None:
            grouped[opportunity_id].append(row)

    registry: List[Dict[str, str]] = []
    for opportunity_id, members in grouped.items():
        parsed = parse_day_id(opportunity_id, namespace, prefix=PREFIX)
        if parsed is None:
            continue
        day, sequence = parsed
        starts = [ts for ts in (_row_start(r, zone) for r in members) if ts is not None]
        ends = [ts for ts in (_row_end(r, zone) for r in members) if ts is not None]
        start_ts = min(starts) if starts else None
        end_ts = max(ends) if ends else start_ts
        sides = sorted({_normal_side(r.get("expected_side") or r.get("side")) for r in members} - {""})
        side = sides[0] if len(sides) == 1 else ";".join(sides)
        symbols = sorted({_symbol(r) for r in members} - {""})
        symbol = symbols[0] if len(symbols) == 1 else ";".join(symbols)
        annotations: List[str] = []
        aliases: List[str] = []
        actions: List[str] = []
        moves: List[float] = []
        for r in members:
            for annotation_id in str(r.get("annotation_ids") or r.get("annotation_id") or "").split(";"):
                if annotation_id and not annotation_id.startswith("__identity_") and annotation_id not in annotations:
                    annotations.append(annotation_id)
            for alias in ";".join([str(r.get("legacy_opportunity_id") or ""), str(r.get("opportunity_aliases") or "")]).split(";"):
                if alias and alias not in aliases:
                    aliases.append(alias)
            for action in str(r.get("actual_bot_action") or "").split(";"):
                if action and action not in actions:
                    actions.append(action)
            try:
                move = float(r.get("expected_move_bps") or 0.0)
                if math.isfinite(move):
                    moves.append(move)
            except (TypeError, ValueError):
                pass
        computed_alias = legacy_opportunity_id(side, start_ts, symbol if len(symbols) == 1 else "", tz=zone)
        if computed_alias and computed_alias not in aliases:
            aliases.append(computed_alias)
        registry.append({
            "opportunity_id": opportunity_id, "opportunity_code": short_day_id(opportunity_id, prefix=PREFIX),
            "opportunity_day": day, "opportunity_number": str(sequence), "symbol": symbol, "expected_side": side,
            "start_iso": _local_iso(start_ts, zone), "end_iso": _local_iso(end_ts, zone),
            "onset_epoch": str(start_ts or ""), "end_epoch": str(end_ts or ""),
            "annotation_ids": ";".join(annotations), "legacy_opportunity_id": aliases[0] if aliases else "",
            "opportunity_aliases": ";".join(aliases), "expected_move_bps": str(max(moves)) if moves else "",
            "actual_bot_action": ";".join(actions), "source": REGISTRY_SOURCE,
        })
    return sorted(registry, key=lambda r: (r.get("opportunity_day", ""), int(r.get("opportunity_number", "0") or 0)))


def opportunity_identity_issues(rows: Sequence[Mapping[str, object]], namespace: str, *, tz: TzLike,
                                merge_gap_seconds: float = 10 * 60) -> List[str]:
    """Fail-closed integrity violations for canonical window identities (sorted, unique)."""
    zone = _zone(tz)
    issues: List[str] = []
    grouped: Dict[str, List[Mapping[str, object]]] = defaultdict(list)
    alias_owner: Dict[str, str] = {}
    annotation_owner: Dict[str, str] = {}
    sequence_owner: Dict[tuple, str] = {}
    for row in rows:
        opportunity_id = str(row.get("opportunity_id") or "")
        parsed = parse_day_id(opportunity_id, namespace, prefix=PREFIX)
        if parsed is None:
            issues.append(f"missing_or_invalid_id:{row.get('annotation_id') or row.get('legacy_opportunity_id') or '?'}")
            continue
        day, sequence = parsed
        if format_day_id(namespace, day, sequence, tz=zone, prefix=PREFIX) != opportunity_id:
            issues.append(f"noncanonical_format:{opportunity_id}")
        prior_sequence = sequence_owner.setdefault((day, sequence), opportunity_id)
        if prior_sequence != opportunity_id:
            issues.append(f"duplicate_sequence:{day}:{sequence}:{prior_sequence}:{opportunity_id}")
        declared_raw = str(row.get("opportunity_day") or "").strip()
        declared = normalize_day(declared_raw, tz=zone)
        if declared_raw and not declared:
            issues.append(f"invalid_declared_day:{opportunity_id}:{declared_raw}")
        if declared and declared != day:
            issues.append(f"date_mismatch:{opportunity_id}:declared:{declared}")
        start_day = normalize_day(row.get("start_iso") or row.get("start_ts") or row.get("onset_epoch"), tz=zone)
        if start_day and start_day != day:
            issues.append(f"date_mismatch:{opportunity_id}:start:{start_day}")
        start_ts, end_ts = _row_start(row, zone), _row_end(row, zone)
        if start_ts is None or end_ts is None:
            issues.append(f"missing_lifecycle:{opportunity_id}")
        elif end_ts < start_ts:
            issues.append(f"reversed_lifecycle:{opportunity_id}")
        side = _normal_side(row.get("expected_side") or row.get("side"))
        if side not in {"buy", "sell"}:
            issues.append(f"invalid_side:{opportunity_id}:{side or '?'}")
        grouped[opportunity_id].append(row)
        for alias in _aliases_of(row):
            prior = alias_owner.setdefault(alias, opportunity_id)
            if prior != opportunity_id:
                issues.append(f"alias_collision:{alias}:{prior}:{opportunity_id}")
        for annotation in str(row.get("annotation_ids") or row.get("annotation_id") or "").split(";"):
            if not annotation or annotation.startswith("__identity_"):
                continue
            prior = annotation_owner.setdefault(annotation, opportunity_id)
            if prior != opportunity_id:
                issues.append(f"annotation_collision:{annotation}:{prior}:{opportunity_id}")

    for opportunity_id, members in grouped.items():
        sides = {_normal_side(r.get("expected_side") or r.get("side")) for r in members} - {""}
        if len(sides) != 1:
            issues.append(f"side_conflict:{opportunity_id}:{','.join(sorted(sides))}")
        symbols = {_symbol(r) for r in members}
        if len(symbols) > 1:
            issues.append(f"symbol_conflict:{opportunity_id}:{','.join(sorted(symbols))}")
        intervals = sorted((s, e) for s, e in ((_row_start(r, zone), _row_end(r, zone)) for r in members)
                           if s is not None and e is not None and e >= s)
        if intervals:
            current_end = intervals[0][1]
            for start, end in intervals[1:]:
                if start > current_end + float(merge_gap_seconds):
                    issues.append(f"disjoint_lifecycle:{opportunity_id}")
                    break
                current_end = max(current_end, end)
    return sorted(set(issues))
