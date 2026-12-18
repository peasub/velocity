"""The risk engine: approve, shrink or veto every proposal, and record it first (S12-P02; RK-1, RK-2, RK-5, SC-1, SC-2,
SC-6, OR-7, ADR-013, ADR-016).

``Risk.review(proposal)`` answers ``Approval`` (APPROVED or SHRUNK) or ``Vetoed``. It reads only its own sources,
wired in at start (ARCHITECTURE §4.3): the exposure, the market view, the research view, the contracts and, in PAPER,
LIVE_READ_ONLY and LIVE, the connected account. Nothing the Orchestrator says about the portfolio is trusted. Every
verdict is appended to the ledger as a ``risk_review`` record **before** it is returned; if the ledger refuses, the
review raises and nothing is returned (ADR-016 rule 3).

**Vetoes, for every proposal**, exits included (each recorded with its reason; a source that cannot be read is a
veto). Every order passes the account and contract checks, protective stops too (ARCHITECTURE §3.1 checks 1 and 3;
SC-2 covers sales): an exit risk cannot check waits, while the position's resting stop protects it (RK-4):
- the decision is not for the newest session the exchange calendar says has closed (``STALE_SESSION``; S12-P06).
  Decided first: such a review reads no exposure, keeps this close's pending approvals and observes no halt for its
  session, so one proposal for a past session cannot make risk forget this close's approvals or record a halt for a
  past session (Juno's S12-P06 review, P2-1). An approval for another session would be refused at submit anyway;
- the connected account does not match the mode, or cannot be read (RK-5, ADR-002 rule 4; ``risk.account``);
- the security id is not a US listing, or its contract is unknown, not a stock, not in USD, not on a US venue, or
  not the one proposed (SC-1, SC-2, SC-6, D1);
- risk's exposure cannot be read or is not for the proposal's session (ARCHITECTURE §4.3);
- the decision was already reviewed (one review per decision);
- a sale of more shares than are held, counting working exits and exits approved earlier at this close (SC-1).
  The position's own protective stop is not counted: before an exit is sent, execution cancels or resizes that
  stop under the one-seller invariant (ADR-018, ARCHITECTURE §5.2), and a cash account cannot sell short.

- **an order stacked on another in a security** (``DUPLICATE_ORDER``; EX-2, ADR-018 rule 3; S12-P06): a TRIM or
  EXIT while a sell that is not the position's protective stop works, or an exit was approved earlier at this close.
  The protective stop is the one sell that rests beside an exit: execution cancels or resizes it first (one seller,
  ADR-018). A BUY carries its own protective stop, a sell order, so it waits while any order works in the security
  (an entry, the position's stop, an exit, or one whose side is neither BUY nor SELL: fail closed) or any order was
  approved for it earlier at this close; and a BUY of a security already held is ``ALREADY_HELD`` (no adds, the entry
  rules' own rule; its stop would be a second sell order on one position: Juno's S12-P06 review, P1-1). Added after
  sizing, as a halt is, so the record keeps what else is wrong with the entry. The executor refuses a stacked entry,
  exit or stop too (``SimExecutor``: a ``SeamError`` stops the run); risk's veto is the independent check, recorded,
  that keeps it from coming to that.

**For a BUY only** (an exit is never blocked by these):
- **stale bars** (S12-P06): the security's newest closed bar is not the decision session's (``STALE_BARS``: a missed
  data refresh, a halt or a suspension, or a market that cannot be read). An entry is sized and priced only on the
  session's own close. In PAPER, LIVE_READ_ONLY and LIVE the CLOSE event comes at the close instant, before the data
  refresh, so until S17-P02's ``decision_delay_minutes`` puts it after the refresh every entry there is
  ``STALE_BARS`` (fail closed; the entry rules' ``MARKET_DATA`` says the same, and so does the halt's own figure,
  ARCHITECTURE §3.2). This is a veto per entry, not the account-wide ``STALE_INPUT`` halt (its resolve path is not
  designed yet);
- no active SI2601 run for the security at decision time, or only provisional ones (ADR-013 rule 4, RI-4). The
  research view lists only valid, fresh runs that Velocity knew by the decision time. Risk does not trust that
  (S12-P06): it counts a run only while it is fresh by its own window, ``stale_days`` days from its generation
  (the knob ``research.stale_days``, read by ``from_settings``; ``botdata.stale_after``, the provider's boundary), so
  a provider with a longer window, or none, still gets ``RESEARCH_STALE``; and a run the view gives that was known
  only after the decision time is a leak, which raises ``LookAheadError`` as a refused market read does (the view
  refuses one too, ``ResearchView.candidates``; risk checks again);
- a fresh run of the security that another fresh run may have replaced without Velocity being able to tell
  (``RESEARCH_AMBIGUOUS``: another company key on its ticker and framework, as new or newer, that may be the same
  company; ``research.provider.possible_replacements``, the rule the research features read, compared without the
  listing's name, so a run with another valid ISIN on its ticker and framework, as new or newer, counts whatever
  its name: Juno's S06-P11 round-2 review, must-fix 1), and fresh runs of the security on one framework that carry
  different valid ISINs (one is wrong, or the company changed it; ADR-010, S06-P11, Juno's S06-P11 review,
  should-fix 1);
- new entries blocked by the settings (a missing safety secret, ADR-002 rule 7);
- in PAPER, LIVE_READ_ONLY and LIVE, an entry that is not a LIMIT (``ENTRY_UNBOUNDED``; Juno's S12-P02 review M1,
  S11-P08 must-fix 1). A market-on-open order reaches IBKR before the open, when the opening price does not exist,
  and a buy stop fills at the open on a gap above its trigger: neither has a price bound, so a gap would break the
  position cap and the planned loss. Paper runs the contract live will run. DEV and BACKTEST keep them: "buy at the
  next open" is the required study control;
- no protective stop, a stop not below the entry's price, or no price to size the entry by (a trailing buy, or no
  close within 31 days): the planned loss cannot be known;
- **the spread** (SPR; S13-P07 F2, ADR-020, ``velocity.risk.spread``; master prompt §§25, 47, 53): estimated from the
  21 closed XNYS sessions ending at the decision session (Abdi and Ranaldo's close-high-low estimator, floored at one
  tick), read afresh at review and again at ``confirm(ENTRY)``, never kept between calls (P1-1). A window that is not
  whole (a missing session, a duplicate or bad bar, short history, a read that fails) is ``SPREAD_UNKNOWN``, an early
  return that records its ``spread`` check; the stop's sale in the planned loss pays the larger of
  ``stop_slippage_bps`` and half the spread's one-sided lower bound (SPR-1); and the entry is ``SPREAD_WIDE`` when the
  point estimate is larger than its own stop distance (SPR-2), added after sizing so the record keeps every limit's
  answer. Never on an exit, a TRIM, a stop or a kill sale (RK-4: they never reach ``_size``);
- the limits, each as the most shares it allows (shrinks the entry and its stop together; 0 is a veto):
  one position (``max_position_usd``, and ``max_position_pct`` of equity: the smaller wins), the total invested
  (``total_capital_usd``), the number of positions (``max_positions``), the planned loss at the stop after
  IBKR's costs (``planned_loss_per_trade_usd``; ``velocity.engine.costs``, the stop's sale at SPR-1's stop slippage,
  and the $1 minimum commission always charged: ``costs.minimum_always``, Juno's S12-P03 review, P1-1), and the settled
  cash (``SETTLED_CASH``, every mode; S12-P04, ADR-007 rule 2, D2): a cash account spends only settled cash and never
  borrows, so the entry with its slippage, commission and fees (``_outlay``, as ``Portfolio.apply`` books a buy) fits
  the exposure's cash less the proceeds of sales not yet settled (T+1: a sale on the decision session, counted from
  the next close) and less what entries working or approved earlier at this close take, costs included (Juno's
  S11-P03 review, P1-1). Risk counts it from the exposure's own sale executions (``Exposure.sales``), never a figure
  a caller gives. Every entry is paid from cash, so the total invested also stays within 100% of equity (§7).
  In PAPER the planned loss is also at most 0.5% of the account's equity (requirements §7), so a typo in
  ``total_capital_usd`` cannot scale it (Juno's S12-P02 review, N4); the smaller wins; and one SI2601 industry holds
  at most 30% of equity (``INDUSTRY_CAP``; S12-P04): the industry is the contract's (``Contract.industry``, from
  risk's own contract source, read once per close), an entry whose industry is unknown is vetoed
  (``INDUSTRY_UNKNOWN``), and a holding or working entry of unknown industry counts toward the entry's (the worst
  case). DEV and BACKTEST apply both §7 checks too when the limits are paper-shaped (``limits.paper_shaped``), so the
  backtest that replays paper prices the contract paper runs (Juno's S12-P03 review, P2-2; docs/PARITY.md). LIVE and
  LIVE_READ_ONLY never do: D18's $5 is absolute, and so is a backtest's model of it, and D18 has no industry limit.
  A working entry counts as if filled, and so do approvals issued earlier at this close. In PAPER, LIVE_READ_ONLY and
  LIVE a working entry that is not a LIMIT (placed before M1, or by hand) has no bound to value it by, so new entries
  wait (``NO_MARK``). In LIVE and LIVE_READ_ONLY the limits sit under the D18 ceiling, and in PAPER inside
  requirements §7, checked again here (``risk.limits``).

**Prices pass through unchanged.** Review changes quantities only; whether it may tighten a price is a PROPOSED
decision in docs/DECISIONS.md (deferred decisions; S12-P02), and the engine loop's ``_check_verdict`` refuses any
price change meanwhile.

**Reference prices.** The newest close is the newest bar at or before the decision session within 31 days, the
window the simulator starts a trailing stop from (``SimExecutor._last_close``); a market read that fails counts as
no close, which vetoes the entry. A refused read (``LookAheadError``) is a broken clock or store, never a market
condition: it raises from the review, in the close and in the gap report alike (master prompt §19; Juno's S12-P03
review, P3-3), so ``run()`` stops before ``executor.submit`` and none of that close's approvals are sent, exits
included; the positions' protective stops keep resting at the broker (ADR-017). A LIMIT entry is valued at its
limit, the most it can pay. Only in DEV and BACKTEST, where the other kinds are allowed: a market-on-open entry at
the newest close, and a buy stop at the higher of its stop and the newest close; there a gap at the open can exceed a
cap by the gap, in simulation only. (A send-time ``confirm`` could not bound them: the opening price does not exist
when the order is sent, and the bracket's stop keeps the price it was sent with.) A trailing protective stop starts
at the newest close minus the trail. Planned losses use ``fees``: ``Risk.from_settings`` takes
``Schedule.from_settings`` (the slippage and the stop slippage), so wire the simulator's ``Schedule`` from the same
call. Risk prices with that schedule under ``minimum_always`` (``Risk.fees``), and ``run()`` refuses a risk schedule
cheaper than the simulator's in any field (Juno's S12-P03 review, P2-1).

**Reported beside the planned loss, never a verdict** (S12-P03; the planned-loss check of the record):
- **the cost share:** the round trip's commission, fees and slippage as a share of the planned loss (Remy's S11-P08
  finding 2; Juno's S11-P08 review, must-fix 2, item 2b). No veto on it yet: its threshold is Quinn's setting, and it
  gets no value until IBKR's rule for a commission when 1% of the value is under $1 is settled (Juno's S11-P08
  review, should-fix 2; Sage);
- **the gap loss:** a gap through the stop is not capped; the stop fills at the open. The record names the worst
  fall from a close to the next open in the security's closed bars of the last ``GAP_DAYS`` days, the stop's fill
  if that fall opened from just above the stop (``stop × (1 + fall)``, the worst fill for a fall of that size), and
  the loss there after costs, at the approved quantity (D18: "A price gap can still make a loss bigger than
  planned"; Juno's S12-P02 round-2 review, N-R2-2). One year of one stock's history: a split the data did not adjust
  reads as a gap, and a fall not yet seen is not in it.

**Loss halts and the kill switch** (S12-P05; RK-3, ARCHITECTURE §3.2, ``velocity.risk.halts``). At each close, before
any review (the engine loop calls ``observe_close``; the first review of a close does it too), risk records the
account's figure in its halt book: the cash its mode's money source (``money``) gives, net of every commission and
fee, plus each holding at a close (in DEV and BACKTEST the close the limits use; in PAPER, LIVE_READ_ONLY and LIVE
only the session's own close, else the figure is unknown: Juno's S12-P05 review P1-2), so the halts count net money
as the account sees it (V1 lesson 1). DEV and BACKTEST take the cash from the simulator's fills and costs; PAPER,
LIVE_READ_ONLY and LIVE from IBKR's executions and commission reports, whose reader S13-P10 builds: until then their
figure is unknown and every entry there is vetoed (fail closed). The book trips the
daily and total loss halts, and every review reads it fresh: each halt binding the session vetoes a BUY in its scope
(``HALT_<TRIGGER>``; a store that cannot be read or kept, ``HALT_STATE_UNREADABLE``, vetoes every BUY). No halt ever
vetoes an exit. In PAPER, LIVE_READ_ONLY and LIVE the halt file is checked against the mode's ledger at every read
(``velocity.risk.halt_history``; Vera's S12-P07 finding F1): a halt any review's ``halt_state`` or a
``halt_event`` names that may still bind, and that the file does not hold (a file deleted or put back from an older
copy), is a problem too, so every BUY waits; and each halt and release the file holds is recorded in the ledger as a
``halt_event`` (Juno's S12-P05 review P3-4). ``halt_state()`` is the same fresh read for S13's send-time check.
``cancels()`` names the working
entries a CANCEL_PENDING_ENTRIES or FLATTEN halt, or a daily or total loss halt, cancels (review P2-5), and
``kill_sales()`` the sales REDUCE and FLATTEN ask for, as proposals that risk then reviews like any other.
``cancels()`` never names an order with no Velocity decision: it keeps it and alerts the operator (S13-P07 F3;
ADR-018 rules 3 and 5). In PAPER and LIVE every halt, release and overdue pending result, every exit vetoed on a held
position, the operator's selling kill on a security risk neither holds nor has an order in (Juno's S14-P09 review,
P2-4), every order a halt would cancel that carries no Velocity decision (under FLATTEN, every sell with no
decision, whatever its type: Juno's F3 review, P2-1), and a kill sale held back beside a working sell past one close
(Juno's S12-P06 round 2, R2-P3-4) goes to the operator's alert outbox (D19; Juno's S12-P02 review, N2).

**IBKR's settled cash** (S13-P07; ADR-007 rule 2's cross-check): in PAPER, LIVE_READ_ONLY and LIVE the exposure carries
IBKR's own settled-cash figure (``Exposure.settled_cash``, from ``velocity.engine.live_exposure.LiveExposure``), and the
settled-cash check takes the smaller of it and risk's own count; the simulator gives none.

**At send time** (S13-P07; ARCHITECTURE §3.1 checks 1 and 2): ``check_account`` runs check 1 on the executor's fresh
account read, and ``confirm`` check 2 on an approval (an entry's bracket, an exit, or a stop sent on its own), recorded
as a ``CONFIRM`` review before it is returned; a stop's price passes rule P there (``velocity.risk.stop_price``), on a
fresh reference risk reads itself through ``references``. See ``confirm``.

Not here yet: the account-wide ``STALE_INPUT`` halt for stale data (the vetoes above are per entry), a cap for opening orders
(S11-P08 finding 5: ``velocity.data.volume`` has no per-bar reader for the engine yet), rule P's re-place after IBKR's
cancel (finding the cause, adjusting the old price, the pre-open reference) and the sale as the stop firing (S13-P09).

Bank holidays need no settlement calendar here (Juno's S12-P04 review, MF-3a): T+1 is counted in exchange sessions
(ADR-007), and on the two weekdays a year the exchange opens and the banks do not (Columbus Day, Veterans Day) a sale
the session before settles one session later. Under the strict reading a sale on session S counts only at the close of
the next session, so the buy it pays for trades two sessions after S, on or after the real settlement date: 0 of the
44 such sessions in 2015-2034 break it (INFERRED: Juno's check used the US federal holiday calendar for the
settlement calendar, which errs strict).
"""

from __future__ import annotations

import datetime as dt
import functools
import re
from dataclasses import dataclass, replace
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any, Callable, Mapping, Protocol

from velocity.data.bars import Bar
from velocity.data.universe import US_VENUES, ticker_of
from velocity.engine.costs import Schedule, cost, minimum_always, outlay
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.view import LookAheadError, MarketView, ResearchView
from velocity.orchestrator.types import Action, Leg, Proposal, Reason, WorkingOrder
from velocity.reporting.redact import mask_accounts
from velocity.research.botdata import STALE_DAYS, stale_after
from velocity.research.provider import competing_runs, competing_text, possible_replacements
from velocity.risk.account import account_at_send, account_mismatch
from velocity.risk.approval import MODES, SIM_MODES, Approval, Vetoed, issue, new_approval_id, verify
from velocity.risk.ceiling import D18, SECTION_7_INDUSTRY_SHARE, SECTION_7_SHARES
from velocity.risk.halt_history import EVENT_KIND, HaltHistory, event_key, event_record
from velocity.risk.halts import (Halt, HaltBook, HaltCancel, HaltMoney, HaltState, Policy, Trigger, halt_alert,
                                  has_decision, is_sale_of, money_for, overdue_alert, sale_id, state_alert)
from velocity.risk.limits import LIVE_MODES, Limits, check_limits, paper_shaped
from velocity.risk.record import KIND, REVIEW, confirm_record, review_record
from velocity.risk.sellers import exit_vetoes, read_stop_inputs, stop_quantity
from velocity.risk.sources import AccountSource, Contract, ContractSource, Exposure, ExposureSource, ReviewLedger
from velocity.risk.spread import WIDE, Estimate, measure, stop_slippage
from velocity.risk.spread import as_check as spread_check
from velocity.risk.spread import window as spread_window
from velocity.risk.stop_price import (CLAMPED, NO_REFERENCE, NOT_RAISED, THROUGH, WOULD_LOOSEN, Reference, References,
                                      Verdict, alert_slot, as_check, fresh_reference, read_trade)
from velocity.risk.stop_price import check as rule_p

ZERO = Decimal("0")
CENT = Decimal("0.01")
STAGE = REVIEW  # the stage of a review at the close (velocity.risk.record)
RISK_HASH = re.compile(r"[0-9a-f]{64}")
GAP_DAYS = 365  # calendar days of closed bars the gap report reads (S12-P03); it changes no verdict
SHARE = Decimal("0.0001")  # shares (a gap, the cost share) are recorded to one basis point
ALERT_MODES = ("PAPER", "LIVE")  # the modes that must alert the operator (D19; the loader requires notify.telegram)
# an exit vetoed only for these is not stuck, no alert: a working exit already sells (DUPLICATE_ORDER, S12-P06);
# the kill switch's own sale is quiet only when it was reviewed before (Juno's S12-P06 review, P2-2)
QUIET_VETOES = frozenset({"SHORT_SALE", "ALREADY_REVIEWED", "DUPLICATE_ORDER"})
KILL_CODES = frozenset({"KILL_FLATTEN", "KILL_REDUCE"})  # the reason codes of the kill switch's sales (kill_sales)
RECORDED_BY = "velocity.risk"  # the writer named in each halt_event risk records (velocity.risk.halt_history)
SENDS = ("ENTRY", "EXIT", "STOP")  # what risk.confirm checks at send time (S13-P07): a bracket, an exit, a stop alone
READ_KIND = "open_orders_read"  # velocity.ledger.reads.READ_KIND (a test keeps them equal; risk does not import it)
# rule P's refusals of a stop at send time (S13-P07 task 6; velocity.risk.stop_price): a veto each, never a send
RULE_P_VETOES = {THROUGH: "STOP_THROUGH", NO_REFERENCE: "STOP_NO_REFERENCE", WOULD_LOOSEN: "STOP_WOULD_LOOSEN",
                 NOT_RAISED: "STOP_NOT_RAISED"}


class AlertSink(Protocol):
    """The operator's alert outbox (``velocity.reporting.alerts.Alerts``): ``add`` records an alert once by its id
    and never raises (telemetry)."""

    mode: str

    def add(self, alert_id: str, text: str, *, urgent: bool = False, at: dt.datetime) -> bool: ...


@dataclass(frozen=True)
class _Pending:
    """An approval issued at this close, not yet in the exposure: the loop submits approvals after every review. Its
    entry's value at its price (the caps), what that entry takes from cash with its costs (the cash check), and the
    shares its entry and exits order (a second order on one side waits: ``DUPLICATE_ORDER``, S12-P06)."""

    security_id: str
    entry_value: Decimal
    exit_quantity: int
    outlay: Decimal
    entry_quantity: int


def _floor(value: Decimal) -> int:
    return max(0, int(value.to_integral_value(rounding=ROUND_FLOOR)))


def _label(contract: object, security_id: str) -> str | None:
    """The industry of ``contract`` when it is the security's own and names one; None (unknown) otherwise."""
    if type(contract) is not Contract or contract.security_id != security_id:
        return None
    industry = contract.industry
    return industry.strip() if isinstance(industry, str) and industry.strip() else None


def _when(text: object) -> dt.datetime | None:
    """A stored time (ISO text with a UTC offset, as the ledger writes one) as a datetime; None if it is not one."""
    if not isinstance(text, str):
        return None
    try:
        value = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return value if value.utcoffset() == dt.timedelta(0) else None


def _price(value: object) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _legs_of(review: Mapping[str, Any]) -> tuple[Leg, ...]:
    """An approving review's approved legs, as ``Leg`` values, from its stored record (prices are text there): the
    legs ``risk.confirm`` checks (S13-P07). A ``CONFIRM`` leg's stop is the one approved (``approved_stop``: rule P may
    clamp it); a ``REVIEW`` leg's is the one proposed, which review never changes. A leg approved for 0 shares, or one
    ``Leg`` refuses, raises ValueError."""
    out = []
    for g in review.get("legs") or ():
        if type(g.get("approved")) is not int or g["approved"] <= 0:
            raise ValueError(f"approval {review.get('approval_id')} lists a leg approved for {g.get('approved')!r} "
                             "shares: nothing to confirm")
        out.append(Leg(g["leg"], Side(g["side"]), Kind(g["kind"]), g["approved"], limit=_price(g.get("limit")),
                       stop=_price(g.get("approved_stop", g.get("stop"))), trail=_price(g.get("trail")),
                       tif=TimeInForce(g["tif"]) if g.get("tif") else None))
    if not out:
        raise ValueError(f"approval {review.get('approval_id')} lists no legs: nothing to confirm")
    return tuple(out)


def _seller(order: WorkingOrder) -> bool:
    """A working order a sale of its security would stack on (``Risk._sellers``): every one that is not a buy (a side
    that is neither counts, fail closed), except the position's own protective stop. Under FLATTEN each such order
    with no Velocity decision is told to the operator, since it holds FLATTEN's sale back (Juno's F3 review, P2-1)."""
    return order.side != Side.BUY and order.leg != "protective"


def _order_text(order: WorkingOrder) -> str:
    """A working order as a veto or an alert names it: ``X1 (exit LMT for 2)``."""
    return f"{order.order_id} ({order.leg} {getattr(order.kind, 'value', order.kind)} for {order.quantity})"


def _cancelled_by_role(order: WorkingOrder) -> bool:
    """Whether a halt that covers this order's leg cancels it when it carries a Velocity decision (``Risk.cancels``):
    an entry, or an exit not valued as market-on-open (one that is sells at the next open anyway). Never a stop."""
    return order.leg == "entry" or (order.leg == "exit" and order.kind is not Kind.MARKET_ON_OPEN)


def _own_reads(confirm: Callable[..., Approval | Vetoed]) -> Callable[..., Approval | Vetoed]:
    """``Risk.confirm`` on reads of its own (Juno's S13-P07 round 2, R2-1 (a)): the closes and industries a review
    keeps for its close (``_newest``, ``_industries``) are set aside, the call reads them afresh (one read per security
    per call), and its reads are dropped when it returns, raising or not. The review's are put back while the close is
    the same; a call that started a new close (``_begin``) leaves none. The approval is still issued and recorded
    inside ``confirm`` itself (Juno's S12-P02 review, N1: no private method returns one)."""
    @functools.wraps(confirm)
    def own_reads(self: "Risk", *args: Any, **kwargs: Any) -> Approval | Vetoed:
        kept = self._session, self._newest, self._industries
        self._newest, self._industries = {}, {}
        try:
            return confirm(self, *args, **kwargs)
        finally:
            self._newest, self._industries = (kept[1], kept[2]) if self._session == kept[0] else ({}, {})

    return own_reads


def _most_within(budget: Decimal, high: int, spend: Callable[[int], Decimal]) -> int:
    """The largest q in [0, high] with spend(q) <= budget; spend never falls as q grows (binary search)."""
    low = 0
    while low < high:
        mid = (low + high + 1) // 2
        if spend(mid) <= budget:
            low = mid
        else:
            high = mid - 1
    return low


class Risk:
    """The independent risk engine (RK-1). Build it once per run with ``Risk.from_settings`` (or directly in tests)."""

    name = "Risk"
    stub = False

    def __init_subclass__(cls, **kwargs: Any) -> None:
        raise TypeError("Risk cannot be subclassed: an override of a private check would approve through review() "
                        "(Juno's S12-P02 review, N1)")

    def __init__(self, *, mode: str, limits: Limits, risk_hash: str, exposure: ExposureSource, market: MarketView,
                 contracts: ContractSource, ledger: ReviewLedger, research: ResearchView | None = None,
                 account: AccountSource | None = None, allow_list: tuple[str, ...] = (),
                 entries_allowed: bool = True, fees: Schedule = Schedule(), halts: HaltBook | None = None,
                 alerts: AlertSink | None = None, money: HaltMoney | None = None,
                 stale_days: int = STALE_DAYS, references: References | None = None) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}: risk fails closed (SC-8)")
        if type(stale_days) is not int or stale_days < 1:  # the knob research.stale_days (1-60, velocity.config)
            raise ValueError("stale_days is a whole number of days, at least 1 (research.stale_days; S12-P06)")
        check_limits(mode, limits)  # D18 in a live mode, requirements §7 in PAPER: configuration may only tighten
        if not isinstance(risk_hash, str) or not RISK_HASH.fullmatch(risk_hash):
            raise ValueError("risk_hash is the SHA-256 of the risk and portfolio sections and the RISK knobs "
                             "(ADR-002 rule 5)")
        if (mode in SIM_MODES) != (account is None):
            raise ValueError("PAPER, LIVE_READ_ONLY and LIVE read the connected account for every review; DEV and "
                             "BACKTEST never have one (RK-5)")
        if not isinstance(allow_list, tuple) or not all(isinstance(a, str) for a in allow_list):
            raise ValueError("the allow-list is a tuple of account ids")
        if type(entries_allowed) is not bool or type(fees) is not Schedule:
            raise ValueError("entries_allowed is True or False, and fees a Schedule")
        if type(market) is not MarketView or (research is not None and type(research) is not ResearchView):
            raise ValueError("risk reads the market and research through the clock-bound views (ARCHITECTURE §4.4)")
        if references is not None and type(references) is not References:
            raise ValueError("rule P's references are a References value: IBKR's delayed prices and the exchange "
                             "calendar, wired at start (S13-P07 task 6)")
        if mode not in SIM_MODES and market.vintage is not None:  # Juno's S11-P09 review, J1
            raise ValueError(f"risk in {mode} reads bars known at each decision event: its market view takes no vintage, "
                             "which would show versions that arrived after the event (ARCHITECTURE §4.4)")
        if halts is None and mode in SIM_MODES:
            halts = HaltBook(mode)  # a replay's halts, in memory: the backtest applies the same table (DE-4)
        if type(halts) is not HaltBook or halts.mode != mode or (mode not in SIM_MODES and not halts.persisted):
            raise ValueError(f"{mode} reads its halts from a HaltBook of its own mode, persisted outside DEV and "
                             "BACKTEST (S12-P05)")
        if (alerts is None and mode in ALERT_MODES) or (alerts is not None and getattr(alerts, "mode", None) != mode):
            raise ValueError("PAPER and LIVE tell the operator about every halt (D19): give risk its own mode's alert "
                             "outbox")
        money = money if money is not None else money_for(mode)  # PAPER and LIVE fail closed until S13-P10
        if mode not in getattr(money, "modes", ()) or not isinstance(getattr(money, "source", None), str):
            raise ValueError(f"{mode} counts its halts from its own money source (S12-P05): the simulator's fills and "
                             "costs in DEV and BACKTEST, IBKR's executions and commission reports otherwise (S13-P10)")
        self._mode = mode
        self._limits = limits
        self._halts = halts
        self._alerts = alerts
        self._money = money
        self._observed: set[dt.date] = set()  # the closes this process has recorded in the halt book
        self._proved: set[str] = set()  # kills whose security was held or had an order at a close (_alert_unheld)
        # (halt id, security) -> the first close this process held that kill sale back at (_alert_held_back; alert only)
        self._waits: dict[tuple[str, str], dt.date] = {}
        self._risk_hash = risk_hash
        self._exposure_source = exposure
        self._market = market
        self._research_view = research
        self._contracts = contracts
        self._ledger = ledger
        self._account = account
        self._allow_list = allow_list
        self._entries_allowed = entries_allowed
        self._stale_days = stale_days  # risk's own research window, never the provider's alone (S12-P06)
        self._references = references  # rule P's reference at send time (S13-P07 task 6); none: every stop waits
        self._fees = minimum_always(fees)  # the costlier reading of IBKR's minimum (Juno's S12-P03 review, P1-1)
        # requirements §7's paper column on equity, the 0.5% planned loss and the 30% industry cap: PAPER, and a
        # paper-shaped simulation of it (Juno's S12-P03 review, P2-2; S12-P04)
        self._section_7 = mode == "PAPER" or (mode in SIM_MODES and paper_shaped(limits))
        earlier = list(ledger.records(KIND))
        self._used_ids = {r.get("approval_id") for r in earlier if r.get("approval_id")}
        self._reviewed = {r.get("decision_id") for r in earlier if r.get("stage") == STAGE}
        # what the mode's ledger knows of the halts, which the halt file is checked against at every read, and the
        # halt_event records it holds (S14-P09; Vera's S12-P07 finding F1, Juno's S12-P05 review P3-4)
        self._history = None if mode in SIM_MODES else HaltHistory.read(earlier, ledger.records(EVENT_KIND))
        self._recorded = set() if self._history is None else set(self._history.recorded)
        self._session: dt.date | None = None  # the close being reviewed: pending approvals and closes are per close
        self._pending: list[_Pending] = []
        self._newest: dict[str, Bar | None] = {}  # security -> its newest closed bar within 31 days, once per close
        self._industries: dict[str, str | None] = {}  # security -> industry label, read once per close (S12-P04)
        self._runs_at: tuple[dt.datetime, list[Any]] | None = None

    @classmethod
    def from_settings(cls, settings: Any, **sources: Any) -> "Risk":
        """Risk for the loaded settings: the risk section and allow-list from ``velocity.config``'s risk contract
        (ADR-002 rule 3, read once and frozen), ``portfolio.max_positions``, the mode, ``risk_hash``, whether new
        entries are allowed, the fee schedule of ``Schedule.from_settings`` and the research window
        ``research.stale_days`` (S12-P06). ``sources`` are the keyword sources of ``Risk(...)``."""
        contract = settings.risk_contract_for_risk("velocity.risk")
        mode = getattr(settings.mode, "value", settings.mode)
        limits = Limits.from_contract(contract.section, settings.get("portfolio", "max_positions"))
        sources.setdefault("fees", Schedule.from_settings(settings))
        sources.setdefault("stale_days", settings.get("research", "stale_days"))
        return cls(mode=mode, limits=limits, risk_hash=settings.risk_hash, allow_list=tuple(contract.allow_list),
                   entries_allowed=bool(settings.entries_allowed), **sources)

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def limits(self) -> Limits:
        return self._limits

    @property
    def stale_days(self) -> int:
        """Risk's own research window (S12-P06): a run counts for an entry only until ``stale_days`` days after its
        generation, whatever the provider's window."""
        return self._stale_days

    @property
    def fees(self) -> Schedule:
        """The cost schedule planned losses are priced with: the one given, under ``minimum_always``. ``run()``
        refuses it when it is cheaper than the simulator's in any field (Juno's S12-P03 review, P2-1)."""
        return self._fees

    @property
    def ledger(self) -> ReviewLedger:
        """The ledger risk records each review in before it returns it (ADR-016 rule 3). In PAPER, LIVE_READ_ONLY and
        LIVE the engine loop writes each decision into this same ledger before its review, and refuses to start with
        another (S13-P03): a decision, its review and its intents are checked against one another in one file per
        mode (DATA_CONTRACTS §3)."""
        return self._ledger

    @property
    def risk_hash(self) -> str:
        """The SHA-256 of the risk and portfolio sections and the RISK knobs this engine reviews under (ADR-002 rule 5;
        the knobs since S14-P01): in every record it writes, and on the engine loop's journal line of each review, a
        veto's included (S11-P09)."""
        return self._risk_hash

    def bound_to(self, clock: Any) -> bool:
        """Whether risk's own views read on ``clock``: its market view, and its research view when it has one (Juno's
        S12-P02 review S1). The engine loop refuses a risk engine on another clock: its SI2601 gate and closes would
        see past the decision, a leak (master prompt §19)."""
        research = self._research_view
        return self._market.bound_to(clock) and (research is None or research.bound_to(clock))

    # ------------------------------------------------------------------ the review

    def review(self, proposal: Proposal) -> Approval | Vetoed:
        """Approve, shrink or veto ``proposal``; the verdict is in the ledger before it is returned."""
        if type(proposal) is not Proposal:
            raise TypeError("risk reviews Proposal values only")
        if not proposal.legs:
            raise ValueError(f"{proposal.decision_id}: only a proposal with order legs is reviewed")
        created_at = self._market.now()
        newest = self._market.last_closed_session()  # the clock's calendar (XNYS), at the decision event
        if proposal.session != newest:  # decided first: nothing of this close is read, reset or observed for it
            return self._finish(proposal, Vetoed(proposal.decision_id, (self._off_session(proposal, newest),)
                                                 + self._repeated(proposal)), created_at)
        self._begin(proposal.session)
        exposure, vetoes = self._exposure_at(proposal.session)
        halt = self._halt_state(proposal.session, exposure)  # observed once per close, then read fresh (S12-P05)
        vetoes += self._account_vetoes()
        vetoes += self._contract_vetoes(proposal)
        vetoes += self._repeated(proposal)
        checks: list[dict[str, object]] = []
        quantity: int | None = None
        shrink: list[Reason] = []
        if proposal.action is Action.BUY:
            vetoes += self._entry_vetoes(proposal)
            if not vetoes and exposure is not None:
                quantity, shrink, checks, why = self._size(proposal, exposure)
                vetoes += why
            # every policy stops entries in its scope, never exits; added after sizing, so the record also keeps what
            # else is wrong with the entry (a halt, or an order already working, never hides a limit)
            vetoes += halt.entry_vetoes(proposal.security_id)
            vetoes += self._stacked(proposal, exposure)
        elif exposure is not None:
            vetoes += self._sale_vetoes(proposal, exposure)
            vetoes += self._stacked(proposal, exposure)
        verdict: Approval | Vetoed
        if vetoes:
            verdict = Vetoed(proposal.decision_id, tuple(vetoes))
        else:  # the engine's only issue() call: no other method returns an approval (Juno's S12-P02 review, N1)
            legs, label, reasons = self._terms(proposal, quantity, shrink)
            verdict = issue(approval_id=self._new_id(proposal.decision_id), decision_id=proposal.decision_id,
                            security_id=proposal.security_id, legs=legs, verdict=label, mode=self._mode,
                            reasons=reasons, risk_hash=self._risk_hash, valid_for_session=proposal.session)
        return self._finish(proposal, verdict, created_at, checks=checks, exposure=exposure, halt=halt)

    def _finish(self, proposal: Proposal, verdict: Approval | Vetoed, created_at: dt.datetime, *,
                checks: list[dict[str, object]] | None = None, exposure: Exposure | None = None,
                halt: HaltState | None = None) -> Approval | Vetoed:
        """Record ``verdict`` in the ledger, then count it at this close (one review per decision, the approvals
        pending) and alert a vetoed exit; the verdict is returned only once it is recorded (ADR-016 rule 3)."""
        pending = self._pending_of(verdict) if isinstance(verdict, Approval) else None  # nothing can fail after the append
        self._ledger.append(KIND, review_record(
            proposal, verdict, engine=self.name, stage=STAGE, mode=self._mode, risk_hash=self._risk_hash,
            checks=checks or [], exposure_session=exposure.session if exposure is not None else None,
            created_at=created_at,
            halt_state=None if halt is None else {**halt.as_record(), "money": self._money.source}))
        self._reviewed.add(proposal.decision_id)
        if pending is not None:
            self._pending.append(pending)
        if isinstance(verdict, Vetoed) and proposal.action is not Action.BUY:
            self._alert_exit(proposal, verdict, exposure, created_at)
        return verdict

    def _repeated(self, p: Proposal) -> tuple[Reason, ...]:
        if p.decision_id in self._reviewed:
            return (Reason("ALREADY_REVIEWED", "this decision was already reviewed: one review per decision"),)
        return ()

    @staticmethod
    def _off_session(p: Proposal, newest: dt.date | None) -> Reason:
        """Juno's S12-P06 review, P2-1: a proposal for another session than the newest closed one, exits included, is
        reviewed against no close. Its review reads no exposure, keeps this close's pending approvals and never
        observes the halt book for its session (so no halt or alert is recorded for a past session); an approval for
        another session would be refused at submit anyway (``SimExecutor``: "approval … is for …")."""
        return Reason("STALE_SESSION", f"the decision is for {p.session.isoformat()}, and the newest session the "
                                       f"calendar says has closed is {newest.isoformat() if newest else 'none'}: risk "
                                       "reviews a decision only at the newest close (S12-P06)")

    # ------------------------------------------------------------------ send time (S13-P07; ARCHITECTURE §3.1)

    def check_account(self, snapshot: object, *, link: object, now: dt.datetime) -> Reason | None:
        """§3.1 check 1, before every send (S13-P07 task 4): ``risk.account.account_at_send`` on the executor's fresh
        ``BrokerReader.account()`` read, with risk's own mode and allow-list, so the executor never holds the list.
        None, or the refusal; the executor sends nothing on a refusal and records it in its journal."""
        return account_at_send(self._mode, snapshot, self._allow_list, now=now, link=link)

    @_own_reads
    def confirm(self, approval: Approval | str, *, send: str, read_id: str | None = None,
                stop: Decimal | None = None, trim: int = 0, joins_stop_group: bool = False,
                amend_from: Decimal | None = None) -> Approval | Vetoed:
        """§3.1 check 2, ``risk.confirm``, at send time (S13-P07 task 3; ARCHITECTURE §4 "Planned", DATA_CONTRACTS §3
        stage ``CONFIRM``): a fresh approval for this send, or a veto, appended to the ledger as a ``CONFIRM``
        ``risk_review`` before it is returned (ADR-016 rule 3). ``approval`` is an approval risk issued, or the id of
        one the ledger holds (after a restart, or for a stop days after its BUY: DATA_CONTRACTS §3, "What completes
        it"); the ledger's record is the one confirmed. ``send`` names the order:

        - ``ENTRY``: the BUY's bracket, its entry and its STP child (sized to the entry's quantity, R6-1). The approval
          must be the decision's newest, valid for the decision session in progress, and its decision never vetoed.
          New entries blocked by the settings veto it (``ENTRIES_BLOCKED``, as at review). The closes, the gap window
          and the spread window are read again, as are the halt state, the exposure and the account; the SI2601
          research and the approved legs are not (Juno's S13-P07 round 2, R2-1 (b)). The halt state is read now
          (``halt_state``; unreadable: vetoed, ``HALT_STATE_UNREADABLE``), the exposure
          rebuilt now from risk's own source (§4.3), and every sizing limit run again (``_size``), the settled cash as
          the smaller of risk's own count and IBKR's figure (``Exposure.settled_cash``), counting only what the
          exposure lists (every intent already written), never this close's other approvals. The spread rule runs
          again on a fresh read of its window (SPR, S13-P07 F2, ADR-020): a bar restated since the review can only
          shrink or veto the entry (``SPREAD_WIDE``, or ``SPREAD_UNKNOWN`` when the window is no longer whole). In
          LIVE and LIVE_READ_ONLY the D18 test cap is checked again from its code constants (``ceiling.D18``;
          ADR-002).
        - ``EXIT``: a TRIM's or an EXIT's exit legs. No halt blocks it. The one-seller check (``sellers.exit_vetoes``,
          ``STOP_RESTS`` and ``SHORT_SALE``; Juno's S12-P02 review N3) and the stacking check run on the fresh exposure;
          ``joins_stop_group`` is the executor's word that a full exit goes in the stop's OCA group (Invariant S b).
        - ``STOP``: a protective stop sent on its own, an amend, a re-place or a first stop (after a veto, or a crash
          between the entry and its child), in the always-allowed form (§3.1, §3.2): no halt blocks it, and the
          decision's veto does not (a veto is never final for protection, ADR-018 rule 4). Its quantity is Invariant S
          (a), ``sellers.stop_quantity``, from the ``open_orders_read`` named by ``read_id`` (Park 9): the shares held,
          less the TRIM (``trim``, or one the read shows working) and the sells Velocity cannot match, 0 when flat,
          which is a veto (``STOP_FLAT``; R4-3). ``stop`` is the price asked, checked by rule P (§5.2; S13-P07 task 6;
          ``velocity.risk.stop_price``) against a fresh reference risk reads itself (``_rule_p``): at or below the
          ceiling it goes as asked; inside the margin it is clamped down to the ceiling (``STOP_CLAMPED``, the one
          bounded loosening, told to the operator); through the reference (``STOP_THROUGH``: sold as the stop firing,
          S13-P09) or with no fresh reference (``STOP_NO_REFERENCE``) it is vetoed and escalated. ``amend_from`` names
          an amend's working stop price (its ``from_stop``): an amend that keeps it is not held back by P, one below it
          is ``STOP_WOULD_LOOSEN``, and a raise P would clamp to it or below is ``STOP_NOT_RAISED`` (the old stop
          stays). The approval is the position's BUY approval; the new one approves the protective leg alone, as a
          SELL STP GTC at the price rule P allows, valid for the session in progress.

        Every send passes the account (check 1 again, through risk's own account source) and contract checks. Risk
        may shrink or veto; it never enlarges an entry or an exit. Raises (nothing recorded, nothing sent) for an
        approval that ``verify`` refuses, one the ledger does not hold or holds otherwise, an approval that is not the
        decision's newest for an entry or an exit, or arguments that do not fit the send.

        **Every market input is this call's own** (Juno's S13-P07 round 2, R2-1 (a); ``_own_reads``): the closes and
        the industries (``_newest``, ``_industries``) are read afresh for each call, held for its length only (one read
        per security per call) and dropped when it returns, as the spread is (P1-1). So the process that reviewed and
        one restarted since give the same CONFIRM on the same ledger and store; a fresh read can only shrink or veto
        (``_terms``). The review's own per-close reads are put back for the rest of that close."""
        if send not in SENDS:
            raise ValueError(f"send is one of {', '.join(SENDS)}")
        if type(trim) is not int or trim < 0 or type(joins_stop_group) is not bool:
            raise ValueError("trim is whole shares, at least 0, and joins_stop_group True or False")
        if send == "STOP" and (type(stop) is not Decimal or not stop.is_finite() or stop <= 0):
            raise ValueError("a stop sent on its own names its price, a finite Decimal above zero")
        if amend_from is not None and (type(amend_from) is not Decimal or not amend_from.is_finite()
                                       or amend_from <= 0):
            raise ValueError("an amend's working stop price is a finite Decimal above zero")
        if send != "STOP" and (stop is not None or read_id is not None or trim or amend_from is not None):
            raise ValueError("stop, read_id, trim and amend_from belong to a stop sent on its own (send STOP)")
        created_at = self._market.now()
        session = self._market.last_closed_session()
        if session is None:
            raise LookupError("no session has closed yet: there is no decision session in progress")
        base = self._recorded_approval(approval)
        legs = _legs_of(base)
        sid, decision_id, con_id = base["security_id"], base["decision_id"], base.get("con_id")
        action = base.get("action")
        vetoes: list[Reason] = []
        checks: list[dict[str, object]] = []
        exposure: Exposure | None = None
        halt: HaltState | None = None
        rule: Verdict | None = None
        alert_at = created_at
        if send == "STOP":
            guard = next((g for g in legs if g.leg == "protective"), None)
            if action != "BUY" or guard is None:
                raise ValueError(f"approval {base['approval_id']} is no BUY's approval with a protective leg: a stop "
                                 "is confirmed from the approval of the BUY that opened its position")
            vetoes += self._account_vetoes()
            quantity, why, check, read_con, read_at = self._stop_size(read_id, sid, con_id, created_at, trim)
            vetoes += why
            vetoes += self._contract_vetoes_of(sid, read_con)
            checks += [check] if check is not None else []
            proposed = (Leg("protective", Side.SELL, Kind.STOP, quantity or guard.quantity, stop=stop,
                            tif=TimeInForce.GTC),)
            valid, reasons = session, (Reason("STOP_SIZED", "the protective stop sized to Invariant S (a) from the "
                                                            f"read {read_id} (ADR-018 rule 3; R4-3)"),)
            label, approved = "APPROVED", proposed
            if not vetoes:  # the stop IBKR shows working: an amend's own, or none beside a new one
                exposure, why = self._working_stop(sid, session, amend_from)
                vetoes += why
            if not vetoes:  # the price, once the quantity, the contract and the working stop stand (rule P, §5.2)
                assert stop is not None and read_at is not None  # checked above, and by _stop_size
                rule, record, alert_at = self._rule_p(sid, read_con, stop, amend_from, max(created_at, read_at))
                checks.append(record)
                if rule.result in RULE_P_VETOES:
                    vetoes.append(Reason(RULE_P_VETOES[rule.result], rule.why))
                elif rule.result == CLAMPED:
                    approved = (replace(proposed[0], stop=rule.price),)
                    reasons += (Reason("STOP_CLAMPED", rule.why),)
        else:
            self._check_newest(base, send)
            proposed, valid = legs, base["valid_for_session"]
            p = Proposal(decision_id, valid, sid, Action(action), (Reason("CONFIRM", "the send-time check"),),
                         legs=legs, con_id=con_id)
            if valid != session:
                vetoes.append(Reason("APPROVAL_STALE", f"the approval is for {valid.isoformat()}, and the decision "
                                                       f"session in progress is {session.isoformat()}: an approval "
                                                       "from T backs a send only before T+1's close (§3.1)"))
            if self._vetoed(decision_id):
                vetoes.append(Reason("APPROVAL_REVOKED", f"decision {decision_id} has a VETOED review: a veto is final "
                                                         "for its entries and exits (ADR-018 rule 4; R3-1)"))
            self._begin(session)
            exposure, why = self._exposure_at(session)
            vetoes += why
            vetoes += self._account_vetoes()
            vetoes += self._contract_vetoes_of(sid, con_id)
            quantity, shrink = None, []
            if send == "ENTRY":
                if not self._entries_allowed:  # read at start, as review reads it: a safety secret is missing
                    vetoes.append(Reason("ENTRIES_BLOCKED", "new entries are blocked: a safety secret is missing "
                                                            "(ADR-002 rule 7)"))
                try:  # read now, not at T (§3.1 check 2); a source that cannot answer stops entries only (§3.2)
                    halt = self.halt_state(session)
                except Exception as exc:
                    vetoes.append(Reason("HALT_STATE_UNREADABLE", f"the halt state could not be read now "
                                                                  f"({type(exc).__name__}): no new entry (S12-P05)"))
                if not vetoes and exposure is not None:
                    quantity, shrink, checks, why = self._size(p, exposure, pending=())
                    vetoes += why
                    if not why and self._mode in LIVE_MODES:
                        quantity, cap, check = self._d18(checks, quantity)
                        checks.append(check)
                        shrink += cap
                        if quantity <= 0:
                            vetoes += cap
                if halt is not None:
                    vetoes += halt.entry_vetoes(sid)
            elif exposure is not None:
                vetoes += exit_vetoes(exposure, sid, sum(g.quantity for g in legs), joins_stop_group=joins_stop_group)
            vetoes += self._stacked(p, exposure, pending=())
            if not vetoes:  # plain values: the entry and its stop shrink together, an exit never changes
                approved, label, reasons = self._terms(p, quantity, shrink)
        verdict: Approval | Vetoed
        if vetoes:
            verdict = Vetoed(decision_id, tuple(vetoes))
        else:  # issued only here and in review(), each recorded before it is returned (Juno's S12-P02 review, N1)
            verdict = issue(approval_id=self._new_id(decision_id), decision_id=decision_id, security_id=sid,
                            legs=approved, verdict=label, mode=self._mode, reasons=reasons, risk_hash=self._risk_hash,
                            valid_for_session=valid)
        self._ledger.append(KIND, confirm_record(
            base, proposed, verdict, send=send, engine=self.name, mode=self._mode, risk_hash=self._risk_hash,
            checks=checks, exposure_session=exposure.session if exposure is not None else None,
            halt_state=None if halt is None else {**halt.as_record(), "money": self._money.source},
            read_id=read_id, valid_for_session=valid, created_at=created_at))
        if isinstance(verdict, Vetoed):
            self._alert_confirm(send, base, verdict, alert_at, amend_from)
        elif rule is not None and rule.result == CLAMPED:  # the one bounded loosening: the operator is told (§5.2)
            self._alert(f"stop-clamped:{decision_id}:{rule.price}:{alert_slot(alert_at).isoformat()}",
                        f"the protective stop of {sid} was asked at {stop} and goes at {rule.price}: {rule.why}",
                        False, alert_at)
        return verdict

    def _recorded_approval(self, approval: Approval | str) -> dict[str, Any]:
        """The approving review the ledger holds for ``approval`` (verified first when it is an approval value);
        raises when there is none, or when the ledger's record is not this approval (another ledger, or a change)."""
        given = verify(approval) if not isinstance(approval, str) else None
        approval_id = approval if isinstance(approval, str) else given.approval_id  # type: ignore[union-attr]
        found = [r for r in self._ledger.records(KIND) if r.get("approval_id") == approval_id
                 and r.get("verdict") in ("APPROVED", "SHRUNK")]
        if len(found) != 1 or found[0].get("mode") != self._mode:
            raise LookupError(f"approval {approval_id} is not recorded once in this {self._mode} ledger: nothing to "
                              "confirm, nothing is sent")
        rec = found[0]
        if type(rec.get("valid_for_session")) is str:
            rec["valid_for_session"] = dt.date.fromisoformat(rec["valid_for_session"])
        if given is not None and (given.legs != _legs_of(rec) or given.decision_id != rec.get("decision_id")
                                  or given.security_id != rec.get("security_id")
                                  or given.valid_for_session != rec["valid_for_session"]):
            raise LookupError(f"approval {approval_id} differs from the ledger's record of it: nothing is sent")
        return rec

    def _check_newest(self, base: Mapping[str, Any], send: str) -> None:
        """An entry or an exit is confirmed from its decision's newest approval only, so a second confirm of an older
        one can never enlarge what a CONFIRM shrank (§3.1: risk never enlarges). A stop's own CONFIRM (``send``
        ``STOP``, its protective leg alone) is no newer approval of the entry or the exit."""
        newest = [r for r in self._ledger.records(KIND) if r.get("decision_id") == base["decision_id"]
                  and r.get("verdict") in ("APPROVED", "SHRUNK") and r.get("send") != "STOP"]
        newest = newest[-1] if newest else {}  # a stop's own CONFIRM approves its protection only, never the entry
        if newest.get("approval_id") != base["approval_id"]:
            raise ValueError(f"approval {base['approval_id']} is not decision {base['decision_id']}'s newest "
                             f"({newest.get('approval_id')} is): an {send.lower()} is confirmed from the newest only")
        roles = {g.get("leg") for g in base.get("legs", ())}
        if (send == "ENTRY") != (base.get("action") == "BUY") or (send == "ENTRY" and "entry" not in roles) or (
                send == "EXIT" and roles != {"exit"}):
            raise ValueError(f"approval {base['approval_id']} of a {base.get('action')} is no {send.lower()}")

    def _vetoed(self, decision_id: str) -> bool:
        return any(r.get("decision_id") == decision_id and r.get("verdict") == "VETOED"
                   for r in self._ledger.records(KIND))

    def _stop_size(self, read_id: str | None, security_id: str, con_id: int | None, at: dt.datetime,
                   trim: int) -> tuple[int | None, list[Reason], dict[str, object] | None, int | None,
                                       dt.datetime | None]:
        """Invariant S (a) for a stop sent on its own, from the ``open_orders_read`` the executor took for this send
        (Park 9; ARCHITECTURE §3.1): (quantity, vetoes, check, the read's con_id, the read's time when it backs the
        send, for rule P's check time; else None). The read is of risk's mode, the
        security and its ``con_id``, the newest of that ``con_id``, named by no intent yet (one read backs one send),
        taken during this event (at or after the engine clock's now) with the link ``CONNECTED`` at every request
        and return; anything else sends nothing (a protective send is then escalated, §5.2 rule P)."""
        if read_id is None:
            return None, [Reason("NO_READ", "a stop sent on its own is sized from a fresh open_orders_read named in "
                                            "read_id (ARCHITECTURE §3.1, Park 9)")], None, con_id, None
        reads = list(self._ledger.records(READ_KIND))
        read = next((r for r in reads if r.get("read_id") == read_id), None)
        if read is None:
            return None, [Reason("READ_UNKNOWN", f"read {read_id} is not in the ledger")], None, con_id, None
        mine = read.get("con_id")
        why: list[str] = []
        if read.get("mode") != self._mode or read.get("security_id") != security_id or (
                con_id is not None and mine != con_id):
            why.append(f"it is of {read.get('mode')} {read.get('security_id')} (con_id {mine}), not this send's")
        if [r.get("read_id") for r in reads if r.get("con_id") == mine][-1:] != [read_id]:
            why.append("it is not the newest read of its con_id")
        if any(i.get("read_id") == read_id for i in self._ledger.records("order_intent")):
            why.append("it already backs an intent: one read backs one send")
        taken = _when(read.get("orders_as_of"))
        if taken is None or taken < at:
            why.append(f"it was taken at {read.get('orders_as_of')}, before this event ({at.isoformat()})")
        states = (read.get("link") or {}).get("states") or []
        if not states or any(s != "CONNECTED" for s in states):
            why.append("the link was not CONNECTED at every request and return")
        if why:
            return None, [Reason("READ_REFUSED", f"read {read_id} backs no send: {'; '.join(why)} (ARCHITECTURE §3.1, "
                                                 "Park 9)")], None, mine if type(mine) is int else con_id, None
        actions = {d.get("decision_id"): d.get("action") for d in self._ledger.records("decision")}
        try:
            inputs = read_stop_inputs(read, self._ledger.records("order_intent"), actions)
            inputs["trim"] = max(trim, inputs["trim"])  # one exit at a time: the TRIM made room for, or the one seen
            quantity = stop_quantity(**{k: max(0, v) for k, v in inputs.items()}) if inputs["held_used"] >= 0 else 0
        except ValueError as exc:
            return None, [Reason("READ_REFUSED", f"read {read_id} backs no send: {exc}")], None, mine, None
        check: dict[str, object] = {"check": "invariant_s", "read_id": read_id, **inputs, "allows": quantity}
        if quantity <= 0:
            return 0, [Reason("STOP_FLAT", f"Invariant S (a) from read {read_id} is 0 (held {inputs['held_used']}, "
                                           f"protected {inputs['protected']}): no stop, and an approved 0 backs none "
                                           "(ADR-018 rule 3; R4-3)")], check, mine, None
        return quantity, [], check, mine, taken

    def _working_stop(self, security_id: str, session: dt.date,
                      amend_from: Decimal | None) -> tuple[Exposure | None, list[Reason]]:
        """The position's stop as IBKR shows it, from risk's own fresh exposure (§4.3), never the caller's word: an
        amend's ``amend_from`` must be the price of the one protective stop working there, so "may only tighten" and
        an amend that keeps its price are judged against IBKR's stop (``STOP_AMEND_UNSEEN`` otherwise); a place, a
        re-place or a first stop goes only while no protective stop works there, since a stop changes only by amend
        and never beside a second one (``STOP_WORKING``; Invariant S d). An unreadable exposure is a veto. Returns the
        exposure read (for the record) and the vetoes."""
        exposure, why = self._exposure_at(session)
        if exposure is None:
            return None, why
        stops = exposure.orders(security_id, "protective")
        if amend_from is not None and (len(stops) != 1 or stops[0].stop != amend_from):
            shown = ", ".join(str(o.stop) for o in stops) or "none"
            return exposure, [Reason("STOP_AMEND_UNSEEN", f"the amend is computed from a working stop at "
                                                          f"{amend_from}, and IBKR shows {shown} for {security_id}: "
                                                          "risk judges an amend against the stop IBKR shows "
                                                          "(ADR-018; ARCHITECTURE §4.2, AMEND_STALE)")]
        if amend_from is None and stops:
            return exposure, [Reason("STOP_WORKING", f"a protective stop of {security_id} already works at "
                                                     f"{stops[0].stop}: it changes only by amend, never beside a "
                                                     "second stop (Invariant S d)")]
        return exposure, []

    def _rule_p(self, security_id: str, con_id: int | None, stop: Decimal, amend_from: Decimal | None,
                at: dt.datetime) -> tuple[Verdict, dict[str, object], dt.datetime]:
        """Rule P on a stop sent on its own (§5.2; S13-P07 task 6; ``velocity.risk.stop_price``): (the verdict, its
        ``rule_p`` check, the check's time). The reference is read now from risk's own sources, never a caller's:
        IBKR's delayed last trade (``References.prices``) and the newest closed session's bar on risk's market view.
        ``at`` is the later of the engine clock's now and the send's read (``orders_as_of``); the check's time is the
        later of ``at`` and the price's arrival (``known_at``), each stamped at or before the check. An amend that
        keeps or lowers its working stop's price reads nothing."""
        reference: Reference | None = None
        missing = ""
        if amend_from is None or stop > amend_from:  # a price to check: not an amend that keeps or lowers it
            refs = self._references
            if refs is None:
                missing = ("risk has no reference source wired (References: IBKR's delayed prices and the exchange "
                           "calendar; the live wiring gives them, S13-P08)")
            else:
                trade, problem = read_trade(refs.prices, con_id)
                at = max(at, trade.known_at) if trade is not None else at
                last = self._market.last_closed_session()
                bars = self._bars(security_id, last, 0) if last is not None else None
                try:  # a calendar that cannot place the time is no reference: the stop waits, escalated
                    found = fresh_reference(at, refs.sessions, trade=trade, close=bars[-1] if bars else None)
                except Exception as exc:
                    found = f"the exchange calendar could not place {at.isoformat()} ({type(exc).__name__})"
                if isinstance(found, Reference):
                    reference = found
                else:
                    missing = "; ".join(x for x in (found, problem) if x)
        verdict = rule_p(stop, reference, amend_from=amend_from, missing=missing)
        return verdict, as_check(verdict, reference, asked=stop, at=at, amend_from=amend_from), at

    @staticmethod
    def _d18(checks: list[dict[str, object]], quantity: int) -> tuple[int, list[Reason], dict[str, object]]:
        """The D18 test cap at send time in LIVE and LIVE_READ_ONLY (§3.1 check 2; ADR-002 rule 3), from its code
        constants, never the settings: one position at most ``D18['max_position_usd']`` and all of them at most
        ``D18['total_capital_usd']``, counting what the sizing counted (held, working and this entry)."""
        by = {c["check"]: c for c in checks}
        position, total = by["max_position_usd"], by["total_capital_usd"]
        price = position["price"]
        assert isinstance(price, Decimal)
        allows = min(_floor((D18["max_position_usd"] - position["in_name"]) / price),  # type: ignore[operator]
                     _floor((D18["total_capital_usd"] - total["invested"]) / price))  # type: ignore[operator]
        check: dict[str, object] = {"check": "d18_test_cap", "position_limit": D18["max_position_usd"],
                                    "total_limit": D18["total_capital_usd"], "in_name": position["in_name"],
                                    "invested": total["invested"], "price": price, "allows": allows}
        if allows >= quantity:
            return quantity, [], check
        return allows, [Reason("D18_TEST_CAP", f"D18's code ceiling, {D18['max_position_usd']} USD a position and "
                                               f"{D18['total_capital_usd']} USD in all, allows {allows} shares "
                                               "(ADR-012; ADR-002 rule 3)")], check

    def _alert_confirm(self, send: str, base: Mapping[str, Any], verdict: Vetoed, at: dt.datetime,
                       amend_from: Decimal | None = None) -> None:
        """A vetoed stop leaves a position without the stop it needed: urgent, unless it was vetoed only because
        Invariant S (a) is 0 (flat). Its id carries the ``risk.unprotected_alert_minutes`` window of the check's time
        (``stop_price.alert_slot``), so while the executor keeps trying the operator is told at once and again every
        window, not at every attempt (§5.2 rule P, "No fresh reference price"). An amend refused only on its price
        leaves the working stop IBKR shows in place (``_working_stop`` checked it): told, not urgent. A vetoed exit is
        told as review tells one (N2), unless only a sell already working stopped it. A vetoed entry is not alerted
        (D19)."""
        codes = sorted({r.code for r in verdict.reasons})
        slot = alert_slot(at).isoformat()
        if send == "STOP" and amend_from is not None and set(codes) <= set(RULE_P_VETOES.values()):
            self._alert(f"stop-amend-vetoed:{base['decision_id']}:{slot}",
                        f"the amend of {base['security_id']}'s stop was not sent ({', '.join(codes)}: "
                        f"{'; '.join(r.text for r in verdict.reasons)}); the working stop at {amend_from} stays",
                        False, at)
        elif send == "STOP" and codes != ["STOP_FLAT"]:
            self._alert(f"stop-confirm-vetoed:{base['decision_id']}:{slot}",
                        f"the protective stop of {base['security_id']} was vetoed at send time ({', '.join(codes)}: "
                        f"{'; '.join(r.text for r in verdict.reasons)}): it is not sent. Check the position's stop in "
                        "TWS (RK-4)", True, at)
        elif send == "EXIT" and set(codes) - QUIET_VETOES:
            self._alert(f"exit-confirm-vetoed:{base['decision_id']}", f"the {base.get('action')} of "
                        f"{base['security_id']} was vetoed at send time ({', '.join(codes)}): it is not sent; the "
                        "position's resting stop still protects it", False, at)

    # ------------------------------------------------------------------ halts and the kill switch (S12-P05)

    def _begin(self, session: dt.date) -> None:
        """A new close: earlier approvals are in the exposure now, and closes and industries are read afresh. At
        ``confirm`` they are read afresh for every call, not only per close (R2-1: ``confirm`` gives each call its own
        reads); the spread window is never kept at all (P1-1)."""
        if self._session != session:
            self._session, self._pending, self._newest, self._industries = session, [], {}, {}

    @property
    def halts(self) -> HaltBook:
        return self._halts

    @property
    def alerts(self) -> AlertSink | None:
        """The operator's alert outbox (PAPER and LIVE always have one); the engine loop records its HOLD alerts
        there when it is given none of its own."""
        return self._alerts

    @property
    def money(self) -> HaltMoney:
        """The halts' money source in this mode (S12-P05), named in every review record."""
        return self._money

    def observe_close(self, session: dt.date) -> HaltState:
        """Record the account at ``session``'s close in the halt book, once, before any review: the engine loop calls
        it at every close, so a close with no proposal is counted too. Returns the session's halt state.

        Only the newest session the clock's calendar says has closed is observed, as ``review`` decides a proposal for
        any other one first (``STALE_SESSION``). Any other session raises ValueError before anything is read, reset or
        recorded: an older one would make risk forget this close's approvals (a second BUY of a security approved at
        this close would pass) and observe the halt book for a past session on an exposure that is not of it, and a
        later one has not closed (Juno's S12-P06 round 2, R2-P3-2). ``run()`` passes the CLOSE event's session, which
        is always the newest closed one (``velocity.engine.clock``)."""
        newest = self._market.last_closed_session()
        if session != newest:
            raise ValueError(f"observe_close({session.isoformat()}): the newest session the calendar says has closed "
                             f"is {newest.isoformat() if newest else 'none'}; risk observes only the newest close, and "
                             "nothing was read, reset or recorded (S12-P06)")
        self._begin(session)
        exposure, _ = self._exposure_at(session)
        return self._halt_state(session, exposure)

    def halt_state(self, session: dt.date | None = None) -> HaltState:
        """The halts binding decision ``session`` (by default the one in progress: the last closed session), read
        fresh from the book: the send-time check reads this, never the review's copy (ARCHITECTURE §3.1 check 2)."""
        if session is None:
            session = self._market.last_closed_session()
            if session is None:
                raise LookupError("no session has closed yet: there is no decision session in progress")
        state = self._halts.state(session)
        if self._history is not None:  # PAPER, LIVE_READ_ONLY and LIVE: the halt file against the ledger (F1)
            if state.problem is None:  # the file read whole, so every halt and release the book holds is in it
                self._record_history()
            checked = self._history.check(state, self._halts.halts())
            if checked is not state:  # its own alert: a store problem earlier in the session must not hide it
                self._alert(f"halt-history:{session.isoformat()}", f"the halt state cannot be trusted "
                            f"({checked.problem}): no new entries until it is repaired", True, self._market.now())
            state = checked
        self._alert_halts(state)
        return state

    def _record_history(self) -> None:
        """Each halt and release the halt file holds that the ledger does not, as a ``halt_event``, after the file
        holds it (S14-P09; Juno's S12-P05 review P3-4; ``velocity.risk.halt_history``); a release with the facts of
        the file's halt it ends (Juno's S14-P09 review round 4, P2-1). A record the ledger refuses is tried again at
        the next read and alerts the operator once; it never stops a review, a cancel or a sale: the halt file still
        binds, and each review's ``halt_state`` names every halt binding its session. A write that fails breaks the
        ledger (``AppendLog``), and the run stops as for any ledger failure (round 4, P3-1)."""
        halts = self._halts.halts()
        of = {h.halt_id: h for h in halts}  # a file read whole: each release names one of its halts
        for item in (*halts, *self._halts.releases()):
            halt = None if type(item) is Halt else of.get(item.halt_id)
            if type(item) is not Halt and halt is None:  # a release whose halt the file lacks: it ends nothing
                continue
            key = event_key(item, halt)
            if key in self._recorded:
                continue
            try:
                self._ledger.append(EVENT_KIND, event_record(item, mode=self._mode, recorded_by=RECORDED_BY,
                                                             halt=halt))
            except Exception as exc:
                self._alert(f"halt-history:{key[0]}:{item.halt_id}", f"the ledger did not record the {key[0]} of "
                            f"{item.halt_id} ({type(exc).__name__}); the halt file holds it and it binds. A refused "
                            "record is tried again at the next check; a failed write breaks the ledger, and the run "
                            "stops at its next ledger write", True, self._market.now())
                return
            self._recorded.add(key)

    def _halt_state(self, session: dt.date, exposure: Exposure | None) -> HaltState:
        if session not in self._observed:
            equity = self._equity(exposure, session)
            quiet = exposure is not None and not exposure.holdings and \
                not any(s.session == session for s in exposure.sales)
            self._halts.observe(session, equity, limits=self._limits, section_7=self._section_7, quiet=quiet,
                                at=self._market.now())
            self._observed.add(session)  # only once recorded: a close whose observe raised is observed again
        return self.halt_state(session)

    def _equity(self, exposure: Exposure | None, session: dt.date) -> Decimal | None:
        """The account's figure at the close: its cash from the mode's money source (``HaltMoney``), net of every
        commission and fee, plus each holding at the close: in DEV and BACKTEST the newest close the limits use, in
        the connected modes only the session's own (``_own_close``); None when the exposure, the cash or a mark
        cannot be read (fail closed)."""
        if exposure is None:
            return None
        try:
            cash = self._money.cash(session, exposure)
        except Exception:  # a source that cannot answer is an unknown figure, never a guess
            return None
        if type(cash) is not Decimal or not cash.is_finite():
            return None
        total = cash
        for security, quantity in exposure.holdings.items():
            mark = self._close(security, session) if self._mode in SIM_MODES else self._own_close(security, session)
            if mark is None:
                return None
            total += Decimal(quantity) * mark
        return total

    def _own_close(self, security_id: str, session: dt.date) -> Decimal | None:
        """PAPER, LIVE_READ_ONLY and LIVE value a holding for the halts only at ``session``'s own close (Juno's S12-P05
        review P1-2): a bar not yet known at the decision event leaves the figure unknown, a daily halt, so the day's
        loss can never halt a session late. A replay keeps the limits' 31-day mark (a halted stock has no bar). The
        same test as the stale-bar veto (``_stale_bars``), on the same cached read."""
        bar = self._newest_bar(security_id, session)
        return bar.close if bar is not None and bar.session == session else None

    def cancels(self) -> tuple[HaltCancel, ...]:
        """The working orders the halts cancel now, from risk's own exposure, for the decision session in progress:
        each entry under CANCEL_PENDING_ENTRIES, FLATTEN or a daily or total loss halt (``Row.entries_cancelled``;
        Juno's S12-P05 review P2-5), and under FLATTEN each exit that is not market-on-open
        (one that may never fill would hold back the shares FLATTEN sells; a market-on-open exit sells them at the
        next open anyway). Never a protective stop. None when the exposure cannot be read: then no new entry is
        approved anyway. Each names its order and every halt that cancels it, with its trigger and policy
        (``HaltCancel``), so the engine loop's journal says why each was cancelled (S13-P03; Juno's S12-P05 review
        P3-3).

        Never an order with no Velocity decision (``halts.has_decision``; S13-P07 F3, ADR-018 rules 3 and 5): the
        operator's own, or one of Velocity's the ledger cannot match (Velocity's client id, no ``orderRef``, keys no
        intent records), which the writer would not refuse. It is kept and the operator is told, urgent, once per
        order and halt (``_alert_kept``). Under FLATTEN that is every seller with no decision (``_seller``, the test
        by which ``kill_sales`` holds its sale back), whatever its type or role: one the reader values as
        market-on-open (a ``MKT``, or a type Velocity does not model, such as ``STP LMT``, which may rest for weeks)
        holds FLATTEN's sale back as much as a limit does (Juno's F3 review, P2-1). Its role stays as the reader gives
        it (N3): a kept BUY still counts in the caps and the settled cash, and a kept sell still holds back an exit and
        FLATTEN's sale in its security."""
        session = self._market.last_closed_session()
        if session is None:
            return ()
        exposure, why = self._exposure_at(session)
        if exposure is None or why:
            return ()
        state = self.halt_state(session)
        out: list[HaltCancel] = []
        for security, orders in sorted(exposure.working.items()):
            entries, exits = state.cancelling(security), state.flattening(security)
            for o in orders:
                halts = entries if o.leg == "entry" else exits if _seller(o) else ()
                if not halts:
                    continue
                if not has_decision(o.decision_id):  # before the type test: any kept sell is told (P2-1)
                    self._alert_kept(o, halts)
                elif _cancelled_by_role(o):
                    out.append(HaltCancel(o.order_id, o.decision_id, security, o.leg, session, halts))
        return tuple(out)

    def kill_sales(self, session: dt.date) -> list[Proposal]:
        """The sales the halts ask for at ``session``'s close, as proposals the engine reviews like any other: REDUCE
        sells its explained excess once (a TRIM, or an EXIT when it is every share): it is not proposed once a sale of
        it was reviewed at any close (``_sold``), and is proposed again at the next close when the close that decided it
        died before its review (Juno's S13-P03 review, P1-1); FLATTEN, only ever the operator's command, sells every
        share held in its scope at each close until flat. Market-on-open, as a TRIM must be (ADR-018 rule 3). None while
        risk cannot read its exposure.

        A security in which a sell other than its protective stop works (``_sellers``), or an exit was approved at this
        close, is skipped, not proposed: its review would be ``DUPLICATE_ORDER``, and REDUCE's one sale would then never
        come again (Juno's S12-P06 review, P2-2). So a FLATTEN written between a close's cancels and these sales (the
        operator's command tool, another process) finds a resting exit still listed and sells nothing beside it, and
        neither does one whose exit's cancel IBKR has not confirmed: the exposure lists such an order until it ends
        (IBKR's open orders show it ``PendingCancel``; S13's reader contract), Juno's S12-P05 review P3-8. The sale
        comes at the first close after that sell ends, as FLATTEN's does (ADR-018 rule 4: one seller at a time). A
        sale still held back at a later close than the first one this process held it back at is told to the operator,
        urgent, once per halt and security (``_alert_held_back``; Juno's S12-P06 round 2, R2-P3-4): a sell that never
        ends (IBKR's ``PendingCancel`` or an unknown state, or one placed by hand) would hold it back indefinitely. A
        kill sale that risk vetoes anyway is always alerted (``_alert_exit``), and so is the operator's selling kill on
        a security risk neither holds nor has an order in (``_alert_unheld``; Juno's S14-P09 review, P2-4)."""
        exposure, why = self._exposure_at(session)
        if exposure is None or why:
            return []
        state = self.halt_state(session)
        out: list[Proposal] = []
        for halt in state.selling():
            self._alert_unheld(halt, exposure, session)
            decision_id = sale_id(halt, session)
            reduce = halt.policy is Policy.REDUCE
            if reduce and self._sold(halt):  # REDUCE's once: any close's sale of it reviewed, approved or vetoed
                continue
            names = sorted(exposure.holdings) if halt.security_id is None else [halt.security_id]
            for security in names:
                free = exposure.held(security) - sum(o.quantity for o in exposure.orders(security, "exit"))
                quantity = min(free, halt.quantity) if reduce else free
                one = decision_id if halt.security_id is not None else f"{decision_id}/{security}"
                sellers = self._sellers(exposure, security)
                stacked = bool(sellers) or (
                    self._session == session and self._exits_approved(security) > 0)  # this close's approvals only
                # a sale held back past one close is told (R2-P3-4)
                self._alert_held_back(halt, security, session, sellers, stacked and exposure.held(security) > 0)
                if quantity <= 0 or one in self._reviewed or stacked:
                    continue
                action = Action.EXIT if quantity == exposure.held(security) else Action.TRIM
                leg = Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, quantity, tif=TimeInForce.DAY)
                out.append(Proposal(one, session, security, action, (self._sale_reason(halt),), legs=(leg,),
                                    feature_versions={"kill_switch": "halts.v1"}))
        return out

    def _sold(self, halt: Halt) -> bool:
        """Whether a sale of ``halt`` was reviewed at any close, approved or vetoed, by this process or one before it
        (``_reviewed`` is read from the ledger's reviews at startup). A sale whose decision is recorded but whose review
        is not (the process died between the two) is not sold: it is proposed again at the next close (``sale_id``;
        Juno's S13-P03 review, P1-1)."""
        return any(is_sale_of(halt, d) for d in self._reviewed)

    @staticmethod
    def _sale_reason(halt: Halt) -> Reason:
        if halt.policy is Policy.FLATTEN:
            return Reason("KILL_FLATTEN", f"the operator's kill command, FLATTEN ({halt.words}): sold at the next open "
                                          f"({halt.halt_id})")
        return Reason("KILL_REDUCE", f"REDUCE: {halt.quantity} shares above what risk approved, explained by "
                                     f"Velocity's own executions, sold at the next open ({halt.halt_id})")

    def _alert(self, alert_id: str, text: str, urgent: bool, at: dt.datetime) -> None:
        """Telemetry (ARCHITECTURE §1): nothing reads its answer, and a sink that raises never changes a verdict or
        stops a review (``Alerts.add`` logs its own failures; decision code has no logger)."""
        if self._alerts is None:
            return
        try:
            self._alerts.add(alert_id, text, urgent=urgent, at=at)
        except Exception:
            return

    def _alert_halts(self, state: HaltState) -> None:
        """Each halt and release once, and each pending result past its deadline (urgent); a store that cannot be
        read or kept (urgent). Telemetry only (ARCHITECTURE §1)."""
        if self._alerts is None:
            return
        now = self._market.now()
        if state.problem:
            self._alert(*state_alert(state), now)
        for h in state.halts:  # the texts are halts.halt_alert's, shared with S18-P06's wall-clock monitor
            self._alert(*halt_alert(h), now)
        for r in self._halts.releases():
            self._alert(f"released:{r.halt_id}", f"{r.halt_id} released by {r.by} ({r.words}); it ends after "
                        f"{r.after.isoformat()}", False, now)
        # UNRESOLVED: once, with its key and age (Finch's S5 note, rule 5). Here only at the engine's events, on the
        # event clock; the monitor checks the wall clock between them (Juno's S12-P05 review P2-2)
        for p in self._halts.overdue(now):
            self._alert(*overdue_alert(p, now), now)

    def _alert_exit(self, p: Proposal, verdict: Vetoed, exposure: Exposure | None, at: dt.datetime) -> None:
        """Juno's S12-P02 review N2: an exit risk vetoes on a held position (or one whose exposure cannot be read) is
        not left stuck silently. A veto only for a short sale, a repeated review or a sell already working is not one
        (``QUIET_VETOES``). The kill switch's own sale (``KILL_CODES``) is alerted, urgent, whatever vetoed it, since
        REDUCE proposes its sale once (Juno's S12-P06 review, P2-2); only a repeated review of it stays quiet: its
        first review's verdict stands (an approval sent, or a veto alerted then)."""
        codes = sorted({r.code for r in verdict.reasons})
        kill = next((r for r in p.reasons if r.code in KILL_CODES), None)
        if kill is not None:
            if "ALREADY_REVIEWED" in codes:
                return
        elif not set(codes) - QUIET_VETOES or (exposure is not None and exposure.held(p.security_id) <= 0):
            return
        what = f"the kill switch's {p.action.value}" if kill is not None else f"the {p.action.value}"
        asked = f" The halt asked for it: {kill.text}." if kill is not None else ""
        self._alert(f"exit-vetoed:{p.decision_id}", f"{what} of {p.security_id} decided on {p.session.isoformat()} "
                    f"was vetoed by risk ({', '.join(codes)}): it is not sent; the position's resting stop still "
                    f"protects it. Check its contract and the account.{asked}", kill is not None, at)

    def _alert_unheld(self, halt: Halt, exposure: Exposure, session: dt.date) -> None:
        """Juno's S14-P09 review, P2-4: the operator's selling kill (FLATTEN or REDUCE on one security) that names a
        security risk neither holds nor has an order in sells nothing. The likely cause is an id on the wrong venue
        (``NYSE:AAPL`` for the ``NASDAQ:AAPL`` Velocity holds), so the operator is told, urgent, once per halt, with
        any id of the same ticker that risk holds or has an order in. An entry approved at this close is an order (not
        yet in the exposure). No alert once the id has proved right: the security was held or had an order at an
        earlier close of this process (a working entry the FLATTEN cancelled), or a sale of the halt's own was reviewed,
        approved or vetoed (the ledger's, so a restart keeps it; a vetoed one is ``_alert_exit``'s). A position its
        stop sold before the halt's first sale, after a restart, reads the same, and the text says so. A halt
        reconciliation trips names a security from IBKR's own holdings, so it is not checked. Telemetry only: it never
        raises, and no sale, verdict or cancel changes (ARCHITECTURE §1)."""
        try:
            security = halt.security_id
            if self._alerts is None or security is None or halt.trigger is not Trigger.OPERATOR_KILL \
                    or halt.halt_id in self._proved:
                return

            def busy(sid: str) -> bool:  # risk holds it or has an order in it
                return bool(exposure.held(sid) or exposure.working.get(sid))

            if busy(security) or (self._session == session and any(p.security_id == security for p in self._pending)):
                self._proved.add(halt.halt_id)
                return
            if self._sold(halt):
                return
            ticker = security.partition(":")[2]
            alike = sorted(s for s in {*exposure.holdings, *exposure.working}
                           if s.partition(":")[2] == ticker and busy(s))
            hint = f" Risk holds or has an order in {', '.join(alike)}." if alike else ""
            self._alert(f"kill-unheld:{halt.halt_id}", f"{halt.trigger.value} halt, {halt.policy.value} on "
                        f"{security} ({halt.halt_id}), sells nothing: at {session.isoformat()}'s close risk neither "
                        f"holds {security} nor has an order in it.{hint} If Velocity held none of it, or a sale "
                        "already emptied it, nothing is wrong. Otherwise the id is wrong: Velocity keys a stock by "
                        "VENUE:TICKER, its primary US listing; send the kill command again on the right id.", True,
                        self._market.now())
        except Exception:
            return

    def _alert_held_back(self, halt: Halt, security: str, session: dt.date, sellers: list[WorkingOrder],
                         waits: bool) -> None:
        """Juno's S12-P06 round 2, R2-P3-4: ``kill_sales`` holds a halt's sale of ``security`` back while another sell
        works there or an exit was approved at this close (``waits``: shares are held and the sale is skipped for
        that). One close of it is normal: a market-on-open sell sells at the next open, and a cancel IBKR has not yet
        confirmed is gone by the next close. A sale held back again at a later close than the first one this process
        held it back at is told, urgent, once per halt and security, naming the sells it waits on: otherwise the
        operator would hear only the halt's own first alert while a sell that never ends held REDUCE's or FLATTEN's
        sale back. A close where the sale is not held back starts the count again; FLATTEN's own sale of a close is
        market-on-open, so it never works past the next open and never counts as a second close's wait. Kept in memory
        only, so after a restart the alert comes one close later (INFERRED acceptable: the halt was told when it
        tripped, and FLATTEN's ``cancels`` tells each kept sell with no decision). Telemetry only: nothing reads the
        count but this alert, it never raises, and no sale, verdict or cancel changes (ARCHITECTURE §1)."""
        try:
            if self._alerts is None:
                return
            key = (halt.halt_id, security)
            if not waits:
                self._waits.pop(key, None)
                return
            first = self._waits.setdefault(key, session)
            if session <= first:
                return
            found = ", ".join(_order_text(o) for o in sellers) or "an exit approved at this close"
            what = f"{halt.quantity} shares of" if halt.policy is Policy.REDUCE else "every share of"
            text = (f"{halt.trigger.value} halt ({halt.policy.value}, {halt.halt_id}) has waited since "
                    f"{first.isoformat()}'s close to sell {what} {security}, and at {session.isoformat()}'s close it "
                    f"still waits: a sell works there ({found}). Velocity never places a second sell beside it (one "
                    "seller, ADR-018 rule 3), so the sale goes only at the first close after that sell ends. If that "
                    "order should not be working (IBKR shows it pending cancel or in an unknown state, or it was placed "
                    "by hand), cancel it in TWS.")
            self._alert(f"kill-held-back:{halt.halt_id}:{security}", mask_accounts(text), True, self._market.now())
        except Exception:
            return

    def _alert_kept(self, order: WorkingOrder, halts: tuple[Halt, ...]) -> None:
        """S13-P07 F3 (ADR-018 rules 3 and 5; ``docs/designs/S13-P07_F2_F3_DESIGN_2026-12-09.md`` §3.2 item 3): a
        working order the halts would cancel that carries no Velocity decision is kept, and the operator is told,
        urgent, once per order and halt. The id names the order's key (``perm/<n>`` or ``<client>/<order>``, never an
        account id), its security and side (two orders without a ``permId`` can share a key: Juno's round 1, P3-8) and
        the halt, so the outbox dedupes it across the events that call ``cancels`` again. A kept BUY's shares, if it
        fills, get no stop from Velocity (rule 5: never adopted; P2-3); a kept sell holds FLATTEN's sale of its security
        back (``kill_sales``, one seller). A sell the halt would not cancel even with a decision (one valued as
        market-on-open) is said to be found working, not to be one the halt would cancel; one valued so that carries a
        limit or a stop is "an order type Velocity does not model", never "MOO" (Juno's F3 review, P2-1); an unpriced
        one (a ``MOC``, say) still reads "MOO", since ``WorkingOrder`` keeps no IBKR type text. Telemetry only: it never
        raises, and no verdict, cancel or sale changes (ARCHITECTURE §1)."""
        try:
            if self._alerts is None:
                return
            prices = [f"{name} {value}" for name, value in (("limit", order.limit), ("stop", order.stop))
                      if value is not None]
            price = f" at {' and '.join(prices)}" if prices else ""
            side, size = order.side.value, f"{order.quantity} {order.security_id}"
            if order.kind is Kind.MARKET_ON_OPEN and prices:  # the reader's fail-closed value of an unknown type
                what = f"{side} {size}, an order type Velocity does not model,"
            else:
                what = f"{side} {order.kind.value} {size}"
            what += f"{price} (order {order.order_id})"
            lead = f"would cancel {what}, but it carries" if _cancelled_by_role(order) else \
                f"finds {what} working, with"
            now = self._market.now()
            for halt in halts:
                text = (f"{halt.trigger.value} halt ({halt.policy.value}, {halt.halt_id}) {lead} no Velocity "
                        "decision, so it is kept. Velocity never cancels an order it did not place or cannot match "
                        "(ADR-018 rules 3 and 5): cancel it in TWS if the halt should cover it.")
                if order.side is Side.BUY:
                    text += (" It is a BUY: if it fills, Velocity will not protect or sell those shares: cancel it in "
                             "TWS, or place its stop there.")
                elif halt.policy is Policy.FLATTEN:
                    text += (f" FLATTEN sells nothing in {order.security_id} while it works (one seller, ADR-018 "
                             "rule 3).")
                self._alert(f"kept-order:{order.order_id}:{order.security_id}:{order.side.value}:{halt.halt_id}",
                            mask_accounts(text), True, now)
        except Exception:
            return

    @staticmethod
    def _terms(p: Proposal, quantity: int | None, shrink: list[Reason]) -> tuple[tuple[Leg, ...], str,
                                                                               tuple[Reason, ...]]:
        """The approved legs, APPROVED or SHRUNK, and the reasons; plain values, never an approval. The entry and its
        protective stop shrink together."""
        legs = p.legs
        if quantity is not None and quantity < next(g.quantity for g in legs if g.leg == "entry"):
            legs = tuple(replace(g, quantity=quantity) if g.leg in ("entry", "protective") else g for g in legs)
        if legs != p.legs:
            return legs, "SHRUNK", tuple(shrink)
        return legs, "APPROVED", (Reason("WITHIN_LIMITS", "every risk check passed (S12-P02)"),)

    def _new_id(self, decision_id: str) -> str:
        """A fresh approval id that the ledger does not already hold (one from an earlier process is skipped)."""
        approval_id = new_approval_id("RISK", decision_id)
        while approval_id in self._used_ids:
            approval_id = new_approval_id("RISK", decision_id)
        self._used_ids.add(approval_id)
        return approval_id

    def _pending_of(self, approval: Approval) -> _Pending:
        entry = next((g for g in approval.legs if g.leg == "entry"), None)
        value = outlay = ZERO
        if entry is not None:
            price = self._entry_price(entry, self._close(approval.security_id, approval.valid_for_session))
            if price is not None:
                value = Decimal(entry.quantity) * price
                outlay = self._outlay(entry.quantity, price, approval.valid_for_session, entry.kind is Kind.STOP)
        exits = sum(g.quantity for g in approval.legs if g.leg == "exit")
        return _Pending(approval.security_id, value, exits, outlay, entry.quantity if entry is not None else 0)

    # ------------------------------------------------------------------ vetoes for every proposal

    def _exposure_at(self, session: dt.date) -> tuple[Exposure | None, list[Reason]]:
        try:
            exposure = self._exposure_source.exposure()
        except Exception as exc:  # a source that cannot be read is a veto, never a guess (ARCHITECTURE §4.3)
            return None, [Reason("EXPOSURE_UNREADABLE", f"risk's exposure could not be read ({type(exc).__name__})")]
        if type(exposure) is not Exposure:
            return None, [Reason("EXPOSURE_UNREADABLE", "risk's exposure source returned no Exposure")]
        if exposure.session != session:
            return None, [Reason("EXPOSURE_STALE", f"the exposure is for {exposure.session.isoformat()}, the decision "
                                                   f"for {session.isoformat()} (ARCHITECTURE §4.3)")]
        return exposure, []

    def _account_vetoes(self) -> list[Reason]:
        if self._account is None:
            found = account_mismatch(self._mode, None, self._allow_list)
        else:
            try:
                account_id = self._account.account_id()
            except Exception as exc:
                return [Reason("ACCOUNT_UNREADABLE", f"the connected account could not be read ({type(exc).__name__}; "
                                                     "RK-5)")]
            found = account_mismatch(self._mode, account_id, self._allow_list)
        return [found] if found is not None else []

    def _contract_vetoes(self, p: Proposal) -> list[Reason]:
        return self._contract_vetoes_of(p.security_id, p.con_id)

    def _contract_vetoes_of(self, security_id: str, con_id: int | None) -> list[Reason]:
        try:
            ticker_of(security_id)
        except ValueError:
            return [Reason("NOT_US_LISTING", "the security id is not VENUE:TICKER on a US venue (SC-2, D1)")]
        try:
            contract = self._contracts.contract(security_id)
        except Exception as exc:
            return [Reason("CONTRACT_UNREADABLE", f"the contract could not be read ({type(exc).__name__})")]
        # the industry cap's label: the first read at this close, so one close never groups a security two ways
        self._industries.setdefault(security_id, _label(contract, security_id))
        if type(contract) is not Contract:
            return [Reason("CONTRACT_UNKNOWN", "no contract details for this security: nothing is sent unchecked "
                                               "(ARCHITECTURE §3.1 check 3)")]
        out = []
        if contract.security_id != security_id or (con_id is not None and contract.con_id != con_id):
            out.append(Reason("CONTRACT_MISMATCH", "the contract found is not the one proposed"))
        if contract.sec_type != "STK":
            out.append(Reason("NOT_A_STOCK", f"a {contract.sec_type} contract: Velocity trades stocks only (SC-1)"))
        if contract.currency != "USD":
            out.append(Reason("NOT_USD", f"a {contract.currency} contract: Velocity never converts currency (SC-6)"))
        if contract.primary_exchange not in US_VENUES:
            out.append(Reason("NOT_US_VENUE", f"primary exchange {contract.primary_exchange}: US venues only "
                                              "(SC-2, D1)"))
        return out

    def _sale_vetoes(self, p: Proposal, exposure: Exposure) -> list[Reason]:
        """Long or flat (SC-1): never sell more than is held, counting exits already working or approved."""
        selling = sum(g.quantity for g in p.legs if g.leg == "exit")
        working = sum(o.quantity for o in exposure.orders(p.security_id, "exit"))
        approved = sum(d.exit_quantity for d in self._pending if d.security_id == p.security_id)
        held = exposure.held(p.security_id)
        if selling + working + approved > held:
            return [Reason("SHORT_SALE", f"selling {selling} with {held} held and {working + approved} already being "
                                         "sold would sell short (SC-1)")]
        return []

    @staticmethod
    def _sellers(exposure: Exposure, security_id: str) -> list[WorkingOrder]:
        """The working orders a sale of the security would stack on: every one that is not a buy (a side that is
        neither counts, fail closed), except the position's own protective stop, the one seller beside an exit, which
        execution cancels or resizes first (ADR-018, ARCHITECTURE §5.2)."""
        return [o for o in exposure.working.get(security_id, ()) if _seller(o)]

    def _exits_approved(self, security_id: str, pending: tuple[_Pending, ...] | None = None) -> int:
        pending = tuple(self._pending) if pending is None else pending
        return sum(1 for d in pending if d.security_id == security_id and d.exit_quantity > 0)

    def _stacked(self, p: Proposal, exposure: Exposure | None, pending: tuple[_Pending, ...] | None = None
                 ) -> list[Reason]:
        """EX-2, ADR-018 rule 3 (S12-P06): no order stacked on another in a security. A TRIM or EXIT waits while a sell
        other than the position's protective stop works (``_sellers``), or an exit was approved earlier at this close
        (``DUPLICATE_ORDER``). A BUY carries its own protective stop, a sell order, so it waits while any order works in
        the security (an entry, the position's stop, an exit, or one whose side is neither) or any order was approved
        for it earlier at this close (``DUPLICATE_ORDER``), and while shares are held (``ALREADY_HELD``: no adds, the
        entry rules' own rule; Juno's S12-P06 review, P1-1): its stop would be a second sell order on one position.
        Nothing when the exposure cannot be read: that is a veto already. ``pending`` as for ``_size``."""
        if exposure is None:
            return []
        sid = p.security_id
        pending = tuple(self._pending) if pending is None else pending
        out: list[Reason] = []
        if p.action is Action.BUY:
            held = exposure.held(sid)
            if held > 0:
                out.append(Reason("ALREADY_HELD", f"{held} shares of {sid} are held: no adds, and the entry's protective "
                                                  "stop would be a second sell order on one position (one seller, "
                                                  "ADR-018 rule 3; S11-P04)"))
            working = list(exposure.working.get(sid, ()))
            entries = sum(1 for d in pending if d.security_id == sid and d.entry_quantity > 0)
            approved = [(entries, "entry"), (self._exits_approved(sid, pending), "exit")]
            why = "one entry at a time, and its protective stop is a sell order, never one beside another"
        else:
            working = self._sellers(exposure, sid)
            approved = [(self._exits_approved(sid, pending), "exit")]
            why = "one exit at a time beside the position's protective stop"
        found = [_order_text(o) for o in working]
        found += [f"{n} {what} approval(s) earlier at this close" for n, what in approved if n]
        if found:
            out.append(Reason("DUPLICATE_ORDER", f"an order for {sid} is already working or approved: "
                                                 f"{', '.join(found)}; {why}, none stacked on it (EX-2, ADR-018 rule 3)"))
        return out

    # ------------------------------------------------------------------ entries

    def _entry_vetoes(self, p: Proposal) -> list[Reason]:
        out = []
        entry = next(g for g in p.legs if g.leg == "entry")  # a BUY has exactly one (Proposal)
        if not self._bounded(entry.kind):
            out.append(Reason("ENTRY_UNBOUNDED", f"a {entry.kind.value} entry has no price bound: in {self._mode} "
                                                 "every entry is a LIMIT, so a gap at the open cannot break the "
                                                 "position cap or the planned loss (S11-P08, S12-P02 M1)"))
        if not self._entries_allowed:
            out.append(Reason("ENTRIES_BLOCKED", "new entries are blocked: a safety secret is missing (ADR-002 rule 7)"))
        out.extend(self._stale_bars(p))
        runs, every_run, problem = self._runs_for(p.security_id)
        if problem is not None:
            out.append(problem)
        elif not runs:
            out.append(Reason("NO_ACTIVE_SI2601_RUN", "no valid, fresh SI2601 run for this security at decision time "
                                                      "(ADR-013 rule 4)"))
        else:
            fresh, stale = self._fresh(runs)
            if stale is not None:
                out.append(stale)
            elif not fresh:
                out.append(Reason("RESEARCH_STALE", f"every SI2601 run for this security is more than "
                                                    f"{self._stale_days} days old at decision time (generated "
                                                    f"{', '.join(sorted(c.generated_at.isoformat() for c in runs))}): "
                                                    "stale research supports no entry (research.stale_days, S12-P06)"))
            else:
                if all(c.provisional for c in fresh):
                    out.append(Reason("RESEARCH_PROVISIONAL", "only provisional SI2601 runs for this security (RI-4)"))
                out.extend(self._doubts(fresh, every_run, self._research_view))  # type: ignore[arg-type]  # set
        return out

    def _stale_bars(self, p: Proposal) -> list[Reason]:
        """S12-P06: an entry is decided only when the security's newest closed bar is the decision session's, which
        ``review`` has already checked is the newest session the exchange calendar says has closed (``STALE_SESSION``,
        decided first). Anything else is stale data: a missed refresh, a halt or a suspension, or a market that cannot
        be read (``_newest_bar``: no bar within 31 days, or a failed read)."""
        bar = self._newest_bar(p.security_id, p.session)
        if bar is None or bar.session != p.session:
            newest = bar.session.isoformat() if bar is not None else "none in 31 days, or the market could not be read"
            return [Reason("STALE_BARS", f"no bar of {p.security_id} for {p.session.isoformat()}, the newest session "
                                         f"closed (its newest closed bar: {newest}): no entry on stale data, a missed "
                                         "refresh, a halt or a suspension (S12-P06)")]
        return []

    def _fresh(self, runs: list[Any]) -> tuple[list[Any], Reason | None]:
        """The runs fresh by risk's own window at the research view's time (S12-P06): until ``stale_days`` after their
        generation (``botdata.stale_after``, the provider's boundary). A run whose times cannot be read is a reason
        (``RESEARCH_UNREADABLE``), never a guess."""
        try:
            now = self._research_view.now()  # type: ignore[union-attr]  # set: _runs_for read it
            return [c for c in runs if now <= stale_after(c.generated_at, self._stale_days)], None
        except Exception as exc:
            return [], Reason("RESEARCH_UNREADABLE", f"the research runs' times could not be read "
                                                     f"({type(exc).__name__})")

    def _runs_for(self, security_id: str) -> tuple[list[Any], list[Any], Reason | None]:
        """The runs the view gives carrying the security's id, every run it gives, and a reason when they cannot be
        read. A run known only after the decision time is a leak, never "no data": it raises ``LookAheadError``, as a
        refused market read does (master prompt §19; S12-P06). The view refuses such a run itself (P3-2); risk checks
        again and does not trust it, and passes the view's refusal on as a raise, never as an unreadable feed."""
        if self._research_view is None:
            return [], [], Reason("NO_ACTIVE_SI2601_RUN", "this run has no research view: no entry (ADR-013 rule 4)")
        try:
            now = self._research_view.now()
            if self._runs_at is None or self._runs_at[0] != now:
                self._runs_at = (now, list(self._research_view.candidates()))
            late = sorted(c.run_id for c in self._runs_at[1] if c.known_at > now)
        except LookAheadError:
            raise
        except Exception as exc:
            return [], [], Reason("RESEARCH_UNREADABLE", f"the research view could not be read ({type(exc).__name__})")
        if late:
            raise LookAheadError(f"the research view gave {len(late)} run(s) known only after {now.isoformat()} "
                                 f"({', '.join(late[:3])}): a leak, the provider is broken")
        every_run = self._runs_at[1]
        return [c for c in every_run if c.security_id == security_id], every_run, None

    @staticmethod
    def _doubts(runs: list[Any], every_run: list[Any], view: ResearchView) -> list[Reason]:
        """RESEARCH_AMBIGUOUS, one reason, while (ADR-010):
        - any fresh run carrying the security's id may have been replaced by a run Velocity cannot tell apart
          (``possible_replacements``; Juno's S06-P07 round-2 review, O1). Every such run is checked, not only the
          newest: the gate does not know which run a proposal was built on (Juno's S06-P11 review, must-fix 1). The
          gate knows the security only by its id, not the listing's name, so it compares with no ``company_name``.
          Then every run of another company key on its ticker and framework, as new or newer, counts, whatever its
          name: a wrong ISIN under a name written another way (X5) looks like another company's run (T3), so both are
          vetoed (Juno's S06-P11 round-2 review, must-fix 1, option a). Without a name the rule counts every run it
          counts with any name, so for each run it checks, the gate is at least as strict as a lookup that gives one
          (PROVEN by test on a grid of runs);
        - or the security's fresh runs on one framework carry different valid ISINs. The universe matched both to one
          listing, so one ISIN is wrong (one that still passes the check digit), or the company changed it (Juno's
          S06-P11 review, should-fix 1). On one ticker the first rule now finds these too; this one names the cause.
        So the gate vetoes wherever the run the features would serve carries the security's id and the features read
        "AMBIGUOUS" for that reason (INFERRED from the two rules, when the features get the listing's IBKR name). It can
        pass where they read "AMBIGUOUS" only when that run does not carry the security's id (Juno's S06-P11 review,
        must-fix 2c: 882 grid cases, each with the security's only fresh run its newest).
        The veto's text names each run that may have replaced one (``provider.competing_runs``: company key and name,
        ISIN, generated_at, days until stale at ``view``'s time and window), so the daily review can tell T3 from the
        ISIN-change pause, X5 and a run that names no company (Remy's T3 note, ask 1). It changes no verdict and no
        reason code: when the record cannot be made, the text says so, and the report's company key and name come
        redacted, so the ledger never refuses the veto for an account-shaped name (Juno's round-3 review, R3-1). The
        veto's own text, the split ISINs and the doubted run ids, is masked by the ledger's account rule
        (``redact.mask_accounts``): a Luxembourg ISIN such as LU1778762911 holds "U1778762911", and the ledger
        refused the veto for it (Juno's round-9 review, R9-2)."""
        try:
            replaced = [(c.run_id, possible_replacements(c, every_run)) for c in runs]
            doubted = sorted({run_id for run_id, found in replaced if found})
            competing = [r for _, found in replaced for r in found]
            isins: dict[str, set[str]] = {}
            for c in runs:
                if c.isin is not None:
                    isins.setdefault(c.framework, set()).add(c.isin)
            split = sorted(f"{framework}: {', '.join(sorted(found))}" for framework, found in isins.items()
                           if len(found) > 1)
        except Exception as exc:  # a run the rule cannot read is no evidence: fail closed
            return [Reason("RESEARCH_UNREADABLE", f"the research runs could not be compared ({type(exc).__name__})")]
        why = []
        if doubted:
            why.append(f"another fresh SI2601 run on this ticker, of another company key, is as new as "
                       f"{', '.join(doubted)} or newer: it may be a rerun that replaced it")
        if split:
            why.append(f"the security's fresh SI2601 runs carry different valid ISINs ({'; '.join(split)}): one is "
                       "wrong, or the company changed it")
        if not why:
            return []
        try:  # the text only: a record that cannot be made never changes the veto or its reasons
            named = competing_text(competing_runs(competing, view.now(), view.stale_days)) if competing else ""
        except Exception as exc:
            named = f"; the competing runs could not be recorded ({type(exc).__name__})"
        why_text = mask_accounts("; and ".join(why))  # the competing runs' clause is redacted already (R3-1)
        return [Reason("RESEARCH_AMBIGUOUS", why_text + ", and Velocity cannot tell which (ADR-010)" + named)]

    def _bars(self, security_id: str, session: dt.date, days: int) -> list[Any] | None:
        """The security's closed bars of the ``days`` calendar days to ``session`` (``_read``)."""
        return self._read(security_id, session - dt.timedelta(days=days), session)

    def _read(self, security_id: str, start: dt.date, end: dt.date) -> list[Any] | None:
        """The security's closed bars from ``start`` to ``end``; None when the market cannot be read, which is no
        price, never a guess. A refused read (``LookAheadError``) raises: a leak is a bug that invalidates the run,
        never "no data" (master prompt §19; Juno's S12-P03 review, P3-3)."""
        try:
            return list(self._market.bars_between(security_id, start, end))
        except LookAheadError:
            raise
        except Exception:
            return None

    def _spread(self, security_id: str, session: dt.date, price: Decimal,
                stop: Decimal) -> tuple[Estimate | None, dict[str, object]]:
        """SPR (S13-P07 F2; ADR-020; ``velocity.risk.spread``): the spread of the ``SPREAD_SESSIONS`` exchange sessions
        ending at the decision session, as (the estimate, or None when the window is not whole; its ``spread`` check,
        SPR-2 judged on ``price`` and ``stop``, ``_size``'s own: R2-4). Read afresh at every call, at review and again
        at ``confirm(ENTRY)``, and held by nothing once it returns (P1-1): so SPR's verdict never depends on whether
        the process restarted between the review and the send. The window's sessions come from the clock's calendar
        through risk's view (``MarketView.is_trading_day``; ADR-003), the bars through ``bars_between``. A calendar or
        market read that fails is a window that is not whole (SPR-3); a refused read (``LookAheadError``) raises."""
        first = last = known_at = None
        found: Estimate | str
        try:
            sessions = spread_window(session, self._market.is_trading_day)
        except LookAheadError:
            raise
        except ValueError as exc:
            found = f"the exchange calendar cannot place the window: {exc}"
        except Exception as exc:  # a calendar that cannot answer places no window, never a guess
            found = f"the exchange calendar could not be read ({type(exc).__name__})"
        else:
            first, last = sessions[0], sessions[-1]
            bars = self._read(security_id, first, last)
            if bars is None:
                found = (f"the market could not be read for the {len(sessions)} sessions {first.isoformat()} to "
                         f"{last.isoformat()}")
            else:
                found = measure(bars, sessions)
                known_at = max((b.known_at for b in bars), default=None)
        check = spread_check(found, first=first, last=last, known_at=known_at, entry_price=price, stop=stop,
                             knob=self._fees.stop_slippage_bps)
        return (None if isinstance(found, str) else found), check

    def _newest_bar(self, security_id: str, session: dt.date) -> Bar | None:
        """The newest closed bar at or before ``session`` within 31 days (the simulator's trail window), read once per
        close at review and once per call at ``confirm`` (``_own_reads``, R2-1); None when there is none or the market
        cannot be read."""
        if security_id not in self._newest:
            bars = self._bars(security_id, session, 31)
            self._newest[security_id] = bars[-1] if bars else None
        return self._newest[security_id]

    def _close(self, security_id: str, session: dt.date) -> Decimal | None:
        """The newest close (``_newest_bar``); None when there is none, which vetoes an entry that needs it."""
        bar = self._newest_bar(security_id, session)
        return bar.close if bar is not None else None

    def _industry(self, security_id: str) -> str | None:
        """The security's industry from risk's own contract source, read once per close at review and once per call
        at ``confirm`` (R2-1; a proposal's own from its contract read, when it is the first); None when it is unknown:
        no contract, no label, or a source that cannot be read. The industry cap counts an unknown holding toward the
        entry's industry, the worst case (S12-P04)."""
        if security_id not in self._industries:
            try:
                contract = self._contracts.contract(security_id)
            except Exception:  # unknown, never a guess: the cap then counts it against every industry
                contract = None
            self._industries[security_id] = _label(contract, security_id)
        return self._industries[security_id]

    def _outlay(self, quantity: int, price: Decimal, session: dt.date, stop: bool) -> Decimal:
        """What ``quantity`` shares bought at ``price`` take from cash: the shares at the price after slippage, plus the
        commission and fees, as ``Portfolio.apply`` books a buy, priced with risk's schedule (``fees``: the $1 minimum
        always, and never cheaper than the simulator's in any field). ``stop``: a buy stop fills as a stop order."""
        return outlay(quantity, cost(Side.BUY, quantity, price, session, self._fees, stop=stop))

    def _worst_gap(self, security_id: str, session: dt.date) -> tuple[Decimal | None, int]:
        """The largest fall from a close to the next bar's open in the security's closed bars of the last ``GAP_DAYS``
        days, as a share of that close (0 when none fell; rounded down to a basis point), and how many such steps
        were read; (None, 0) with fewer than two bars or a market that cannot be read: the report says so, and it
        never changes the review. Reporting only (S12-P03). A step across missing sessions counts as one gap: a
        halt's reopen is one, while a hole in free data overstates it."""
        bars = self._bars(security_id, session, GAP_DAYS) or []
        steps = [b.open / a.close - 1 for a, b in zip(bars, bars[1:]) if a.close > 0]
        if not steps:
            return None, 0
        return min(min(steps), ZERO).quantize(SHARE, rounding=ROUND_FLOOR), len(steps)

    def _bounded(self, kind: Kind) -> bool:
        """Whether an entry of ``kind`` may be priced here (M1): only a LIMIT in PAPER, LIVE_READ_ONLY and LIVE, where
        no estimate stands in for a bound; every kind in DEV and BACKTEST."""
        return kind is Kind.LIMIT or self._mode in SIM_MODES

    @staticmethod
    def _entry_price(entry: Leg | WorkingOrder, close: Decimal | None) -> Decimal | None:
        """The most an entry is expected to pay a share; None when nothing bounds it. Only a LIMIT is a bound; the
        market-on-open and buy-stop values are estimates, used for a new entry only in DEV and BACKTEST (M1)."""
        if entry.kind is Kind.LIMIT:
            return entry.limit
        if entry.kind is Kind.STOP and entry.stop is not None:
            return max(entry.stop, close) if close is not None else entry.stop
        if entry.kind is Kind.MARKET_ON_OPEN:
            return close
        return None  # a trailing buy has no price bound

    def _size(self, p: Proposal, exposure: Exposure, pending: tuple[_Pending, ...] | None = None
              ) -> tuple[int, list[Reason], list[dict[str, object]], list[Reason]]:
        """The most shares every limit allows: (quantity, shrink reasons, checks, vetoes). ``pending`` are the approvals
        not yet in the exposure (this close's, at review; none at send time, ``confirm``, whose exposure lists every
        intent already written)."""
        limits, sid = self._limits, p.security_id
        pending = tuple(self._pending) if pending is None else pending
        entry = next(g for g in p.legs if g.leg == "entry")
        guard = next((g for g in p.legs if g.leg == "protective"), None)
        close = self._close(sid, p.session)
        price = self._entry_price(entry, close)
        if price is None or price <= 0:
            return 0, [], [], [Reason("ENTRY_UNPRICED", f"a {entry.kind.value} entry with no price to size it by "
                                                        "(no close in 31 days or no market read, or a trailing buy)")]
        if guard is None:
            return 0, [], [], [Reason("NO_PROTECTIVE_STOP", "an entry without a protective stop has no planned loss "
                                                            "(RK-4; requirements §7)")]
        if guard.kind is Kind.STOP:
            stop = guard.stop
        elif close is not None:
            stop = max(close - guard.trail, ZERO)  # the simulator starts a trail at the newest close (PARITY.md)
        else:
            return 0, [], [], [Reason("ENTRY_UNPRICED", "no close to start the trailing stop from")]
        assert stop is not None
        if stop >= price:
            return 0, [], [], [Reason("STOP_NOT_BELOW_ENTRY", f"the protective stop starts at {stop}, not below the "
                                                              f"entry's {price}: it would sell at once")]
        found, spread = self._spread(sid, p.session, price, stop)  # SPR (S13-P07 F2): read afresh at every call
        if found is None:  # SPR-3: an early return that still records its check (Juno's round 1, P3-5)
            return 0, [], [spread], [Reason("SPREAD_UNKNOWN", f"the spread cannot be estimated: {spread['why']}; no "
                                                              "entry while it is unknown (SPR-3, ADR-020)")]
        # SPR-1: the stop's sale, and only it, pays the larger of stop_slippage_bps and half the spread's lower bound;
        # the entry side keeps self._fees (P3-4), so risk's schedule only gets costlier (run()'s check holds)
        sale = replace(self._fees, stop_slippage_bps=stop_slippage(found, self._fees.stop_slippage_bps))
        industry = self._industry(sid) if self._section_7 else None
        if self._section_7 and industry is None:
            return 0, [], [], [Reason("INDUSTRY_UNKNOWN", "the security's contract names no industry: the 30% "
                                                          "industry cap cannot be checked (requirements §7; a "
                                                          "paper-shaped backtest's contracts need Contract.industry)")]
        stop_entry = entry.kind is Kind.STOP  # a buy stop fills as a stop order (DEV and BACKTEST only, M1)
        marks: dict[str, Decimal] = {}
        for held in exposure.holdings:
            mark = self._close(held, p.session)
            if mark is None:
                return 0, [], [], [Reason("NO_MARK", "a holding has no close in 31 days, or the market could not "
                                                     "be read: the limits cannot be checked")]
            marks[held] = mark
        working_value: dict[str, Decimal] = {}
        committed = sum((d.outlay for d in pending), ZERO)  # cash the entries already working or approved take
        for security, orders in exposure.working.items():
            for o in orders:
                if o.leg != "entry":
                    continue
                value = self._entry_price(o, self._close(security, p.session)) if self._bounded(o.kind) else None
                if value is None:
                    return 0, [], [], [Reason("NO_MARK", f"a working {o.kind.value} entry has no price to value it "
                                                         "by: the limits cannot be checked")]
                working_value[security] = working_value.get(security, ZERO) + Decimal(o.quantity) * value
                committed += self._outlay(o.quantity, value, p.session, o.kind is Kind.STOP)
        for d in pending:
            working_value[d.security_id] = working_value.get(d.security_id, ZERO) + d.entry_value
        held_value = {s: Decimal(q) * marks[s] for s, q in exposure.holdings.items()}
        exposed = {s: held_value.get(s, ZERO) + working_value.get(s, ZERO)  # by security: held, working, approved
                   for s in set(held_value) | set(working_value)}
        equity = exposure.cash + sum(held_value.values(), ZERO)
        in_name = exposed.get(sid, ZERO)
        invested = sum(exposed.values(), ZERO)
        names = set(held_value) | {s for s, v in working_value.items() if v > 0}

        position_cap = min(limits.max_position_usd, limits.max_position_pct * equity)
        by_position = _floor((position_cap - in_name) / price)
        by_total = _floor((limits.total_capital_usd - invested) / price)
        by_count = entry.quantity if sid in names or len(names) < limits.max_positions else 0

        # A cash account spends only settled cash and never borrows (ADR-007 rule 2, D2; S12-P04). T+1: a sale on
        # session S settles on the next exchange session, which is at or before any later session D, so at D's close
        # every sale before D has settled and a sale on D has not. Its cash is counted from the next close: a stricter
        # reading than "from the session the buy trades on", which would count it one close sooner (ADR-007's "a sale
        # can delay the next entry by one session"). Entries working and approved at this close take their cash first.
        # A sale whose fees exceeded its value brought no cash to settle (its fees left at once): it counts as 0.
        # In PAPER and LIVE IBKR's own settled-cash figure is the cross-check: the smaller wins (ADR-007 rule 2; S13-P07)
        unsettled = sum((max(s.proceeds, ZERO) for s in exposure.sales if s.session >= p.session), ZERO)
        own = exposure.cash - unsettled
        ibkr = exposure.settled_cash
        available = (own if ibkr is None else min(own, ibkr)) - committed
        by_cash = _most_within(available, entry.quantity, lambda q: self._outlay(q, price, p.session, stop_entry))

        loss_limit, equity_limit = limits.planned_loss_per_trade_usd, None
        loss_text = f"the planned loss at the stop, after costs, may be at most {loss_limit} USD (RK-2)"
        if self._section_7:  # requirements §7: 0.5% of equity, not only of the configured capital (N4, P2-2)
            equity_limit = (SECTION_7_SHARES["planned_loss_per_trade_usd"] * equity).quantize(CENT, ROUND_FLOOR)
            if equity_limit < loss_limit:
                loss_limit = equity_limit
                where = "the account's equity" if self._mode == "PAPER" else "the simulated equity"
                loss_text = (f"the planned loss at the stop, after costs, may be at most {loss_limit} USD, 0.5% of "
                             f"{where} {equity} (requirements §7; Juno's S12-P02 review, N4; S12-P03 review, P2-2)")

        def costs(q: int, sold_at: Decimal) -> Decimal:
            """Both sides' commission, fees and slippage; the sale is the protective stop's fill, at SPR-1's stop
            slippage (``sale``; the buy keeps ``self._fees``). It is priced on the decision day: a later sale outside
            the FINRA fee holiday also pays the TAF, $0.000166 a share, under a cent at D18 sizes (Juno's S12-P02
            review, N6: no change needed)."""
            return (cost(Side.BUY, q, price, p.session, self._fees, stop=stop_entry).total
                    + cost(Side.SELL, q, sold_at, p.session, sale, stop=True).total)

        def loss_at(q: int, sold_at: Decimal) -> Decimal:
            """``q`` shares bought at the entry's price and sold by the stop at ``sold_at``, after costs."""
            return Decimal(q) * (price - sold_at) + costs(q, sold_at)

        by_loss = _most_within(loss_limit, entry.quantity, lambda q: loss_at(q, stop))
        by_industry, industry_check = entry.quantity, None
        if industry is not None:  # requirements §7, PAPER: one SI2601 industry at most 30% of equity (S12-P04)
            others = {s: self._industry(s) for s in exposed if s != sid}  # each read once per close
            unknown = sorted(s for s, label in others.items() if label is None)
            in_industry = in_name + sum((exposed[s] for s, label in others.items() if label in (industry, None)), ZERO)
            industry_cap = SECTION_7_INDUSTRY_SHARE * equity
            by_industry = _floor((industry_cap - in_industry) / price)
            industry_check = ("INDUSTRY_CAP", f"one SI2601 industry ({industry}) may hold at most {industry_cap} USD, "
                                              f"30% of equity {equity}, a holding of unknown industry counted in it "
                                              "(requirements §7)", by_industry,
                              {"check": "industry_share", "limit": industry_cap, "industry": industry,
                               "equity": equity, "in_industry": in_industry, "unknown": unknown, "price": price,
                               "allows": by_industry})
        quantity = min(entry.quantity, by_position, by_total, by_count, by_loss, by_cash, by_industry)
        worst, gaps_read = self._worst_gap(sid, p.session)
        gap_fill = stop * (1 + worst) if worst is not None else None
        paid = loss = ZERO  # a veto plans, pays and risks nothing
        gap_loss = None if gap_fill is None else ZERO
        if quantity > 0:
            paid = costs(quantity, stop)
            loss = Decimal(quantity) * (price - stop) + paid  # loss_at(quantity, stop)
            if gap_fill is not None:
                gap_loss = loss_at(quantity, gap_fill).quantize(CENT, ROUND_HALF_UP)
        sized: list[tuple[str, str, int, dict[str, object]]] = [  # (reason code, the limit in words, allows, record)
            ("POSITION_CAP", f"one position may hold at most {position_cap} USD (RK-2)", by_position,
             {"check": "max_position_usd", "limit": position_cap, "equity": equity, "in_name": in_name,
              "price": price, "allows": by_position}),
            ("TOTAL_CAP", f"at most {limits.total_capital_usd} USD invested in all (RK-2)", by_total,
             {"check": "total_capital_usd", "limit": limits.total_capital_usd, "invested": invested, "price": price,
              "allows": by_total}),
            ("MAX_POSITIONS", f"at most {limits.max_positions} positions (RK-2)", by_count,
             {"check": "max_positions", "limit": limits.max_positions, "positions": len(names), "allows": by_count}),
            ("PLANNED_LOSS", loss_text, by_loss,
             {"check": "planned_loss_per_trade_usd", "limit": loss_limit,
              "configured": limits.planned_loss_per_trade_usd, "equity_limit": equity_limit, "price": price,
              "stop": stop, "planned_loss": loss, "costs": paid, "stop_slippage_bps_used": sale.stop_slippage_bps,
              "cost_share": (paid / loss).quantize(SHARE, ROUND_HALF_UP) if loss > 0 else None,
              "worst_gap": worst, "gaps_read": gaps_read, "gap_fill": gap_fill, "gap_loss": gap_loss,
              "allows": by_loss}),
            ("SETTLED_CASH", f"a cash account spends only settled cash, costs included: {available} USD, after "
                             f"{unsettled} USD of sales not settled until the next session (T+1) and {committed} USD "
                             "for entries working or approved at this close"
                             f"{'' if ibkr is None else f', IBKR settled {ibkr} USD (the smaller wins)'} (ADR-007 rule 2)",
             by_cash,
             {"check": "settled_cash", "limit": available, "cash": exposure.cash, "unsettled": unsettled,
              "ibkr_settled": ibkr, "committed": committed, "price": price,
              "outlay": self._outlay(quantity, price, p.session, stop_entry) if quantity > 0 else ZERO,
              "allows": by_cash}),
            *([industry_check] if industry_check is not None else []),
        ]
        checks = [record for *_, record in sized] + [spread]
        # the limits that set the size: each allows exactly the approved quantity, below the proposed
        binding = [Reason(code, f"{text}: it allows {allows} of {entry.quantity} shares")
                   for code, text, allows, _ in sized if allows == quantity < entry.quantity]
        # SPR-2, on the point estimate: a veto added after sizing, as a halt is, so the record keeps each limit's answer
        wide = [Reason("SPREAD_WIDE", str(spread["why"]))] if spread["result"] == WIDE else []
        if quantity <= 0 or wide:
            return 0, [], checks, (binding if quantity <= 0 else []) + wide
        return quantity, binding, checks, []
