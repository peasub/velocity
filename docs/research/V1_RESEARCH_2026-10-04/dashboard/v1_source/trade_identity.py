#!/usr/bin/env python3
"""Canonical trade lifecycle identities shared by runtime and offline readers.

The full identifier (for example ``kucoin_bot_V8.21-T003``) is the authority.
Short labels such as ``T003`` are display-only.  Legacy ledgers are assigned
deterministic identifiers from the complete version history before consumers
apply time-range filters.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Iterable, Mapping, MutableMapping, Sequence


_TRADE_ID_RE = re.compile(r"^(?P<namespace>.+)-T(?P<sequence>[0-9]{3,})$")
_QTY_RE = re.compile(r"(?:^|[| ;])(?:qty|deal)=([0-9.]+)")
_ORDER_RE = re.compile(r"(?:^|[| ;])(?:order_id|id)=([^| ;]+)")


def format_trade_id(namespace: str, sequence: int) -> str:
    """Return the globally unique, version-scoped canonical trade ID."""
    ns = str(namespace or "").strip()
    seq = int(sequence)
    if not ns or seq <= 0:
        return ""
    return f"{ns}-T{seq:03d}"


def parse_trade_id(value: object, namespace: str | None = None) -> int | None:
    """Return the sequence for a valid canonical ID, else ``None``."""
    match = _TRADE_ID_RE.fullmatch(str(value or "").strip())
    if match is None:
        return None
    if namespace is not None and match.group("namespace") != str(namespace):
        return None
    try:
        sequence = int(match.group("sequence"))
    except (TypeError, ValueError):
        return None
    return sequence if sequence > 0 else None


def short_trade_id(value: object) -> str:
    """Return ``T003`` from a canonical ID, preserving unknown values."""
    text = str(value or "").strip()
    match = _TRADE_ID_RE.fullmatch(text)
    return f"T{int(match.group('sequence')):03d}" if match else text


def _float(value: object) -> float:
    try:
        return float(value if value not in (None, "") else 0.0)
    except (TypeError, ValueError):
        return 0.0


def _qty(row: Mapping[str, object]) -> float | None:
    match = _QTY_RE.search(str(row.get("notes", "") or ""))
    try:
        return float(match.group(1)) if match else None
    except (TypeError, ValueError):
        return None


def _order_id(row: Mapping[str, object]) -> str:
    explicit = str(row.get("exchange_order_id", "") or "").strip()
    if explicit:
        return explicit
    match = _ORDER_RE.search(str(row.get("notes", "") or ""))
    return match.group(1) if match else ""


def _matches_lifecycle(row: Mapping[str, object], opened: Mapping[str, object]) -> bool:
    """Conservative fallback matcher used only when a persisted ID is absent."""
    side = str(row.get("side", "") or "").strip().lower()
    open_side = str(opened.get("side", "") or "").strip().lower()
    if side and open_side and side != open_side:
        return False
    worker = str(row.get("worker_tag", "") or "").strip()
    open_worker = str(opened.get("worker_tag", "") or "").strip()
    if worker and open_worker and worker != open_worker:
        return False
    px = str(row.get("entry_px", "") or "").strip()
    open_px = str(opened.get("entry_px", "") or "").strip()
    if px and open_px:
        try:
            if abs(float(px) - float(open_px)) > 0.0001:
                return False
        except (TypeError, ValueError):
            if px != open_px:
                return False
    return _float(opened.get("ts")) <= _float(row.get("ts"))


def canonicalize_ledger_rows(
    rows: Sequence[Mapping[str, object]],
    namespace: str,
) -> list[dict[str, object]]:
    """Attach stable IDs to complete-version ledger rows.

    Persisted IDs always win.  Missing legacy IDs are allocated in chronological
    ``ENTRY_TAKEN`` order and propagated to TP/exit rows with the legacy matcher.
    The input is never mutated and the original row order is preserved.
    """
    copied = [dict(row) for row in rows]
    ordered = sorted(enumerate(copied), key=lambda item: (_float(item[1].get("ts")), item[0]))
    high_water = 0
    used: set[int] = set()
    open_trades: list[dict[str, object]] = []

    for _, row in ordered:
        event = str(row.get("event", "") or "").strip()
        persisted = str(row.get("trade_id", "") or row.get("trade_code", "") or "").strip()
        sequence = parse_trade_id(persisted, namespace)

        if event == "ENTRY_TAKEN":
            if sequence is None or sequence in used:
                sequence = high_water + 1
                while sequence in used:
                    sequence += 1
                persisted = format_trade_id(namespace, sequence)
            high_water = max(high_water, sequence)
            used.add(sequence)
            row["trade_id"] = persisted
            row["trade_code"] = persisted
            row["trade_number"] = sequence
            row["exchange_order_id"] = _order_id(row)
            open_trades.append(
                {
                    "trade_id": persisted,
                    "trade_number": sequence,
                    "entry": row,
                    "entry_qty": _qty(row),
                    "closed_qty": 0.0,
                }
            )
            continue

        if event not in {"TP_FILL", "EXIT_DONE"}:
            continue

        match: dict[str, object] | None = None
        if sequence is not None:
            for candidate in reversed(open_trades):
                if candidate["trade_id"] == persisted:
                    match = candidate
                    break
        if match is None:
            for candidate in reversed(open_trades):
                if _matches_lifecycle(row, candidate["entry"]):
                    match = candidate
                    break
        if match is None:
            continue

        row["trade_id"] = match["trade_id"]
        row["trade_code"] = match["trade_id"]
        row["trade_number"] = match["trade_number"]
        row["exchange_order_id"] = _order_id(row)
        if event == "TP_FILL":
            match["closed_qty"] = float(match["closed_qty"]) + float(_qty(row) or 0.0)
            entry_qty = match.get("entry_qty")
            if entry_qty and float(match["closed_qty"]) >= 0.9 * float(entry_qty):
                open_trades.remove(match)
        else:
            open_trades.remove(match)

    return copied


def inspect_trade_identity_state(path: Path, namespace: str) -> dict[str, object]:
    """Return canonical rows, high-water, and currently open trade IDs."""
    if not path.exists():
        return {"rows": [], "high_water": 0, "open_trade_ids": []}
    try:
        with path.open("r", newline="", encoding="utf-8") as fp:
            rows = canonicalize_ledger_rows(list(csv.DictReader(fp)), namespace)
    except Exception:
        return {"rows": [], "high_water": 0, "open_trade_ids": []}
    high_water = max((parse_trade_id(row.get("trade_id"), namespace) or 0 for row in rows), default=0)
    opened: dict[str, dict[str, float | None]] = {}
    for row in rows:
        trade_id = str(row.get("trade_id", "") or "")
        event = str(row.get("event", "") or "")
        if not trade_id:
            continue
        if event == "ENTRY_TAKEN":
            opened[trade_id] = {"entry_qty": _qty(row), "closed_qty": 0.0}
        elif event == "EXIT_DONE":
            opened.pop(trade_id, None)
        elif event == "TP_FILL" and trade_id in opened:
            lifecycle = opened[trade_id]
            lifecycle["closed_qty"] = float(lifecycle.get("closed_qty") or 0.0) + float(_qty(row) or 0.0)
            entry_qty = lifecycle.get("entry_qty")
            if entry_qty and float(lifecycle["closed_qty"] or 0.0) >= 0.9 * float(entry_qty):
                opened.pop(trade_id, None)
    return {"rows": rows, "high_water": high_water, "open_trade_ids": list(opened)}


def ensure_active_trade_id(
    state: object,
    ledger_path: Path,
    namespace: str,
    *,
    exchange_order_id: str = "",
    side: str = "",
    entry_px: object = "",
    opening: bool = True,
) -> str:
    """Recover or allocate exactly one version-scoped ID for an active fill."""
    info = inspect_trade_identity_state(Path(ledger_path), namespace)
    ledger_high = int(info.get("high_water") or 0)
    state_namespace = str(getattr(state, "trade_id_namespace", "") or "")
    if state_namespace != namespace:
        setattr(state, "trade_id_namespace", namespace)
        setattr(state, "trade_sequence", ledger_high)
        setattr(state, "active_trade_id", "")

    active = str(getattr(state, "active_trade_id", "") or "")
    if parse_trade_id(active, namespace) is not None:
        setattr(
            state,
            "trade_sequence",
            max(int(getattr(state, "trade_sequence", 0) or 0), ledger_high, parse_trade_id(active, namespace) or 0),
        )
        return active

    rows = list(info.get("rows") or [])
    order_id = str(exchange_order_id or "").strip()
    if order_id:
        for row in reversed(rows):
            if row.get("event") == "ENTRY_TAKEN" and str(row.get("exchange_order_id", "") or "") == order_id:
                active = str(row.get("trade_id", "") or "")
                break
    if not active:
        open_ids = set(str(value) for value in (info.get("open_trade_ids") or []))
        for row in reversed(rows):
            if row.get("event") != "ENTRY_TAKEN" or str(row.get("trade_id", "") or "") not in open_ids:
                continue
            if side and str(row.get("side", "") or "").lower() != str(side).lower():
                continue
            if entry_px not in (None, "") and row.get("entry_px") not in (None, ""):
                try:
                    if abs(float(row.get("entry_px")) - float(entry_px)) > 0.0001:
                        continue
                except (TypeError, ValueError):
                    continue
            active = str(row.get("trade_id", "") or "")
            break

    if not active and opening:
        sequence = max(int(getattr(state, "trade_sequence", 0) or 0), ledger_high) + 1
        active = format_trade_id(namespace, sequence)
    if active:
        sequence = parse_trade_id(active, namespace) or ledger_high
        setattr(state, "trade_id_namespace", namespace)
        setattr(state, "trade_sequence", max(int(getattr(state, "trade_sequence", 0) or 0), sequence, ledger_high))
        setattr(state, "active_trade_id", active)
    return active


def ledger_has_event(
    path: Path,
    namespace: str,
    trade_id: str,
    event: str,
    exchange_order_id: str = "",
) -> bool:
    """Return whether the canonical lifecycle already contains this event."""
    info = inspect_trade_identity_state(Path(path), namespace)
    order_id = str(exchange_order_id or "").strip()
    for row in info.get("rows") or []:
        if str(row.get("trade_id", "") or "") != str(trade_id or ""):
            continue
        if str(row.get("event", "") or "") != str(event or ""):
            continue
        if order_id and str(row.get("exchange_order_id", "") or "") != order_id:
            continue
        return True
    return False
