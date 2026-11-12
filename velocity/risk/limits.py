"""The limits risk reviews against, checked again inside risk (S12-P02; RK-2, ADR-002 rule 3, requirements §7).

``velocity.config`` loads, validates and hashes the ``risk`` section and hands it only to ``velocity.risk``
(``Settings.risk_contract_for_risk``). Risk does not parse it again; it takes the values as they are and refuses,
on its own, any set it must never run with:
- in LIVE and LIVE_READ_ONLY, any value above the D18 ceiling (configuration may only tighten it);
- in PAPER, any value outside requirements §7's paper envelope, relative to ``total_capital_usd``;
- in every mode, values that contradict each other (a planned loss above the position cap, a daily halt above the
  total halt).

DEV and BACKTEST never touch an account, so risk takes any consistent limits there: a backtest wired in code (with
``Risk(limits=...)``) may model the D18 test itself. A mode file cannot: the loader keeps the DEV and BACKTEST files
inside §7 (``velocity.config``).

So a settings path that skipped the loader still cannot loosen a limit (fail closed). Money is Decimal throughout.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from decimal import Decimal
from typing import Mapping

from velocity.risk.approval import MODES
from velocity.risk.ceiling import D18, SECTION_7_MAX_POSITION_PCT, SECTION_7_MAX_POSITIONS, SECTION_7_SHARES

LIVE_MODES = ("LIVE_READ_ONLY", "LIVE")
MONEY = ("total_capital_usd", "max_position_usd", "planned_loss_per_trade_usd", "daily_halt_usd", "total_halt_usd")


@dataclass(frozen=True)
class Limits:
    total_capital_usd: Decimal
    max_position_usd: Decimal
    max_position_pct: Decimal
    planned_loss_per_trade_usd: Decimal
    daily_halt_usd: Decimal
    total_halt_usd: Decimal
    max_positions: int

    def __post_init__(self) -> None:
        for name in (*MONEY, "max_position_pct"):
            value = getattr(self, name)
            if type(value) is not Decimal or not value.is_finite() or value <= 0:
                raise ValueError(f"risk limit {name} must be a finite Decimal above zero")
        if self.max_position_pct > 1:
            raise ValueError("risk limit max_position_pct is a share: at most 1")
        if type(self.max_positions) is not int or self.max_positions < 1:
            raise ValueError("risk limit max_positions must be a whole number of at least 1")
        if self.planned_loss_per_trade_usd > self.max_position_usd:
            raise ValueError("planned_loss_per_trade_usd exceeds max_position_usd")
        if self.daily_halt_usd > self.total_halt_usd:
            raise ValueError("daily_halt_usd exceeds total_halt_usd")
        if self.max_position_usd > self.total_capital_usd:
            raise ValueError("max_position_usd exceeds total_capital_usd")

    @classmethod
    def from_contract(cls, section: Mapping[str, object], max_positions: object) -> "Limits":
        """The limits from the risk section ``velocity.config`` handed to risk, and ``portfolio.max_positions``."""
        missing = [name for name in (*MONEY, "max_position_pct") if name not in section]
        if missing:
            raise ValueError(f"the risk contract lacks {', '.join(missing)}")
        return cls(max_positions=max_positions, **{name: section[name] for name in (*MONEY, "max_position_pct")})  # type: ignore[arg-type]

    def as_record(self) -> dict[str, object]:
        return {f.name: getattr(self, f.name) for f in fields(self)}


def paper_shaped(limits: Limits) -> bool:
    """Whether simulated limits model paper (Juno's S12-P03 review, P2-2): the planned loss at most requirements §7's
    0.5% of ``total_capital_usd``, and some limit above its D18 ceiling. Limits inside D18 model the $300 test, where
    the $5 is absolute (D18's $5 of $300 is 1.67%, and a tighter $1.50 must not shrink with the equity either). Risk
    then caps the planned loss at 0.5% of the simulated equity too, as PAPER does with the account's."""
    within_d18 = all(getattr(limits, name) <= ceiling for name, ceiling in D18.items())
    share = SECTION_7_SHARES["planned_loss_per_trade_usd"]
    return limits.planned_loss_per_trade_usd <= share * limits.total_capital_usd and not within_d18


def check_limits(mode: str, limits: Limits) -> None:
    """Raise ValueError when ``limits`` may not run in ``mode``: above D18 in a live mode, outside requirements §7 in
    PAPER. Configuration may only tighten either one."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    if type(limits) is not Limits:
        raise TypeError("risk runs only with a Limits value")
    if mode in LIVE_MODES:
        for name, ceiling in D18.items():
            value = getattr(limits, name)
            if value > ceiling:
                raise ValueError(f"{name} = {value} is above the D18 ceiling {ceiling} in {mode} "
                                 "(configuration may only tighten it)")
        return
    if mode != "PAPER":
        return  # DEV and BACKTEST simulate: any consistent limits (Limits checks consistency itself)
    capital = limits.total_capital_usd
    for name, share in SECTION_7_SHARES.items():
        value = getattr(limits, name)
        if value > share * capital:
            raise ValueError(f"{name} = {value} is above requirements §7's {share} of total_capital_usd "
                             f"({share * capital}) in {mode}")
    if limits.max_position_pct > SECTION_7_MAX_POSITION_PCT:
        raise ValueError(f"max_position_pct = {limits.max_position_pct} is above requirements §7's "
                         f"{SECTION_7_MAX_POSITION_PCT} in {mode}")
    if limits.max_positions > SECTION_7_MAX_POSITIONS:
        raise ValueError(f"max_positions = {limits.max_positions} is above requirements §7's {SECTION_7_MAX_POSITIONS} "
                         f"in {mode}")
