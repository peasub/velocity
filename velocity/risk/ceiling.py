"""The D18 test-dollar ceiling and the paper envelope: code, not configuration (ADR-002 rule 3; requirements §7,
RK-1 to RK-3).

**D18 (LIVE and LIVE_READ_ONLY).** The operator's words (D18): the test budget is $300 ("you decide on that but the
test buget is only $300"). The other numbers were set by Claude as delegated and are recorded on the D18 card
(`planning/backlog.json`, the decision's ``answer``); `tests/velocity/test_config.py` ties every number here to that
record. Configuration may only tighten them. A LIVE or LIVE_READ_ONLY settings file with a larger value refuses to
start (velocity.config), and the risk engine refuses such limits again on its own (velocity.risk.limits).

**Who may tighten what (the D18 split, S12-P02).** Asked whether the team may adjust the numbers it set inside the
$300, the operator answered on 2026-10-12: "it needs to be dynamic. right we are doin paper to test the fucntions
there do learning". So:
- ``D18_OPERATOR``: only the $300 total, the operator's own number. Only a reviewed commit citing the operator's
  recorded words changes it, in code or in ``config/live.toml``.
- ``D18_TEAM``: every other number, all set by Claude as delegated (the D18 ``answer``): positions, dollars per
  position, planned loss per trade, the daily halt and the total halt. They are RISK knobs in ``config/knobs.toml``
  (``live_<name>``: owner, evidence, rollback), tuned from paper evidence. A knob may only tighten its ceiling here,
  and a LIVE or LIVE_READ_ONLY value may only tighten its knob (velocity.config). The ceilings themselves do not
  move: going above any D18 number needs Gate J (ADR-012 rule 5).
  The $50 total halt was first kept OPERATOR "as the stricter choice"; Juno's S12-P02 review (S3) found that label
  wrong, since the operator never gave that number, so on 2026-10-29 it became the knob ``live_total_halt_usd``,
  held at the $50 ceiling by team choice. A lower total halt is the safe direction.

``max_position_pct`` is not a separate choice: it is derived as $150 of $300 (0.50), so it cannot drift from D18.
The $150 cap still binds on a larger account, and after losses the share is the tighter limit (the smaller wins).

**Requirements §7 (DEV, BACKTEST and PAPER; S12-P02, Juno's S12-P01 review round 2, S-R2-1).** §7's paper column,
as shares of ``total_capital_usd``: one position at most 10%, planned loss per trade at most 0.5%, the daily halt at
most 2%, the total halt at most 10%, and at most 8 open positions. §7 is a PROPOSED draft (requirements §8: the team
may set paper numbers inside it), so these bound what a mode file may say; they are not the operator's numbers.
A one-zero typo such as ``total_halt_usd = "300000"`` on $300,000 of capital now refuses to start.

**One SI2601 industry at most 30% of equity (PAPER; S12-P04).** §7's paper column again, as a share of the account's
equity, checked by risk on every PAPER entry (and in a paper-shaped DEV or BACKTEST run, ``limits.paper_shaped``).
D18 has no industry limit ("n/a (2 positions)"): with $150 of $300 in each of two slots, one name is already 50%. It is
code, not a setting: §7's number, with no knob, so it moves only by a reviewed commit (PROPOSED, as §7 is).
"""

from __future__ import annotations

from decimal import Decimal
from types import MappingProxyType

_TOTAL = Decimal("300")
_POSITION = Decimal("150")

D18 = MappingProxyType({
    "total_capital_usd": _TOTAL,
    "max_position_usd": _POSITION,
    "max_position_pct": _POSITION / _TOTAL,
    "planned_loss_per_trade_usd": Decimal("5"),
    "daily_halt_usd": Decimal("15"),
    "total_halt_usd": Decimal("50"),
    "max_positions": 2,
})
D18_OPERATOR = frozenset({"total_capital_usd"})  # the operator's own number; the team never tunes it
D18_TEAM = frozenset({"max_positions", "max_position_usd", "planned_loss_per_trade_usd", "daily_halt_usd",
                      "total_halt_usd"})  # set by Claude as delegated: RISK knobs that may only tighten their ceiling
# max_position_pct is neither: it is derived from the two dollar ceilings above ($150 of $300).

SECTION_7_SHARES = MappingProxyType({  # requirements §7, paper column: each as a share of total_capital_usd
    "max_position_usd": Decimal("0.10"),
    "planned_loss_per_trade_usd": Decimal("0.005"),
    "daily_halt_usd": Decimal("0.02"),
    "total_halt_usd": Decimal("0.10"),
})
SECTION_7_MAX_POSITION_PCT = Decimal("0.10")  # one position at most 10% of equity
SECTION_7_MAX_POSITIONS = 8
SECTION_7_INDUSTRY_SHARE = Decimal("0.30")  # one SI2601 industry at most 30% of equity (PAPER; S12-P04)
