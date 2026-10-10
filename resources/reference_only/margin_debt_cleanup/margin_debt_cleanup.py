"""[DAILY AUDIT FIX] Reconcile idle isolated-margin debt before another entry.

Only the running bot calls this service. It never buys assets, cancels orders,
or treats an ambiguous repayment submission as safe to retry.
"""
from __future__ import annotations

import asyncio
from decimal import Decimal, InvalidOperation, ROUND_DOWN
import fcntl
import json
import math
import os
from pathlib import Path
import time
from typing import Any
import uuid

from release_startup_guard import collect_read_only_exchange_truth
from durable_json import write_json as _write

SCHEMA = "margin.debt_cleanup.v1"
PENDING = {"SUBMITTING", "SUBMITTED", "UNKNOWN"}
PHASES = PENDING | {"CONFIRMED", "REJECTED"}
ZERO = Decimal("0")
QUANTUM = Decimal("0.00000001")


def _decimal(value: Any) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError("missing_or_boolean_amount")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("invalid_amount") from exc
    if not result.is_finite() or result < ZERO:
        raise ValueError("invalid_amount")
    return result


def local_blocker(st: Any, now: float) -> str:
    if getattr(st, "_state_load_error", "") or getattr(st, "_state_write_error", ""):
        return "state_persistence_unproven"
    if getattr(st, "mode", None) != "FLAT":
        return "not_flat"
    if _decimal(getattr(st, "position_qty", None)) != ZERO:
        return "local_position"
    if any(getattr(st, name, None) is not None for name in
           ("entry_order", "exit_order", "tp1_order", "tp2_order")):
        return "tracked_order"
    if type(getattr(st, "exit_inflight", None)) is not bool:
        return "invalid_exit_inflight"
    if st.exit_inflight:
        return "exit_inflight"
    if getattr(st, "pause_reason", ""):
        return "pause_reason"
    if getattr(st, "halt_reason", ""):
        return "halt_reason"
    if getattr(st, "ghost_exit_order_id", ""):
        return "ghost_exit"
    for name in ("ghost_exit_guard_until", "order_ops_degraded_until"):
        value = float(getattr(st, name, 0))
        if not math.isfinite(value) or value < 0:
            return "invalid_" + name
        if value > now:
            return name
    return ""


def repayment_plan(truth: dict, cfg: Any, *, require_funding: bool = True) -> tuple[str, Decimal] | None:
    """Require unchanged order scope and economically flat base exposure."""
    if (truth.get("query_ok") is not True or truth.get("symbol") != "ETH-USDT"
            or truth.get("account_mode") != "margin"
            or truth.get("margin_isolated") is not True
            or truth.get("order_query_trade_type") != "MARGIN_ISOLATED_TRADE"):
        raise ValueError("unproven_account_scope")
    blockers = truth.get("blockers")
    if not isinstance(blockers, list) or set(blockers) - {
        "material_base_liability", "material_quote_liability"
    }:
        raise ValueError("exchange_blocker")
    if any(type(truth.get(name)) is not int or truth[name] != 0
           for name in ("open_orders", "stop_orders", "oco_orders")):
        raise ValueError("exchange_order")
    if truth.get("margin_symbol_active") is not False or truth.get("order_truth_changed") is not False:
        raise ValueError("order_truth_changed")
    if _decimal(truth.get("base_notional_quote")) >= _decimal(cfg.position_close_notional_usd):
        raise ValueError("base_exposure")
    plans = []
    for currency, free_key, total_key, debt_key in (
        ("ETH", "base_free_qty", "base_total_qty", "base_liability_qty"),
        ("USDT", "quote_free_qty", "quote_total_qty", "quote_liability"),
    ):
        free, total, debt = (_decimal(truth.get(k)) for k in (free_key, total_key, debt_key))
        if free > total:
            raise ValueError("free_exceeds_total")
        amount = min(free, debt).quantize(QUANTUM, rounding=ROUND_DOWN)
        if amount > ZERO:
            plans.append((currency, amount))
    if plans:
        return plans[0]
    if blockers and require_funding:
        raise ValueError("unfunded_material_liability")
    return None


def _read(path: Path) -> dict | None:
    if path.is_symlink():
        raise ValueError("journal_symlink")
    if not path.exists():
        return None
    record = json.loads(path.read_text())
    if (not isinstance(record, dict) or record.get("schema") != SCHEMA
            or record.get("symbol") != "ETH-USDT" or record.get("phase") not in PHASES
            or record.get("currency") not in ("ETH", "USDT")
            or _decimal(record.get("amount")) <= ZERO):
        raise ValueError("journal_invalid")
    return record


async def _truth(cli: Any, cfg: Any) -> dict:
    # Timed-out reads may finish in their worker thread; no read submits money.
    return await asyncio.wait_for(collect_read_only_exchange_truth(cli, cfg), timeout=25)


def _set_status(st: Any, reason: str, *, delay: float = 0) -> None:
    st._margin_debt_cleanup_reason = reason
    st._margin_debt_cleanup_retry_at = time.time() + delay


async def _resolve(cli: Any, cfg: Any, st: Any, path: Path, record: dict) -> bool:
    order_no = record.get("order_no")
    if not isinstance(order_no, str) or not order_no:
        # This API has no client idempotency key. Absence from a history page
        # cannot prove a timed-out submission will never settle later.
        _set_status(st, "ambiguous_submission_requires_reconciliation", delay=30)
        return False
    response = await asyncio.to_thread(
        cli._request, "GET", "/api/v3/margin/repay",
        params={"currency": record["currency"], "symbol": "ETH-USDT", "isIsolated": "true",
                "orderNo": order_no, "currentPage": 1, "pageSize": 100},
        max_attempts=1, request_timeout=10,
    )
    data = response.get("data") if isinstance(response, dict) else None
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError("repay_history_shape")
    items = data["items"]
    if (data.get("currentPage") != 1 or data.get("totalPage") not in (0, 1)
            or data.get("totalNum") != len(items) or len(items) > 1):
        raise ValueError("repay_history_incomplete")
    if not items:
        _set_status(st, "repayment_history_pending", delay=5)
        return False
    item = items[0]
    if (not isinstance(item, dict) or item.get("orderNo") != order_no
            or item.get("currency") != record["currency"] or item.get("symbol") != "ETH-USDT"):
        raise ValueError("repay_history_identity")
    status = item.get("status")
    if status != "SUCCESS":
        # Even a rejection is terminal only when the exact order says FAILED.
        if status == "FAILED":
            _write(path, dict(record, phase="REJECTED", terminal_history=item))
        _set_status(st, "repayment_" + str(status).lower(), delay=30)
        return False
    size = _decimal(item.get("size"))
    principal, interest = _decimal(item.get("principal")), _decimal(item.get("interest"))
    if size <= ZERO or size > _decimal(record["amount"]) or principal + interest != size:
        raise ValueError("repay_history_amount")
    truth = await _truth(cli, cfg)
    # [DAILY AUDIT FIX][RNA-M03] Confirm this exact settled request even when
    # another residual loan is unfunded; that loan still blocks the next entry.
    repayment_plan(truth, cfg, require_funding=False)
    if local_blocker(st, time.time()):
        raise ValueError("local_state_changed")
    prefix = "base" if record["currency"] == "ETH" else "quote"
    free_after = _decimal(truth[prefix + "_free_qty"])
    if free_after > _decimal(record["free_before"]) - size:
        raise ValueError("repayment_balance_not_settled")
    debt_after = _decimal(truth["base_liability_qty" if prefix == "base" else "quote_liability"])
    if debt_after >= _decimal(record["debt_before"]):
        raise ValueError("repayment_liability_not_settled")
    _write(path, dict(record, phase="CONFIRMED", terminal_history=item, confirmed_ts=time.time()))
    st.force_bal_refresh = True
    _set_status(st, "repayment_confirmed_refresh_snapshot")
    return False  # Recollect the candidate using a subsequent account snapshot.


async def service_flat_margin_debt(
    cli: Any, cfg: Any, st: Any, snapshot: Any, *, force: bool = False,
    journal_path: Path | None = None,
) -> bool:
    """True means entry may continue; False retains normal entry containment."""
    if journal_path is None:
        from logger import LOG
        journal_path = LOG.base_dir / "margin_debt_cleanup.json"
    path = Path(journal_path)
    fd = None
    try:
        record = _read(path)
        pending = bool(record and record["phase"] in PENDING)
        enabled = getattr(cfg, "margin_debt_cleanup_enable", False)
        if type(enabled) is not bool:
            raise ValueError("invalid_cleanup_enable")
        if not enabled and not pending:
            return True
        if getattr(cfg, "account_mode", None) != "margin" or getattr(cfg, "margin_isolated", None) is not True:
            raise ValueError("cleanup_requires_isolated_margin")
        reason = local_blocker(st, time.time())
        if reason:
            _set_status(st, reason)
            return False
        if time.time() < float(getattr(st, "_margin_debt_cleanup_retry_at", 0)):
            return False
        if not force and not pending:
            base_debt = _decimal(getattr(snapshot, "b_liab", None))
            quote_debt = _decimal(getattr(snapshot, "q_liab", None))
            if base_debt == ZERO and quote_debt == ZERO:
                return True
            base_free = _decimal(getattr(snapshot, "b_free", None))
            quote_free = _decimal(getattr(snapshot, "q_free", None))
            if (min(base_free, base_debt) < QUANTUM and min(quote_free, quote_debt) < QUANTUM
                    and base_debt * _decimal(getattr(snapshot, "px", None)) < _decimal(cfg.dust_notional_usd)
                    and quote_debt < _decimal(cfg.dust_notional_usd)):
                return True
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path.with_suffix(".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            _set_status(st, "cleanup_in_progress")
            return False
        record = _read(path)
        if record and record["phase"] in PENDING:
            return await _resolve(cli, cfg, st, path, record)
        truth = await _truth(cli, cfg)
        plan = repayment_plan(truth, cfg)
        if local_blocker(st, time.time()):
            raise ValueError("local_state_changed")
        if plan is None:
            _set_status(st, "ready")
            return True
        if not enabled:
            _set_status(st, "cleanup_disabled")
            return False
        currency, amount = plan
        prefix = "base" if currency == "ETH" else "quote"
        record = dict(schema=SCHEMA, phase="SUBMITTING", operation_id=uuid.uuid4().hex,
                      symbol="ETH-USDT", currency=currency, amount=format(amount, "f"),
                      free_before=truth[prefix + "_free_qty"],
                      debt_before=truth["base_liability_qty" if currency == "ETH" else "quote_liability"],
                      requested_ts=time.time())
        _write(path, record)
        # A cancelled coroutine or process crash leaves SUBMITTING on disk.
        # A restart must reconcile it and cannot send a duplicate request.
        try:
            response = await asyncio.to_thread(cli.repay_isolated_margin, "ETH-USDT", currency, amount)
        except Exception as exc:
            _write(path, dict(record, phase="UNKNOWN", error_type=type(exc).__name__))
            _set_status(st, "ambiguous_submission_requires_reconciliation", delay=30)
            return False
        data = response.get("data") if isinstance(response, dict) else None
        if not isinstance(data, dict) or not isinstance(data.get("orderNo"), str) or not data["orderNo"]:
            _set_status(st, "ambiguous_submission_requires_reconciliation", delay=30)
            return False
        record = dict(record, phase="SUBMITTED", order_no=data["orderNo"])
        _write(path, record)
        st.force_bal_refresh = True
        _set_status(st, "repayment_submitted")
        return False
    except (ValueError, TypeError, OSError, RuntimeError, KeyError, AttributeError, ArithmeticError, asyncio.TimeoutError) as exc:
        _set_status(st, "cleanup_unproven:" + type(exc).__name__, delay=15)
        return False
    finally:
        if fd is not None:
            os.close(fd)
