#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fill_simulator.py — Maker fill-probability estimator (Phase C5, log-only).

Purpose (LOG-ONLY in C5):
- Estimate P(maker order fills within horizon T) given: our price, queue ahead,
  recent trade arrival rate. Simple Poisson-race model; no assumption about
  adverse selection yet.
- Emitted in a log line FILL_PROB and attached to the trade_quality_ledger
  so Phase D can correlate estimate vs actual fill outcome.

Invariants:
- Pure-function module. No network, no logger coupling, no side-effects at import.
- All math Decimal where it matters for numerical reproducibility; intermediate
  Poisson math uses float for exp(). Final probability is quantised back to
  Decimal with 4-decimal precision.
- Unknown inputs → probability Decimal("0"). Never raises.
"""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Optional, Tuple


_D0 = Decimal("0")
_D1 = Decimal("1")
_QUANT = Decimal("0.0001")


def _dec(v, default: Decimal = _D0) -> Decimal:
    if v is None:
        return default
    if isinstance(v, Decimal):
        return v
    try:
        return Decimal(str(v))
    except Exception:
        return default


class FillProbabilityEstimator:
    """Poisson-race maker fill estimator.

    For at-inside orders:
        P(fill) = 1 - exp(-lambda * T / Q)
    where lambda = trade-arrival rate (per second), T = horizon (s),
    Q = approximate queue-units ahead (our_qty-weighted).

    For behind-inside orders:
        P(fill) = P(price reaches our level) * P(fill | at-inside)
    P(reach) is crudely approximated by assuming micro-moves are geometric-Brownian
    in bps with vol ~ spread; this is a placeholder for Phase D refinement.
    """

    @staticmethod
    def estimate_fill_prob(
        our_price,
        our_qty,
        bid,
        ask,
        spread=None,
        book_depth_at_price=None,
        avg_trade_rate=None,
        horizon_seconds: float = 60.0,
        side: str = "buy",
    ) -> Tuple[Decimal, str]:
        """Returns (probability, reason_token). probability is a Decimal in [0, 1].

        reason_token is a short string like "at_inside,lam=0.85,q=12,fp=0.73"
        useful for telemetry join later.
        """
        try:
            our_px = _dec(our_price)
            our_q = _dec(our_qty)
            b = _dec(bid)
            a = _dec(ask)
            if our_px <= 0 or our_q <= 0 or b <= 0 or a <= 0:
                return _D0, "bad_inputs"

            horizon = max(1.0, float(horizon_seconds))
            lam = float(_dec(avg_trade_rate, _D0))
            if lam <= 0.0:
                return _D0, "no_rate"

            inside = b if side == "buy" else a
            at_inside = (our_px >= b) if side == "buy" else (our_px <= a)

            if book_depth_at_price is not None:
                depth = float(_dec(book_depth_at_price))
            else:
                depth = 0.0
            our_qf = float(our_q)
            queue_units = max(1.0, (depth / our_qf) if our_qf > 0 else 1.0)

            x = -(lam * horizon) / queue_units
            p_fill_at_inside = 1.0 - math.exp(x) if x < 0 else 0.0
            p_fill_at_inside = max(0.0, min(1.0, p_fill_at_inside))

            if at_inside:
                p = p_fill_at_inside
                token = f"at_inside,lam={lam:.3f},q={queue_units:.1f},T={horizon:.0f},fp={p:.3f}"
            else:
                try:
                    dist_bps = abs(our_px - inside) / inside * Decimal("10000")
                except Exception:
                    dist_bps = _D0
                try:
                    sprd_bps = (
                        _dec(spread) / inside * Decimal("10000") if spread is not None else _D0
                    )
                except Exception:
                    sprd_bps = _D0
                denom = float(max(sprd_bps, Decimal("1")))
                p_reach = math.exp(-float(dist_bps) / max(denom, 1.0))
                p = p_reach * p_fill_at_inside
                p = max(0.0, min(1.0, p))
                token = (
                    f"behind,dist_bps={float(dist_bps):.1f},sprd_bps={float(sprd_bps):.1f},"
                    f"lam={lam:.3f},q={queue_units:.1f},T={horizon:.0f},fp={p:.3f}"
                )

            return Decimal(str(p)).quantize(_QUANT), token
        except Exception:
            return _D0, "exception"

    @staticmethod
    def should_cross_spread(
        fill_prob: Decimal,
        spread_cost_bps: Decimal,
        urgency: int = 0,
        min_fill_prob: Decimal = Decimal("0.30"),
        max_cost_bps: Decimal = Decimal("8"),
    ) -> Tuple[bool, str]:
        """Advisory only in C5. Returns (cross, reason_token).

        Cross when maker fill probability is low AND spread cost is acceptable
        OR when urgency is high. Exposed for Phase D activation; callers in C5
        only log the recommendation.
        """
        try:
            fp = _dec(fill_prob)
            cost = _dec(spread_cost_bps)
            urg = int(urgency or 0)
            if urg >= 3:
                return True, f"urgency_high,urg={urg}"
            if fp < min_fill_prob and cost <= max_cost_bps:
                return True, f"low_fp,fp={fp},cost={cost}bps"
            return False, f"stay_maker,fp={fp},cost={cost}bps,urg={urg}"
        except Exception:
            return False, "exception"


def estimate_trade_rate_from_candles(volumes_1m, price_1m, window_bars: int = 5) -> Decimal:
    """Crude lambda proxy: average trades-per-second implied by recent volume.

    volumes_1m/price_1m are the same 1m candle lists the engine already maintains.
    A trade = 1 unit of base-asset volume. Returns trades/sec (Decimal, never raises).
    """
    try:
        if not volumes_1m or not price_1m:
            return _D0
        n = min(len(volumes_1m), len(price_1m), max(1, int(window_bars)))
        if n <= 0:
            return _D0
        vols = list(volumes_1m)[-n:]
        total = _D0
        for v in vols:
            try:
                total += _dec(v)
            except Exception:
                continue
        if total <= 0:
            return _D0
        trades_per_min = total / Decimal(str(n))
        return (trades_per_min / Decimal("60")).quantize(Decimal("0.0001"))
    except Exception:
        return _D0
