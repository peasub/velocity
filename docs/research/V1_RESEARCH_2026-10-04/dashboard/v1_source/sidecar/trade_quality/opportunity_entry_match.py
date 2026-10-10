#!/usr/bin/env python3
"""Offline opportunity-to-entry timing labels shared by report/ML sidecars.

These matches are retrospective outcome metadata. They must never be promoted
as live entry features because the miner window is only known after the move.
"""

from __future__ import annotations

import csv
from datetime import datetime
import math
from pathlib import Path
from typing import Mapping, Sequence

from opportunity_identity import (
    OPPORTUNITY_TIMEZONE,
    canonicalize_opportunity_rows,
    legacy_opportunity_id,
    opportunity_identity_issues,
    parse_opportunity_id,
    short_opportunity_id,
)


LEGACY_MATCH_RULE = "same_side_cluster_overlap_else_post_window_le_3h_v1"
MATCH_RULE = (
    "same_side_temporal_else_opposed_entry_active_else_"
    "same_side_post_window_le_3h_v2"
)
ML_ROLE = "offline_outcome_metadata_not_live_feature"
MAX_POST_WINDOW_SECONDS = 3 * 60 * 60


def normal_side(value: object) -> str:
    text = str(value or "").strip().lower()
    if text in {"long", "buy", "bid"}:
        return "buy"
    if text in {"short", "sell", "ask"}:
        return "sell"
    return text


def parse_ts(value: object) -> float | None:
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


def read_opportunity_rows(path: Path, *, namespace: str | None = None) -> list[dict[str, str]]:
    # [DAILY AUDIT FIX] The current annotations file is a ranked snapshot.  Its
    # sibling registry is monotonic by annotation ID, so a miner refresh cannot
    # erase a trade/ML lineage window that was already observed.
    candidates = [path]
    if path.name == "daily_opportunity_annotations.csv":
        candidates.append(path.with_name("daily_opportunity_registry.csv"))
    by_id: dict[str, dict[str, str]] = {}
    for candidate in candidates:
        if not candidate.exists():
            continue
        try:
            with candidate.open("r", newline="", encoding="utf-8") as fp:
                reader = csv.DictReader(fp)
                fieldnames = list(reader.fieldnames or [])
                fields = set(fieldnames)
                if len(fieldnames) != len(fields) or not {
                    "annotation_id", "start_iso", "end_iso", "expected_side"
                }.issubset(fields):
                    raise ValueError(f"unexpected opportunity annotation header: {fieldnames}")
                seen_in_file: set[str] = set()
                for line_no, row in enumerate(reader, start=2):
                    if None in row:
                        raise ValueError("opportunity annotation row has extra columns")
                    item = dict(row)
                    key = str(item.get("annotation_id", "") or "")
                    if not key or not str(item.get("start_iso", "") or "").strip() or not str(
                        item.get("end_iso", "") or ""
                    ).strip() or normal_side(item.get("expected_side")) not in {"buy", "sell"}:
                        raise ValueError(f"blank/invalid required annotation value at line {line_no}")
                    if key in seen_in_file:
                        raise ValueError(f"duplicate annotation identity: {key}")
                    seen_in_file.add(key)
                    prior = by_id.get(key)
                    if prior is not None:
                        prior_id = str(prior.get("opportunity_id", "") or "")
                        item_id = str(item.get("opportunity_id", "") or "")
                        prior_start = parse_ts(prior.get("start_iso"))
                        item_start = parse_ts(item.get("start_iso"))
                        if (
                            (prior_id and item_id and prior_id != item_id)
                            or normal_side(prior.get("expected_side")) != normal_side(item.get("expected_side"))
                            or prior_start is None
                            or item_start is None
                            or abs(prior_start - item_start) > 0.001
                        ):
                            raise ValueError(f"conflicting annotation identity: {key}")
                    # The durable registry is read after the current snapshot
                    # and is authoritative during the miner's multi-file atomic
                    # refresh.  Measurement-field differences are expected.
                    by_id[key] = item
        except Exception as exc:
            raise RuntimeError(f"cannot safely read opportunity lineage {candidate}: {exc}") from exc

    ns = namespace or path.parent.name
    anchors: list[dict[str, str]] = []
    identity_path = path.with_name("opportunity_identity_registry.csv")
    if identity_path.exists():
        try:
            with identity_path.open("r", newline="", encoding="utf-8") as fp:
                reader = csv.DictReader(fp)
                fieldnames = list(reader.fieldnames or [])
                fields = set(fieldnames)
                if len(fieldnames) != len(fields) or not {
                    "opportunity_id", "expected_side", "onset_epoch", "end_epoch"
                }.issubset(fields):
                    raise ValueError(f"unexpected canonical identity header: {fieldnames}")
                seen_identity_ids: set[str] = set()
                for line_no, row in enumerate(reader, start=2):
                    if None in row:
                        raise ValueError("canonical opportunity row has extra columns")
                    identity = dict(row)
                    opportunity_id = str(identity.get("opportunity_id", "") or "")
                    if (
                        not opportunity_id
                        or normal_side(identity.get("expected_side")) not in {"buy", "sell"}
                        or not str(identity.get("onset_epoch", "") or "").strip()
                        or not str(identity.get("end_epoch", "") or "").strip()
                    ):
                        raise ValueError(f"blank/invalid canonical value at line {line_no}")
                    if opportunity_id in seen_identity_ids:
                        raise ValueError(f"duplicate canonical opportunity identity: {opportunity_id}")
                    seen_identity_ids.add(opportunity_id)
                    anchors.append(identity)
        except Exception as exc:
            raise RuntimeError(f"cannot safely read canonical opportunities {identity_path}: {exc}") from exc

    link_path = path.with_name("trade_opportunity_links.csv")
    if link_path.exists():
        try:
            with link_path.open("r", newline="", encoding="utf-8") as fp:
                reader = csv.DictReader(fp)
                fieldnames = list(reader.fieldnames or [])
                fields = set(fieldnames)
                if len(fieldnames) != len(fields) or not {
                    "trade_id", "opportunity_id", "expected_side", "onset_epoch", "end_epoch"
                }.issubset(fields):
                    raise ValueError(f"unexpected trade/opportunity link header: {fieldnames}")
                seen_trade_ids: set[str] = set()
                for line_no, link in enumerate(reader, start=2):
                    if None in link:
                        raise ValueError("trade/opportunity link row has extra columns")
                    trade_id = str(link.get("trade_id", "") or "")
                    if (
                        not trade_id
                        or not str(link.get("opportunity_id", "") or "").strip()
                        or normal_side(link.get("expected_side")) not in {"buy", "sell"}
                        or not str(link.get("onset_epoch", "") or "").strip()
                        or not str(link.get("end_epoch", "") or "").strip()
                    ):
                        raise ValueError(f"blank/invalid trade opportunity value at line {line_no}")
                    if trade_id and trade_id in seen_trade_ids:
                        raise ValueError(f"duplicate trade/opportunity link: {trade_id}")
                    if trade_id:
                        seen_trade_ids.add(trade_id)
                    stored_id = str(link.get("opportunity_id", "") or "")
                    legacy_id = str(link.get("legacy_opportunity_id", "") or "")
                    canonical_id = stored_id if parse_opportunity_id(stored_id, ns) is not None else ""
                    if stored_id and not canonical_id and not stored_id.startswith("opp_cluster_"):
                        raise ValueError(f"invalid persisted opportunity link ID: {stored_id}")
                    stored_code = str(link.get("opportunity_code", "") or "")
                    if canonical_id and stored_code and stored_code != short_opportunity_id(canonical_id):
                        raise ValueError(
                            f"opportunity code mismatch at line {line_no}: "
                            f"{stored_code} != {short_opportunity_id(canonical_id)}"
                        )
                    if not legacy_id and stored_id.startswith("opp_cluster_"):
                        legacy_id = stored_id
                    anchors.append(
                        {
                            "opportunity_id": canonical_id,
                            "opportunity_code": str(link.get("opportunity_code", "") or ""),
                            "legacy_opportunity_id": legacy_id,
                            "opportunity_aliases": ";".join(
                                value
                                for value in (
                                    legacy_id,
                                    str(link.get("opportunity_aliases", "") or ""),
                                )
                                if value
                            ),
                            "annotation_ids": str(link.get("annotation_ids", "") or ""),
                            "start_ts": str(link.get("onset_epoch", "") or ""),
                            "end_ts": str(link.get("end_epoch", "") or ""),
                            "expected_side": str(link.get("expected_side", "") or ""),
                            "expected_move_bps": str(link.get("expected_move_bps", "") or ""),
                            "actual_bot_action": str(link.get("actual_bot_action", "") or ""),
                            "source": "trade_opportunity_link_identity_seed",
                            "trade_id": trade_id,
                        }
                    )
        except Exception as exc:
            raise RuntimeError(f"cannot safely read trade/opportunity links {link_path}: {exc}") from exc
    # [DAILY AUDIT FIX] Legacy artifacts are canonicalized from the complete
    # registry before any caller applies a dashboard/report range.  Persisted
    # IDs win; this read-only backfill never rewrites source evidence.
    persisted_rows = [
        row
        for row in [*anchors, *by_id.values()]
        if row.get("opportunity_id")
    ]
    persisted_issues = opportunity_identity_issues(persisted_rows, ns) if persisted_rows else []
    if persisted_issues:
        raise RuntimeError(f"invalid persisted opportunity identities: {persisted_issues[:8]}")
    canonical = canonicalize_opportunity_rows([*anchors, *by_id.values()], ns)
    issues = opportunity_identity_issues(canonical, ns)
    if issues:
        raise RuntimeError(f"invalid canonical opportunity lineage: {issues[:8]}")

    raw_ids = set(by_id)
    result = [row for row in canonical if str(row.get("annotation_id", "") or "") in raw_ids]
    represented = {str(row.get("opportunity_id", "") or "") for row in result}
    # A final trade link can be the only surviving record of an older wave.
    # Return one synthetic member so dashboards/reports keep that lineage.
    for row in canonical[: len(anchors)]:
        opportunity_id = str(row.get("opportunity_id", "") or "")
        if not opportunity_id or opportunity_id in represented:
            continue
        synthetic = dict(row)
        synthetic["annotation_id"] = (
            str(row.get("annotation_ids", "") or "").split(";")[0]
            or str(row.get("legacy_opportunity_id", "") or "")
            or opportunity_id
        )
        start_ts = parse_ts(row.get("start_iso") or row.get("start_ts") or row.get("onset_epoch"))
        end_ts = parse_ts(row.get("end_iso") or row.get("end_ts") or row.get("end_epoch"))
        synthetic["start_iso"] = (
            datetime.fromtimestamp(start_ts, tz=OPPORTUNITY_TIMEZONE).isoformat(timespec="seconds")
            if start_ts is not None
            else ""
        )
        synthetic["end_iso"] = (
            datetime.fromtimestamp(end_ts, tz=OPPORTUNITY_TIMEZONE).isoformat(timespec="seconds")
            if end_ts is not None
            else synthetic["start_iso"]
        )
        result.append(synthetic)
        represented.add(opportunity_id)
    # Normalize every returned lifecycle timestamp through the explicit market
    # timezone.  Downstream pandas readers can then parse the ISO safely even
    # when a legacy miner row omitted its UTC offset.
    for row in result:
        start_ts = parse_ts(row.get("start_iso") or row.get("start_ts") or row.get("onset_epoch"))
        end_ts = parse_ts(row.get("end_iso") or row.get("end_ts") or row.get("end_epoch"))
        if start_ts is not None:
            row["start_iso"] = datetime.fromtimestamp(
                start_ts, tz=OPPORTUNITY_TIMEZONE
            ).isoformat(timespec="seconds")
        if end_ts is not None:
            row["end_iso"] = datetime.fromtimestamp(
                end_ts, tz=OPPORTUNITY_TIMEZONE
            ).isoformat(timespec="seconds")
    return sorted(
        ({str(key): str(value or "") for key, value in row.items()} for row in result),
        key=lambda row: (str(row.get("start_iso", "")), str(row.get("annotation_id", ""))),
    )


def cluster_opportunity_rows(
    opportunities: Sequence[Mapping[str, object]],
    *,
    merge_gap_seconds: float = 10 * 60,
) -> list[dict[str, object]]:
    """Merge adjacent same-side 15m/60m annotations into stable display waves."""
    normalized = []
    for opportunity in opportunities:
        side = normal_side(opportunity.get("expected_side") or opportunity.get("side"))
        start_ts = parse_ts(opportunity.get("_start_ts") or opportunity.get("start_ts") or opportunity.get("start_iso"))
        end_ts = parse_ts(opportunity.get("_end_ts") or opportunity.get("end_ts") or opportunity.get("end_iso"))
        if side not in {"buy", "sell"} or start_ts is None or end_ts is None:
            continue
        if end_ts < start_ts:
            start_ts, end_ts = end_ts, start_ts
        opportunity_id = str(
            opportunity.get("opportunity_id") or opportunity.get("opportunity_code") or ""
        ).strip()
        normalized.append((start_ts, end_ts, side, opportunity_id, opportunity))
    clusters: list[dict[str, object]] = []
    clusters_by_id: dict[str, dict[str, object]] = {}
    for start_ts, end_ts, side, opportunity_id, opportunity in sorted(normalized, key=lambda row: row[0]):
        cluster = clusters_by_id.get(opportunity_id) if opportunity_id else None
        if cluster is not None and cluster["expected_side"] != side:
            raise ValueError(f"canonical opportunity side conflict: {opportunity_id}")
        if cluster is None:
            compatible: list[tuple[float, float, int, dict[str, object]]] = []
            for cluster_index, candidate in enumerate(clusters):
                if candidate["expected_side"] != side:
                    continue
                candidate_ids = set(candidate.get("_opportunity_ids", []))
                if opportunity_id and candidate_ids and opportunity_id not in candidate_ids:
                    continue
                candidate_start = float(candidate["_start_ts"])
                candidate_end = float(candidate["_end_ts"])
                if end_ts < candidate_start:
                    distance = candidate_start - end_ts
                elif start_ts > candidate_end:
                    distance = start_ts - candidate_end
                else:
                    distance = 0.0
                if distance <= merge_gap_seconds:
                    compatible.append(
                        (distance, abs(start_ts - candidate_start), cluster_index, candidate)
                    )
            if compatible:
                cluster = min(compatible, key=lambda item: item[:3])[3]
        if cluster is not None:
            cluster["_start_ts"] = min(float(cluster["_start_ts"]), start_ts)
            cluster["_end_ts"] = max(float(cluster["_end_ts"]), end_ts)
            cluster["members"].append(opportunity)
            if opportunity_id and opportunity_id not in cluster["_opportunity_ids"]:
                cluster["_opportunity_ids"].append(opportunity_id)
            if opportunity_id:
                clusters_by_id[opportunity_id] = cluster
        else:
            cluster = {
                "expected_side": side,
                "_start_ts": start_ts,
                "_end_ts": end_ts,
                "members": [opportunity],
                "_opportunity_ids": [opportunity_id] if opportunity_id else [],
            }
            clusters.append(cluster)
            if opportunity_id:
                clusters_by_id[opportunity_id] = cluster
    clusters.sort(key=lambda cluster: float(cluster["_start_ts"]))
    for cluster in clusters:
        members = cluster.pop("members")
        canonical_ids = list(cluster.pop("_opportunity_ids", []))
        start_ts = float(cluster["_start_ts"])
        member_ids = [str(row.get("annotation_id") or "") for row in members if row.get("annotation_id")]
        moves = []
        actions = []
        legacy_aliases: list[str] = []
        for row in members:
            try:
                moves.append(float(row.get("expected_move_bps") or row.get("best_bps") or 0.0))
            except (TypeError, ValueError):
                pass
            action = str(row.get("actual_bot_action") or row.get("bot_action") or "")
            if action and action not in actions:
                actions.append(action)
            for alias in ";".join(
                [
                    str(row.get("legacy_opportunity_id") or ""),
                    str(row.get("opportunity_aliases") or ""),
                ]
            ).split(";"):
                if alias and alias not in legacy_aliases:
                    legacy_aliases.append(alias)
        legacy_id = legacy_opportunity_id(cluster["expected_side"], start_ts)
        if legacy_id and legacy_id not in legacy_aliases:
            legacy_aliases.append(legacy_id)
        legacy_id = legacy_aliases[0] if legacy_aliases else legacy_id
        opportunity_id = canonical_ids[0] if canonical_ids else legacy_id
        cluster["annotation_id"] = opportunity_id
        cluster["opportunity_id"] = opportunity_id
        cluster["opportunity_code"] = short_opportunity_id(opportunity_id)
        cluster["legacy_opportunity_id"] = legacy_id
        cluster["opportunity_aliases"] = ";".join(legacy_aliases)
        cluster["annotation_ids"] = ";".join(member_ids)
        cluster["expected_move_bps"] = str(max(moves)) if moves else ""
        cluster["actual_bot_action"] = ";".join(actions)
    return clusters


def match_entry_to_opportunity(
    *,
    entry_ts: float,
    side: object,
    opportunities: Sequence[Mapping[str, object]],
    trade_end_ts: float | None = None,
) -> dict[str, object] | None:
    """Return the strongest retrospective timing match, if any.

    [V8.28 FIX 2026-07-22] Direct temporal overlap is market context even when
    its expected side opposes the trade.  Only the weaker post-window fallback
    remains same-side.  These labels stay offline outcome metadata.
    """
    entry_side = normal_side(side)
    if entry_ts <= 0 or entry_side not in {"buy", "sell"}:
        return None
    effective_end = max(entry_ts, float(trade_end_ts or entry_ts))
    temporal: list[
        tuple[Mapping[str, object], float, float, float, float, str]
    ] = []
    post_window: list[
        tuple[Mapping[str, object], float, float, float, float, str]
    ] = []
    for opportunity in cluster_opportunity_rows(opportunities):
        expected_side = normal_side(opportunity.get("expected_side") or opportunity.get("side"))
        if expected_side not in {"buy", "sell"}:
            continue
        start_ts = parse_ts(opportunity.get("_start_ts") or opportunity.get("start_ts") or opportunity.get("start_iso"))
        end_ts = parse_ts(opportunity.get("_end_ts") or opportunity.get("end_ts") or opportunity.get("end_iso"))
        if start_ts is None or end_ts is None:
            continue
        if end_ts < start_ts:
            start_ts, end_ts = end_ts, start_ts
        overlap_seconds = max(0.0, min(effective_end, end_ts) - max(entry_ts, start_ts))
        post_window_seconds = entry_ts - end_ts
        entry_in_window = start_ts <= entry_ts <= end_ts
        # Opposite-side evidence is entry context only if it already existed at
        # admission.  A wave that begins later must not retroactively relabel
        # the entry merely because the position remained open into it.
        if expected_side != entry_side and not entry_in_window:
            continue
        if overlap_seconds > 0:
            match_kind = "trade_overlap"
        elif entry_in_window:
            match_kind = "entry_in_window"
        elif (
            expected_side == entry_side
            and 0 <= post_window_seconds <= MAX_POST_WINDOW_SECONDS
        ):
            match_kind = "post_window_le_3h"
        else:
            continue
        onset_gap_seconds = entry_ts - start_ts
        candidate = (
            opportunity,
            start_ts,
            end_ts,
            onset_gap_seconds,
            overlap_seconds,
            match_kind,
        )
        if match_kind == "post_window_le_3h":
            post_window.append(candidate)
        else:
            temporal.append(candidate)

    def _stable_id(candidate) -> str:
        opportunity = candidate[0]
        return str(
            opportunity.get("opportunity_id")
            or opportunity.get("annotation_id")
            or opportunity.get("legacy_opportunity_id")
            or ""
        )

    if temporal:
        # Direct overlap outranks point-in-window; then prefer more shared time,
        # the nearer onset, and finally a stable identity tie-break.
        best = min(
            temporal,
            key=lambda candidate: (
                -int(
                    normal_side(
                        candidate[0].get("expected_side")
                        or candidate[0].get("side")
                    )
                    == entry_side
                ),
                -int(candidate[5] == "trade_overlap"),
                -candidate[4],
                abs(candidate[3]),
                _stable_id(candidate),
            ),
        )
    elif post_window:
        # This fallback is intentionally same-side and bounded.
        best = min(
            post_window,
            key=lambda candidate: (
                entry_ts - candidate[2],
                abs(candidate[3]),
                _stable_id(candidate),
            ),
        )
    else:
        return None
    opportunity, start_ts, end_ts, onset_gap_seconds, _overlap_seconds, match_kind = best
    return {
        "entry_opportunity_match_id": str(
            opportunity.get("opportunity_id") or opportunity.get("annotation_id") or ""
        ),
        "entry_opportunity_code": str(opportunity.get("opportunity_code") or ""),
        "entry_opportunity_legacy_id": str(opportunity.get("legacy_opportunity_id") or ""),
        "entry_opportunity_aliases": str(opportunity.get("opportunity_aliases") or ""),
        "entry_opportunity_annotation_ids": str(opportunity.get("annotation_ids") or ""),
        "entry_opportunity_expected_side": normal_side(opportunity.get("expected_side")),
        "entry_opportunity_onset_epoch": start_ts,
        "entry_opportunity_end_epoch": end_ts,
        "entry_opportunity_onset_lag_min": round(onset_gap_seconds / 60.0, 3),
        "entry_opportunity_match_kind": match_kind,
        "entry_opportunity_expected_move_bps": str(opportunity.get("expected_move_bps") or ""),
        "entry_opportunity_actual_bot_action": str(opportunity.get("actual_bot_action") or ""),
        "entry_opportunity_match_rule": MATCH_RULE,
        "entry_opportunity_ml_role": ML_ROLE,
    }
