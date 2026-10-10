#!/usr/bin/env python3
"""[DAILY AUDIT FIX] Canonical identities for opportunity-miner waves.

The full identifier (for example ``kucoin_bot_V8.22-20260712-O002``) is the
authority.  ``20260712-O002`` is display shorthand only.  The date is the
market-local date already encoded by the miner's ``start_iso`` value, and the
serial is allocated monotonically from the version-local opportunity registry.

Unlike trades, opportunities are retrospective/offline labels.  This module
therefore never imports live state, calls the exchange, or changes decisions.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Mapping, Sequence
from zoneinfo import ZoneInfo


_OPPORTUNITY_ID_RE = re.compile(
    r"^(?P<namespace>.+)-(?P<day>[0-9]{8})-O(?P<sequence>[0-9]{3,})$"
)
OPPORTUNITY_TIMEZONE_NAME = "America/Los_Angeles"
OPPORTUNITY_TIMEZONE = ZoneInfo(OPPORTUNITY_TIMEZONE_NAME)

OPPORTUNITY_IDENTITY_FIELDS = [
    "opportunity_id",
    "opportunity_code",
    "opportunity_day",
    "opportunity_number",
    "expected_side",
    "start_iso",
    "end_iso",
    "onset_epoch",
    "end_epoch",
    "annotation_ids",
    "legacy_opportunity_id",
    "opportunity_aliases",
    "expected_move_bps",
    "actual_bot_action",
    "source",
]


def normalize_opportunity_day(value: object) -> str:
    """Return ``YYYYMMDD`` from an ISO/local date value, else an empty string."""
    if isinstance(value, datetime):
        dt = value.replace(tzinfo=OPPORTUNITY_TIMEZONE) if value.tzinfo is None else value.astimezone(OPPORTUNITY_TIMEZONE)
        return dt.strftime("%Y%m%d")
    text = str(value or "").strip()
    if not text:
        return ""
    if re.fullmatch(r"[0-9]{8}", text):
        try:
            return datetime.strptime(text, "%Y%m%d").strftime("%Y%m%d")
        except ValueError:
            return ""
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        try:
            return datetime.fromtimestamp(float(text), tz=OPPORTUNITY_TIMEZONE).strftime("%Y%m%d")
        except Exception:
            return ""
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        try:
            return datetime.strptime(text, "%Y-%m-%d").strftime("%Y%m%d")
        except ValueError:
            return ""
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        dt = dt.replace(tzinfo=OPPORTUNITY_TIMEZONE) if dt.tzinfo is None else dt.astimezone(OPPORTUNITY_TIMEZONE)
        return dt.strftime("%Y%m%d")
    except Exception:
        return ""


def format_opportunity_id(namespace: str, day: object, sequence: int) -> str:
    """Return a unique version/date-scoped opportunity ID."""
    ns = str(namespace or "").strip()
    normalized_day = normalize_opportunity_day(day)
    try:
        seq = int(sequence)
    except (TypeError, ValueError):
        return ""
    if not ns or not normalized_day or seq <= 0:
        return ""
    return f"{ns}-{normalized_day}-O{seq:03d}"


def parse_opportunity_id(
    value: object,
    namespace: str | None = None,
) -> tuple[str, int] | None:
    """Return ``(YYYYMMDD, sequence)`` for a canonical ID, else ``None``."""
    match = _OPPORTUNITY_ID_RE.fullmatch(str(value or "").strip())
    if match is None:
        return None
    if namespace is not None and match.group("namespace") != str(namespace):
        return None
    try:
        sequence = int(match.group("sequence"))
    except (TypeError, ValueError):
        return None
    day = match.group("day")
    if normalize_opportunity_day(day) != day:
        return None
    return (day, sequence) if sequence > 0 else None


def short_opportunity_id(value: object) -> str:
    """Return ``20260712-O002`` from a canonical ID, preserving unknown values."""
    text = str(value or "").strip()
    match = _OPPORTUNITY_ID_RE.fullmatch(text)
    if match is None:
        return text
    return f"{match.group('day')}-O{int(match.group('sequence')):03d}"


def legacy_opportunity_id(side: object, start_ts: object) -> str:
    """Return the pre-canonical onset alias retained for backward compatibility."""
    normalized_side = _normal_side(side)
    ts = _parse_ts(start_ts)
    if normalized_side not in {"buy", "sell"} or ts is None:
        return ""
    onset = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"opp_cluster_{normalized_side}_{onset}"


def canonicalize_opportunity_rows(
    rows: Sequence[Mapping[str, object]],
    namespace: str,
    *,
    merge_gap_seconds: float = 10 * 60,
) -> list[dict[str, object]]:
    """Attach stable IDs to registry/snapshot rows without renumbering.

    Persisted canonical IDs always win.  Legacy rows are grouped by local day,
    side, and overlapping/adjacent time, then allocated after that day's
    persisted high-water mark.  Existing canonical groups are never merged,
    even if a later miner row bridges them; this prevents refresh-time identity
    collapse.
    """
    copied = [dict(row) for row in rows]
    ns = str(namespace or "").strip()
    if not copied or not ns:
        return copied

    meta: list[dict[str, object]] = []
    high_water: dict[str, int] = {}
    groups: list[dict[str, object]] = []
    groups_by_id: dict[str, dict[str, object]] = {}

    for index, row in enumerate(copied):
        start_ts = _parse_ts(row.get("_start_ts") or row.get("start_ts") or row.get("start_iso"))
        end_ts = _parse_ts(row.get("_end_ts") or row.get("end_ts") or row.get("end_iso"))
        side = _normal_side(row.get("expected_side") or row.get("side"))
        day = normalize_opportunity_day(
            row.get("opportunity_day") or row.get("start_iso") or row.get("start_ts")
        )
        if start_ts is not None and end_ts is None:
            end_ts = start_ts
        if start_ts is not None and end_ts is not None and end_ts < start_ts:
            start_ts, end_ts = end_ts, start_ts
        persisted = str(row.get("opportunity_id") or row.get("opportunity_code") or "").strip()
        parsed = parse_opportunity_id(persisted, ns)
        legacy_aliases = {
            alias
            for alias in ";".join(
                [
                    str(row.get("legacy_opportunity_id") or ""),
                    str(row.get("opportunity_aliases") or ""),
                ]
            ).split(";")
            if alias
        }
        if not legacy_aliases and str(row.get("annotation_id") or "").startswith("opp_cluster_"):
            legacy_aliases.add(str(row.get("annotation_id") or "").strip())
        item = {
            "index": index,
            "start": start_ts,
            "end": end_ts,
            "side": side,
            "day": day,
            "persisted": persisted if parsed else "",
            "legacy_aliases": legacy_aliases,
            "legacy_primary": str(row.get("legacy_opportunity_id") or "").strip(),
            "source": str(row.get("source") or "").strip(),
        }
        meta.append(item)
        if parsed is None:
            continue
        parsed_day, sequence = parsed
        high_water[parsed_day] = max(high_water.get(parsed_day, 0), sequence)
        group = groups_by_id.get(persisted)
        if group is None:
            group = {
                "id": persisted,
                "day": parsed_day,
                "side": side,
                "start": start_ts,
                "end": end_ts,
                "indexes": [],
                "aliases": set(),
                "primary_alias_weights": defaultdict(int),
            }
            groups_by_id[persisted] = group
            groups.append(group)
        group["indexes"].append(index)
        group["aliases"].update(legacy_aliases)
        primary_alias = str(item.get("legacy_primary") or "")
        if primary_alias:
            # The persisted registry's primary alias is an immutable migration
            # key.  Weight its authority above later raw/member aliases so an
            # earlier-discovered member cannot change it on a second rerun.
            weight = 1000 if item.get("source") == "canonical_opportunity_identity_registry" else 1
            group["primary_alias_weights"][primary_alias] += weight
        _expand_group(group, start_ts, end_ts)

    unassigned = [
        item
        for item in meta
        if not item["persisted"]
        and item["start"] is not None
        and item["end"] is not None
        and item["side"] in {"buy", "sell"}
        and item["day"]
    ]
    unassigned.sort(key=lambda item: (float(item["start"]), int(item["index"])))

    for item in unassigned:
        compatible: list[tuple[float, float, int, dict[str, object]]] = []
        for group_index, group in enumerate(groups):
            if group.get("day") != item["day"] or group.get("side") != item["side"]:
                continue
            if set(item.get("legacy_aliases", set())) & set(group.get("aliases", set())):
                compatible.append((-1.0, 0.0, group_index, group))
                continue
            distance = _interval_distance(
                float(item["start"]),
                float(item["end"]),
                group.get("start"),
                group.get("end"),
            )
            if distance > float(merge_gap_seconds):
                continue
            group_start = float(group.get("start") if group.get("start") is not None else item["start"])
            compatible.append((distance, abs(float(item["start"]) - group_start), group_index, group))
        if compatible:
            group = min(compatible, key=lambda candidate: candidate[:3])[3]
        else:
            group = {
                "id": "",
                "day": item["day"],
                "side": item["side"],
                "start": item["start"],
                "end": item["end"],
                "indexes": [],
                "aliases": set(),
                "primary_alias_weights": defaultdict(int),
            }
            groups.append(group)
        group["indexes"].append(int(item["index"]))
        group["aliases"].update(set(item.get("legacy_aliases", set())))
        _expand_group(group, item["start"], item["end"])

    for group in sorted(
        (group for group in groups if not group.get("id")),
        key=lambda group: (str(group.get("day") or ""), float(group.get("start") or 0.0)),
    ):
        day = str(group.get("day") or "")
        sequence = high_water.get(day, 0) + 1
        high_water[day] = sequence
        group["id"] = format_opportunity_id(ns, day, sequence)

    for group in groups:
        opportunity_id = str(group.get("id") or "")
        parsed = parse_opportunity_id(opportunity_id, ns)
        if parsed is None:
            continue
        day, sequence = parsed
        for index in group.get("indexes", []):
            row = copied[int(index)]
            row["opportunity_id"] = opportunity_id
            row["opportunity_code"] = short_opportunity_id(opportunity_id)
            row["opportunity_day"] = day
            row["opportunity_number"] = sequence

    # Every canonical wave retains its old onset alias so frozen reports and
    # trade links can be upgraded without losing their original foreign key.
    for group in groups:
        opportunity_id = str(group.get("id") or "")
        if parse_opportunity_id(opportunity_id, ns) is None:
            continue
        aliases = sorted(str(alias) for alias in group.get("aliases", set()) if alias)
        computed_alias = legacy_opportunity_id(group.get("side"), group.get("start"))
        if computed_alias and computed_alias not in aliases:
            aliases.append(computed_alias)
        primary_weights = group.get("primary_alias_weights", {})
        persisted_primary = (
            min(
                primary_weights,
                key=lambda alias: (-int(primary_weights[alias]), str(alias)),
            )
            if primary_weights
            else ""
        )
        primary_alias = persisted_primary or computed_alias or (aliases[0] if aliases else "")
        aliases = [primary_alias, *(alias for alias in sorted(aliases) if alias != primary_alias)] if primary_alias else []
        for index in group.get("indexes", []):
            if primary_alias:
                copied[int(index)]["legacy_opportunity_id"] = primary_alias
            if aliases:
                copied[int(index)]["opportunity_aliases"] = ";".join(aliases)

    return copied


def build_opportunity_identity_registry(
    rows: Sequence[Mapping[str, object]],
    namespace: str,
) -> list[dict[str, str]]:
    """Collapse canonical member rows into one durable row per mined wave."""
    canonical = canonicalize_opportunity_rows(rows, namespace)
    grouped: dict[str, list[dict[str, object]]] = defaultdict(list)
    for row in canonical:
        opportunity_id = str(row.get("opportunity_id") or "")
        if parse_opportunity_id(opportunity_id, namespace) is not None:
            grouped[opportunity_id].append(row)

    registry: list[dict[str, str]] = []
    for opportunity_id, members in grouped.items():
        parsed = parse_opportunity_id(opportunity_id, namespace)
        if parsed is None:
            continue
        day, sequence = parsed
        starts = [ts for ts in (_row_start(row) for row in members) if ts is not None]
        ends = [ts for ts in (_row_end(row) for row in members) if ts is not None]
        start_ts = min(starts) if starts else None
        end_ts = max(ends) if ends else start_ts
        sides = sorted({_normal_side(row.get("expected_side") or row.get("side")) for row in members} - {""})
        side = sides[0] if len(sides) == 1 else ";".join(sides)
        annotations: list[str] = []
        aliases: list[str] = []
        actions: list[str] = []
        moves: list[float] = []
        for row in members:
            for annotation_id in str(row.get("annotation_ids") or row.get("annotation_id") or "").split(";"):
                if annotation_id and not annotation_id.startswith("__identity_") and annotation_id not in annotations:
                    annotations.append(annotation_id)
            for alias in ";".join(
                [
                    str(row.get("legacy_opportunity_id") or ""),
                    str(row.get("opportunity_aliases") or ""),
                ]
            ).split(";"):
                if alias and alias not in aliases:
                    aliases.append(alias)
            for action in str(row.get("actual_bot_action") or "").split(";"):
                if action and action not in actions:
                    actions.append(action)
            try:
                moves.append(float(row.get("expected_move_bps") or 0.0))
            except (TypeError, ValueError):
                pass
        computed_alias = legacy_opportunity_id(side, start_ts)
        if computed_alias and computed_alias not in aliases:
            aliases.append(computed_alias)
        registry.append(
            {
                "opportunity_id": opportunity_id,
                "opportunity_code": short_opportunity_id(opportunity_id),
                "opportunity_day": day,
                "opportunity_number": str(sequence),
                "expected_side": side,
                "start_iso": _local_iso(start_ts),
                "end_iso": _local_iso(end_ts),
                "onset_epoch": str(start_ts or ""),
                "end_epoch": str(end_ts or ""),
                "annotation_ids": ";".join(annotations),
                "legacy_opportunity_id": aliases[0] if aliases else "",
                "opportunity_aliases": ";".join(aliases),
                "expected_move_bps": str(max(moves)) if moves else "",
                "actual_bot_action": ";".join(actions),
                "source": "canonical_opportunity_identity_registry",
            }
        )
    return sorted(
        registry,
        key=lambda row: (
            row.get("opportunity_day", ""),
            int(row.get("opportunity_number", "0") or 0),
        ),
    )


def opportunity_identity_issues(
    rows: Sequence[Mapping[str, object]],
    namespace: str,
    *,
    merge_gap_seconds: float = 10 * 60,
) -> list[str]:
    """Return fail-closed integrity violations for canonical wave identities."""
    issues: list[str] = []
    grouped: dict[str, list[Mapping[str, object]]] = defaultdict(list)
    alias_owner: dict[str, str] = {}
    annotation_owner: dict[str, str] = {}
    sequence_owner: dict[tuple[str, int], str] = {}
    for row in rows:
        opportunity_id = str(row.get("opportunity_id") or "")
        parsed = parse_opportunity_id(opportunity_id, namespace)
        if parsed is None:
            issues.append(f"missing_or_invalid_id:{row.get('annotation_id') or row.get('legacy_opportunity_id') or '?'}")
            continue
        day, _sequence = parsed
        if format_opportunity_id(namespace, day, _sequence) != opportunity_id:
            issues.append(f"noncanonical_format:{opportunity_id}")
        prior_sequence = sequence_owner.setdefault((day, _sequence), opportunity_id)
        if prior_sequence != opportunity_id:
            issues.append(
                f"duplicate_sequence:{day}:{_sequence}:{prior_sequence}:{opportunity_id}"
            )
        declared_day_raw = str(row.get("opportunity_day") or "").strip()
        declared_day = normalize_opportunity_day(declared_day_raw)
        if declared_day_raw and not declared_day:
            issues.append(f"invalid_declared_day:{opportunity_id}:{declared_day_raw}")
        if declared_day and declared_day != day:
            issues.append(f"date_mismatch:{opportunity_id}:declared:{declared_day}")
        start_value = (
            row.get("start_iso")
            or row.get("start_ts")
            or row.get("onset_epoch")
        )
        start_day = normalize_opportunity_day(start_value)
        if start_day and start_day != day:
            issues.append(f"date_mismatch:{opportunity_id}:start:{start_day}")
        start_ts = _row_start(row)
        end_ts = _row_end(row)
        if start_ts is None or end_ts is None:
            issues.append(f"missing_lifecycle:{opportunity_id}")
        elif end_ts < start_ts:
            issues.append(f"reversed_lifecycle:{opportunity_id}")
        side = _normal_side(row.get("expected_side") or row.get("side"))
        if side not in {"buy", "sell"}:
            issues.append(f"invalid_side:{opportunity_id}:{side or '?'}")
        grouped[opportunity_id].append(row)
        for alias in ";".join(
            [
                str(row.get("legacy_opportunity_id") or ""),
                str(row.get("opportunity_aliases") or ""),
            ]
        ).split(";"):
            if not alias:
                continue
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
        sides = {_normal_side(row.get("expected_side") or row.get("side")) for row in members} - {""}
        if len(sides) != 1:
            issues.append(f"side_conflict:{opportunity_id}:{','.join(sorted(sides))}")
        intervals = sorted(
            (start, end)
            for start, end in ((_row_start(row), _row_end(row)) for row in members)
            if start is not None and end is not None and end >= start
        )
        if intervals:
            current_end = intervals[0][1]
            for start, end in intervals[1:]:
                if start > current_end + float(merge_gap_seconds):
                    issues.append(f"disjoint_lifecycle:{opportunity_id}")
                    break
                current_end = max(current_end, end)
    return sorted(set(issues))


def _normal_side(value: object) -> str:
    text = str(value or "").strip().lower()
    if text in {"long", "buy", "bid"}:
        return "buy"
    if text in {"short", "sell", "ask"}:
        return "sell"
    return text


def _parse_ts(value: object) -> float | None:
    if isinstance(value, datetime):
        try:
            # A miner timestamp without an offset is market-local, never host-
            # local.  This keeps identity dates stable on non-Pacific workers.
            dt = value.replace(tzinfo=OPPORTUNITY_TIMEZONE) if value.tzinfo is None else value
            timestamp = dt.timestamp()
            return timestamp if math.isfinite(timestamp) else None
        except Exception:
            return None
    try:
        text = str(value or "").strip()
        if not text:
            return None
        timestamp = float(text)
        return timestamp if math.isfinite(timestamp) else None
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=OPPORTUNITY_TIMEZONE)
            timestamp = dt.timestamp()
            return timestamp if math.isfinite(timestamp) else None
        except Exception:
            return None


def _row_start(row: Mapping[str, object]) -> float | None:
    return _parse_ts(
        row.get("_start_ts")
        or row.get("start_ts")
        or row.get("start_iso")
        or row.get("onset_epoch")
    )


def _row_end(row: Mapping[str, object]) -> float | None:
    value = _parse_ts(
        row.get("_end_ts")
        or row.get("end_ts")
        or row.get("end_iso")
        or row.get("end_epoch")
    )
    return value if value is not None else _row_start(row)


def _local_iso(value: object) -> str:
    ts = _parse_ts(value)
    return (
        datetime.fromtimestamp(ts, tz=OPPORTUNITY_TIMEZONE).isoformat(timespec="seconds")
        if ts is not None
        else ""
    )


def _interval_distance(
    start: float,
    end: float,
    group_start: object,
    group_end: object,
) -> float:
    if group_start is None or group_end is None:
        return float("inf")
    left = float(group_start)
    right = float(group_end)
    if end < left:
        return left - end
    if start > right:
        return start - right
    return 0.0


def _expand_group(group: dict[str, object], start: object, end: object) -> None:
    if start is not None:
        group["start"] = min(float(group["start"]), float(start)) if group.get("start") is not None else float(start)
    if end is not None:
        group["end"] = max(float(group["end"]), float(end)) if group.get("end") is not None else float(end)
