"""[DAILY AUDIT FIX][RNA-B13] Durable accounting for acknowledged exits.

The outbox survives position flattening. It reads exchange facts, commits risk
state once, then publishes the same frozen ledger row until acknowledged. It
never places/cancels orders and does not depend on the ML telemetry switch.
"""
from __future__ import annotations

import asyncio
import csv
import dataclasses
import json
import re
from decimal import Decimal

from ml37_fill_evidence import (
    _ml37_exact_fill_snapshot,
    _ml37_exact_fill_total_qty,
    _ml37_filter_exact_fill_response,
    _ml37_filter_exact_order_settlement,
)

SCHEMA = "exit.accounting.v1"
ZERO = Decimal("0")
# [S193] 64 (was 16). A maker exit that keeps missing re-places TP1/TP2 on every retry, so each attempt
# adds three order ids: V9.52-T005 reached 15 after five retries and its sixth (filled) maker would have
# made 18, so capture failed, protection accounting latched and the bot could not trade for six hours.
MAX_ORDERS = 64


class SettlementPending(ValueError):
    """A code owned by this module, safe for operator diagnostics."""


def _number(value: object, *, positive: bool = False) -> Decimal:
    if value is None or isinstance(value, bool):
        raise SettlementPending("accounting_number_missing")
    result = Decimal(str(value))
    if not result.is_finite() or (positive and result <= ZERO):
        raise SettlementPending("accounting_number_invalid")
    return result


def _identity(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", value):
        raise SettlementPending("accounting_identity_invalid")
    return value


def validate_pending(record: object) -> None:
    """Validate persisted shape; absent legacy records remain compatible."""
    if not isinstance(record, dict):
        raise SettlementPending("pending_exit_accounting_not_object")
    if not record:
        return
    if record.get("schema") != SCHEMA or record.get("phase") not in {"PENDING", "APPLIED"}:
        raise SettlementPending("pending_exit_accounting_schema")
    if record.get("completion_event", "EXIT_DONE_MARKET") not in {
        "EXIT_DONE_MARKET", "EXIT_DONE_POST_MAKER",
    }:
        raise SettlementPending("pending_exit_accounting_completion_event")
    if len(json.dumps(record, allow_nan=False)) > 65536:
        raise SettlementPending("pending_exit_accounting_oversized")
    for name in ("trade_id", "version", "symbol", "market_order_id"):
        _identity(record.get(name))
    if record.get("entry_side") not in {"buy", "sell"}:
        raise SettlementPending("pending_exit_accounting_side")
    if record.get("account_mode") not in {"spot", "margin"} or type(record.get("isolated")) is not bool:
        raise SettlementPending("pending_exit_accounting_scope")
    for name in ("entry_px", "remaining_qty", "opened_ts", "requested_ts"):
        _number(record.get(name), positive=True)
    for name in ("tp_weightsum", "tp_closed_qty", "best_bps", "worst_bps"):
        _number(record.get(name))
    if _number(record["tp_closed_qty"]) < ZERO:
        raise SettlementPending("pending_exit_accounting_negative_qty")
    if (_number(record["tp_closed_qty"]) == ZERO
            and _number(record["tp_weightsum"]) != ZERO):
        raise SettlementPending("pending_exit_accounting_tp_accumulator_invalid")
    orders = record.get("orders")
    receipts = record.get("receipts")
    if (not isinstance(orders, list) or not 1 <= len(orders) <= MAX_ORDERS
            or len(set(orders)) != len(orders) or not isinstance(receipts, dict)
            or not set(receipts).issubset(orders) or record["market_order_id"] not in orders):
        raise SettlementPending("pending_exit_accounting_orders")
    for oid in orders:
        _identity(oid)
    for receipt in receipts.values():
        if not isinstance(receipt, dict):
            raise SettlementPending("pending_exit_accounting_receipt")
        qty, funds = _number(receipt.get("qty")), _number(receipt.get("funds"))
        ts = _number(receipt.get("ts"))
        if (qty < ZERO or funds < ZERO or ts < ZERO
                or ((qty == ZERO) != (funds == ZERO)) or ((qty == ZERO) != (ts == ZERO))):
            raise SettlementPending("pending_exit_accounting_receipt_amount")
    if record["phase"] == "APPLIED" and not isinstance(record.get("ledger_record"), dict):
        raise SettlementPending("pending_exit_accounting_projection_missing")


def _assert_unbooked_order_inventory(record: dict) -> None:
    """[DAILY AUDIT FIX][S195][FX-24] Each close order has one accounting owner.

    Booked TP legs belong to the frozen TP accumulator, while outbox receipts
    own the remaining inventory. A stale TP ref must never own both. Read the
    canonical ledger strictly: an unavailable/malformed ownership record is
    uncertainty, not permission to include the same physical fill again.
    """
    from trade_quality_ledger import ledger_path

    try:
        path = ledger_path()
        if path.is_symlink():
            raise SettlementPending("settlement_ledger_ownership_unavailable")
        if not path.exists():
            if _number(record["tp_closed_qty"]) != ZERO:
                raise SettlementPending("settlement_prior_tp_ownership_unavailable")
            return
        prior_qty = _number(record["tp_closed_qty"])
        booked_qty, booked_weightsum = ZERO, ZERO
        booked_ids = set()
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            names = reader.fieldnames or []
            if (not {"trade_id", "event", "exchange_order_id"}.issubset(names)
                    or len(names) != len(set(names))):
                raise SettlementPending("settlement_ledger_ownership_invalid")
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise SettlementPending("settlement_ledger_ownership_invalid")
                if row["trade_id"] != record["trade_id"] or row["event"] != "TP_FILL":
                    continue
                booked_id = _identity(row["exchange_order_id"])
                if booked_id in booked_ids:
                    raise SettlementPending("settlement_booked_tp_ownership_duplicate")
                booked_ids.add(booked_id)
                if booked_id in record["orders"]:
                    raise SettlementPending("settlement_order_already_booked_tp")
                if prior_qty > ZERO:
                    amounts = re.findall(r"(?:^|[| ;])qty=([^| ;]+)", row.get("notes", ""))
                    if len(amounts) != 1:
                        raise SettlementPending("settlement_prior_tp_ownership_invalid")
                    amount = _number(amounts[0], positive=True)
                    booked_qty += amount
                    booked_weightsum += amount * _number(row.get("realized_pnl_bps"))
        if prior_qty > ZERO and (
            booked_qty != prior_qty or booked_weightsum != _number(record["tp_weightsum"])
        ):
            raise SettlementPending("settlement_prior_tp_ownership_unproven")
    except SettlementPending:
        raise
    except Exception:
        raise SettlementPending("settlement_ledger_ownership_unavailable") from None


def _capture_exit(st, snapshot, *, order_id: str, related_order_ids, reason: str,
                  completion_event: str) -> bool:
    """Persist an acknowledged order before the caller clears trade identity."""
    from config import CFG
    from logger import LOG, now_ts
    from state import state_save

    existing = getattr(st, "pending_exit_accounting", {})
    validate_pending(existing)
    if existing:
        if existing["phase"] != "PENDING" or (
            st.active_trade_id and st.active_trade_id != existing["trade_id"]
        ):
            raise SettlementPending("pending_exit_accounting_owner_conflict")
        record = dict(existing)
    else:
        reg = getattr(snapshot, "reg", None)
        record = {
            "schema": SCHEMA, "phase": "PENDING", "version": LOG.version,
            "symbol": CFG.symbol, "account_mode": CFG.account_mode,
            "isolated": CFG.margin_isolated,
            "trade_id": st.active_trade_id, "market_order_id": order_id,
            "completion_event": completion_event,
            "entry_side": "buy" if st.position_side == "LONG" else "sell",
            "entry_px": str(st.avg_cost), "remaining_qty": str(st.position_qty),
            "opened_ts": st.pos_open_ts, "requested_ts": now_ts(), "reason": str(reason),
            "worker_tag": str(st.entry_intent_tag or ""),
            "tp_weightsum": str(st.prot_tp_fill_pnl_weightsum),
            "tp_closed_qty": str(st.prot_tp_fill_qty_closed),
            "best_bps": str(st.best_excursion_bps or ZERO),
            "worst_bps": str(st.worst_excursion_bps or ZERO),
            "regime_name": str(getattr(reg, "name", "")),
            "p_trend": str(getattr(reg, "p_trend", "")),
            "p_chop": str(getattr(reg, "p_chop", "")),
            "p_breakout": str(getattr(reg, "p_breakout", "")),
            "direction_bias": int(getattr(reg, "direction_bias", 0) or 0),
            "orders": [], "receipts": {},
        }
    record["orders"] = list(dict.fromkeys([
        *record["orders"], *[oid for oid in related_order_ids if oid], order_id,
    ]))
    # [DAILY AUDIT FIX][RNA-M06] A maker can fall through to a market
    # remainder or a later maker attempt. Keep original financial context and
    # every receipt, but anchor publication to the latest acknowledged route.
    record["completion_event"] = completion_event
    record["market_order_id"] = order_id
    record["reason"] = str(reason)
    validate_pending(record)
    # [S195][FX-24] The order is already acknowledged. Preserve its valid
    # economic owner before ownership uncertainty can fence publication; the
    # caller may independently flatten the live position after exchange truth.
    st.pending_exit_accounting = record
    st.force_bal_refresh = True
    saved = state_save(st)
    _assert_unbooked_order_inventory(record)
    return saved


def capture_market_exit(st, snapshot, *, order_id: str, related_order_ids, reason: str) -> bool:
    """Retain the existing acknowledged-market contract and v1 field names."""
    return _capture_exit(st, snapshot, order_id=order_id,
                         related_order_ids=related_order_ids, reason=reason,
                         completion_event="EXIT_DONE_MARKET")


def capture_maker_exit(st, snapshot, *, order_id: str, related_order_ids, reason: str) -> bool:
    """[RNA-M06][FX-24] Preserve maker receipts and prior booked TP ownership."""
    return _capture_exit(st, snapshot, order_id=order_id,
                         related_order_ids=related_order_ids, reason=reason,
                         completion_event="EXIT_DONE_POST_MAKER")


def track_related_order(st, order_id: str) -> None:
    """Retain subsequent protective fills while the same outcome is pending."""
    from state import state_save

    record = getattr(st, "pending_exit_accounting", {})
    if isinstance(record, dict) and not record:
        return
    try:
        validate_pending(record)
        _identity(order_id)
        if order_id in record["orders"]:
            return
        if record["phase"] != "PENDING":
            raise SettlementPending("exit_order_after_accounting_applied")
        updated = {**record, "orders": [*record["orders"], order_id]}
        validate_pending(updated)
        st.pending_exit_accounting = updated
        state_save(st)
        _assert_unbooked_order_inventory(updated)
    except Exception as exc:
        # The order already exists. Preserve the valid outbox and fence its
        # outcome rather than allowing a partial order set to look complete.
        st.prot_accounting_error = st.prot_accounting_error or (
            "exit_order_tracking:" + type(exc).__name__
        )
        state_save(st)
        raise


async def _read_receipt(cli, record: dict, oid: str) -> dict:
    """One bounded exact order + physical-fill read; uncertainty stays pending."""
    from utils import rest_to_thread

    order = await asyncio.wait_for(rest_to_thread(
        cli.get_order_exact, record["symbol"], oid, request_timeout_seconds=2.0,
    ), timeout=2.5)
    qty, issue = _ml37_filter_exact_order_settlement(order, oid)
    if issue or qty is None:
        raise SettlementPending(issue or "settlement_unavailable")
    expected_side = "sell" if record["entry_side"] == "buy" else "buy"
    expected_scope = ("MARGIN_ISOLATED_TRADE" if record["isolated"] else "MARGIN_TRADE")
    if order.get("symbol") != record["symbol"] or order.get("side") != expected_side:
        raise SettlementPending("settlement_symbol_or_side_mismatch")
    if record["account_mode"] == "margin" and order.get("tradeType") != expected_scope:
        raise SettlementPending("settlement_account_scope_mismatch")
    funds = _number(order.get("dealFunds"))
    raw = await asyncio.wait_for(rest_to_thread(
        cli.list_fills_exact, record["symbol"], None, 100, oid,
        request_timeout_seconds=2.0,
    ), timeout=2.5)
    fills, issue = _ml37_filter_exact_fill_response(raw, oid)
    if issue and issue != "exact_fill_acquisition_empty":
        raise SettlementPending(issue)
    if qty == ZERO and not fills and funds == ZERO:
        return {"qty": "0", "funds": "0", "ts": "0"}
    physical_qty, issue = _ml37_exact_fill_total_qty(fills)
    _, identity_issue = _ml37_exact_fill_snapshot(fills)
    if issue or identity_issue or not fills or physical_qty != qty:
        raise SettlementPending("settlement_physical_quantity_unproven")
    physical_funds = ZERO
    terminal_ts = ZERO
    for fill in fills:
        price, size = _number(fill.get("price"), positive=True), _number(fill.get("size"), positive=True)
        value = _number(fill.get("funds"), positive=True)
        if value != price * size:
            raise SettlementPending("settlement_physical_funds_mismatch")
        if "side" in fill and fill["side"] != expected_side:
            raise SettlementPending("settlement_fill_side_mismatch")
        if "symbol" in fill and fill["symbol"] != record["symbol"]:
            raise SettlementPending("settlement_fill_symbol_mismatch")
        physical_funds += value
        # Official HF fills use milliseconds for createdAt.
        ts = _number(fill.get("createdAt"), positive=True) / Decimal("1000")
        terminal_ts = max(terminal_ts, ts)
    if physical_funds != funds or funds <= ZERO:
        raise SettlementPending("settlement_funds_unproven")
    receipt = {"qty": str(qty), "funds": str(funds), "ts": str(terminal_ts)}
    receipt.update(_fill_fee_receipt(fills, record["symbol"]))
    return receipt


def _exit_fee_note(record: dict, funds) -> str:
    """[S190] ' exit_fee_bps=<bps> fee_ccy=<ccy>' when every filled exit order carried
    a fee in the quote currency; '' otherwise (report-only, never raises)."""
    try:
        quote = str(record["symbol"]).split("-")[1]
        filled = [r for r in record["receipts"].values() if Decimal(str(r.get("qty") or "0")) > ZERO]
        if not filled or funds <= ZERO:
            return ""
        if any("fee" not in r for r in filled):
            return ""
        currencies = {c for r in filled for c in str(r.get("fee_ccy") or "").split("+") if c}
        if currencies != {quote}:
            return f" fee_ccy={'+'.join(sorted(currencies)) or 'unknown'}"
        fee = sum((Decimal(str(r["fee"])) for r in filled), ZERO)
        return f" exit_fee_bps={fee / funds * Decimal('10000'):.2f} fee_ccy={quote}"
    except Exception:
        return ""


def _fill_fee_receipt(fills, symbol: str) -> dict:
    """[S190] Report-only fee truth: what the exchange charged on this order's fills.

    Best effort: a missing or malformed fee field yields no fee fields and never
    holds settlement. Fees paid in another currency (e.g. KCS) are flagged, not
    converted."""
    try:
        quote = str(symbol).split("-")[1]
        total, currencies = ZERO, set()
        for fill in fills:
            currency = str(fill.get("feeCurrency") or "")
            currencies.add(currency)
            if currency == quote:
                fee = Decimal(str(fill.get("fee")))
                if not fee.is_finite() or fee < ZERO:
                    return {}
                total += fee
        return {"fee": str(total), "fee_ccy": "+".join(sorted(currencies))}
    except Exception:
        return {}


def _apply_outcome(st, record: dict, now: float) -> None:
    """Risk update and its replay marker enter the same subsequent state save."""
    from config import CFG
    from protections import update_protection_state_on_exit
    from trade_quality_ledger import build_exit_record

    qty = sum((_number(r["qty"]) for r in record["receipts"].values()), ZERO)
    funds = sum((_number(r["funds"]) for r in record["receipts"].values()), ZERO)
    terminal_ts = max(_number(r["ts"]) for r in record["receipts"].values())
    if qty <= ZERO or funds <= ZERO or not _number(record["opened_ts"]) <= terminal_ts <= _number(now) + 5:
        raise SettlementPending("settlement_terminal_economics_invalid")
    avg, entry = funds / qty, _number(record["entry_px"], positive=True)
    pnl = (avg - entry) / entry * Decimal("10000")
    if record["entry_side"] == "sell":
        pnl = -pnl
    remaining = _number(record["remaining_qty"], positive=True)
    protected_pnl = pnl
    if type(CFG.prot_pnl_fee_net_enable) is not bool or type(CFG.prot_mixed_exit_blend_enable) is not bool:
        raise SettlementPending("settlement_accounting_flag_invalid")
    if CFG.prot_pnl_fee_net_enable and CFG.prot_mixed_exit_blend_enable:
        closed = _number(record["tp_closed_qty"])
        protected_pnl = (_number(record["tp_weightsum"]) + pnl * remaining) / (closed + remaining)
    best = max(_number(record["best_bps"]), pnl, ZERO)
    worst = min(_number(record["worst_bps"]), pnl, ZERO)
    row = build_exit_record(
        ts=float(terminal_ts), regime_name=record["regime_name"],
        p_trend=record["p_trend"], p_chop=record["p_chop"], p_breakout=record["p_breakout"],
        direction_bias=record["direction_bias"], worker_tag=record["worker_tag"],
        side=record["entry_side"], entry_px=entry, exit_px=avg,
        best_excursion_bps=best, worst_excursion_bps=worst,
        hold_seconds=int(terminal_ts - _number(record["opened_ts"])),
        realized_pnl_bps=pnl, exit_reason=record["reason"],
        notes=(f"avg={entry} qty={remaining} exchange_qty={qty} price_source=exact_physical_fills "
               f"settlement_order_ids={','.join(record['orders'])}" + _exit_fee_note(record, funds)),
    )
    row.trade_id = record["trade_id"]
    row.exchange_order_id = record["market_order_id"]
    projection = dataclasses.asdict(row)
    if not update_protection_state_on_exit(
        st, record["reason"], record["entry_side"], protected_pnl, best,
        exit_ts=float(terminal_ts),
    ):
        raise SettlementPending("settlement_protection_update_failed")
    record["ledger_record"] = projection
    record["phase"] = "APPLIED"


async def _log_settlement_wait(st, now, reason: str) -> None:
    """[S175][RNA-S18] Name why exact settlement is still waiting (every 30 s at most)."""
    from logger import LOG
    try:
        if now - getattr(st, "_exit_accounting_wait_log_ts", 0) >= 30:
            st._exit_accounting_wait_log_ts = now
            await LOG.log("INFO", f"EXIT_ACCOUNTING_WAIT reason={reason}")
    except Exception:
        pass


async def service_pending_exit_accounting(cli, st, snapshot) -> bool:
    """Resolve one receipt per pass, without blocking position management."""
    from config import CFG
    from logger import LOG, now_ts
    from state import state_save
    from trade_quality_ledger import TradeQualityRecord, record_trade_quality_once

    record = getattr(st, "pending_exit_accounting", {})
    if isinstance(record, dict) and not record:
        return True
    now = now_ts()
    if now < getattr(st, "_exit_accounting_next_poll_ts", 0):
        return False
    st._exit_accounting_next_poll_ts = now + 5
    try:
        validate_pending(record)
        if getattr(st, "prot_accounting_error", ""):
            raise SettlementPending("protection_accounting_latched")
        if (record["version"] != LOG.version or record["symbol"] != CFG.symbol
                or record["account_mode"] != CFG.account_mode or record["isolated"] is not CFG.margin_isolated):
            raise SettlementPending("pending_exit_accounting_scope_changed")
        if record["phase"] == "PENDING":
            if st.mode != "FLAT" or st.ghost_exit_order_id:
                await _log_settlement_wait(st, now, "not_flat" if st.mode != "FLAT" else "ghost_exit_order")
                return False
            # Use unsuppressed, freshly fetched balances, not pos_qty's dust
            # display. A partially closed position remains managed normally.
            age = _number(now) - _number(st.last_bal_refresh_ts)
            net = _number(snapshot.b_total) - _number(snapshot.b_liab)
            # [S175][RNA-S18] Same conditions as before; each wait now names its
            # reason (rate-limited) instead of returning silently. T001 waited
            # 5m14s with no log line while a candidate was refused.
            wait = (
                "balance_refresh_stale" if (age < ZERO or age > 10) else
                "balance_refresh_before_request" if _number(st.last_bal_refresh_ts) < _number(record["requested_ts"]) else
                "residual_position" if abs(net) * max(_number(snapshot.px, positive=True), _number(record["entry_px"])) >= CFG.position_close_notional_usd else
                "open_orders" if snapshot.open_orders != 0 else
                "open_orders_fetch_failed" if snapshot.open_orders_fetch_failed else
                "tracked_orders_query_failed" if snapshot.tracked_orders_query_failed else ""
            )
            if wait:
                await _log_settlement_wait(st, now, wait)
                return False
            # Persisted ownership uncertainty never becomes an exact outcome
            # merely because terminal fills are readable after a restart.
            _assert_unbooked_order_inventory(record)
            missing = [oid for oid in record["orders"] if oid not in record["receipts"]]
            if missing:
                oid = missing[0]
                record["receipts"][oid] = await _read_receipt(cli, record, oid)
                observer = getattr(st, "order_manager", None)
                if observer is not None:
                    qty = _number(record["receipts"][oid]["qty"])
                    if qty > ZERO:
                        observer.mark_filled(oid, filled_qty=qty, note="exact_settlement")
                    else:
                        observer.mark_cancelled(oid, note="exact_zero_settlement")
                if not state_save(st):
                    return False
                if len(missing) > 1:
                    return False
            _apply_outcome(st, record, now)
        # A failed save can leave old PENDING or new APPLIED bytes on disk.
        # Memory retains APPLIED, so retries never add the loss twice.
        if not state_save(st):
            return False
        if not record_trade_quality_once(TradeQualityRecord(**record["ledger_record"])):
            raise OSError("settlement_ledger_pending")
        trade_id = record["trade_id"]
        st.pending_exit_accounting = {}
        if st.active_trade_id == trade_id:
            st.active_trade_id = ""
        if not state_save(st):
            return False
        completion_event = record.get("completion_event", "EXIT_DONE_MARKET")
        await LOG.log("INFO", f"{completion_event} trade_id={trade_id} accounting=exact_fills_confirmed")
        return True
    except Exception as exc:
        reason = str(exc) if isinstance(exc, SettlementPending) else type(exc).__name__
        reason = re.sub(r"[^A-Za-z0-9_.:-]", "_", reason)[:120]
        st._exit_accounting_reason = reason
        if now - getattr(st, "_exit_accounting_log_ts", 0) >= 30:
            st._exit_accounting_log_ts = now
            await LOG.log("WARN", f"EXIT_ACCOUNTING_PENDING reason={reason}")
        return False
