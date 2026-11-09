"""The feature registry (S09-P06; V1 lesson 2: features missing at serve time made models unusable).

Every feature group has a name, a version, its inputs and its known-at rule. The generic leakage test
(tests/velocity/test_features_leakage.py) runs every registered group: changing any bar after the view's
time must change nothing. A new group is added here and is tested automatically.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from velocity.engine.view import MarketView
from velocity.features import regime, strength, trend, volatility


@dataclass(frozen=True)
class FeatureGroup:
    name: str
    version: str
    inputs: str
    known_at: str
    compute: Callable[..., dict[str, object]]  # (view, security_id) or, when takes_universe, (view, id, universe)
    takes_universe: bool = False  # the group has a breadth universe input; the leakage test must supply one


REGISTRY: tuple[FeatureGroup, ...] = (
    FeatureGroup("trend", trend.VERSION, "daily bars, 273 sessions", "the session's close (MarketView)",
                 trend.trend_features),
    FeatureGroup("volatility", volatility.VERSION, "daily bars, 70 sessions", "the session's close (MarketView)",
                 volatility.volatility_features),
    FeatureGroup("strength", strength.VERSION, "daily bars of the stock, SPY and its sector ETF, 127 sessions",
                 "the session's close (MarketView); a benchmark must share the stock's last session",
                 strength.strength_features),
    FeatureGroup("regime", regime.VERSION,
                 "daily bars of SPY (221 sessions), the VIX series (CBOE:VIX, 6 sessions) and, when a breadth "
                 "universe is supplied, each name (200 sessions); labels are features only, no rule reads them",
                 "the session's close (MarketView); each series must share the asked security's last session "
                 "(SPY's when the security has no bars), else None",
                 regime.regime_features, takes_universe=True),
)
