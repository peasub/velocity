"""The outcome writer job (S11-P12; DE3-2 (a) and (b), DE-3, OR-6; Juno's S11-P07 outcomes review, DE3-1, DE3-2,
DE3-5, and round 3, R3-3; DATA_CONTRACTS §3 ``velocity.outcome.v1``).

``write_outcomes(log, view, calendar, horizons)`` runs after a close (ARCHITECTURE §3: "T+1 after close: ... outcomes
incl. NO TRADE"). For each decision in the ledger and each horizon (a *pair*) whose end session has closed at the
view's now, it makes sure the pair has one current outcome, or says why not:

- **Measured** (``velocity.engine.outcomes.measure``), priced with the schedule of the decision's own run:
  ``Schedule.from_settings`` of the values in the ``config_loaded`` records of its ``config_hash``
  (``velocity.ledger.outcome.run_schedule``; DE3-5), never the default ``Schedule()``. A DEV or BACKTEST run wired in
  code records none; for its decisions the caller names the executor's schedule (``wired``). Outside DEV and BACKTEST
  a decision with no such record is a defect: S14's startup must write ``config_loaded`` before any decision.
- **Not yet** (the retry policy, ``Policy``): the horizon has not closed (``OutcomeNotYet``), or the measure refuses
  with a ``reason`` before ``Policy.patience`` sessions have closed after the end session. In PAPER and LIVE the end
  session's bar is usually stored after the close event, so a run at that event finds it missing, or pulled before
  the close (LOOK_AHEAD, R3-3): that is "not yet" (``END_BAR_PENDING`` when it is the window's only gap), never a
  defect and never a censoring. Any other gap waits as ``AWAITING_REPAIR``; for a HOLD, TRIM or EXIT the mark's bar
  (its decision session's close) counts as one of the window's, so a missing mark is ``AWAITING_REPAIR`` too.
- **Censored** (``velocity.engine.outcomes.censor``) once the patience is over: the writer gives up waiting for a
  repair (DE3-1).
- **A defect**: a refusal with no ``reason`` (a decision record that cannot be read, a window off the exchange
  calendar, a vintage outside DEV and BACKTEST, a held decision the measure leaves out), no schedule of its run, or a
  record the ledger refuses. Nothing is written for it; the job goes on with the next pair, so one bad decision record
  never ends the run, and the tally names it, with the held-decision limit it hit (``Defect.limit``): a HOLD beside a
  working ``stop_fired`` sale, ARCHITECTURE §5.2 rule P's documented live state, is named apart from the anomalies.
  An error of the bar store itself (it cannot be read, or the view finds it returning a session not yet closed,
  ``LookAheadError``) does end the run: the store is broken, for every pair, and that fails loud.

A censored pair is measured again at each later run, and once its window can be measured the measured outcome
supersedes the censoring (a repair; DATA_CONTRACTS §3, "One outcome per decision and horizon"). A measured outcome is
final for the writer: it never censors over one (a bar flagged later is for a replay or a repair tool, S17).

HOLD, TRIM and EXIT decide a held position and are measured on their decision's position snapshot (DE3-2 (b);
``velocity.engine.outcomes``), like any other decision: measured, waited for, censored or named as defects.

**The tally reconciles** (DE3-2 (a) and (b); ``Tally``): every pair is past its horizon or before it, and the pairs
past it = measured + censored + not yet + defects, in total and for each action (``by_action``), with measured and
censored read back from the ledger after this run's appends, and every other pair placed by this run. Censorings are
counted by reason, with and without a kept decision path, and those that supersede a measured outcome, directly or
after another censoring, are listed apart with the measured decision return they replaced and the kept return, if any
(R3-3): the ledger cannot see bars, so a hand-built censoring that replaces a measured loss shows there. The tally
holds counts and those returns only, never a return pooled across decisions: a kept return has no control beside it
(its controls are never kept), so it never enters a decision-against-control figure.

Reads go through the clock-bound ``MarketView``; the only writes are ``outcome`` records, each through
``AppendLog.append``, which checks it. Nothing here places, changes or cancels an order, or feeds a decision, size,
level or veto.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterable, Mapping, Sequence

from velocity.data.bars import to_decimal
from velocity.data.calendar import MarketCalendar
from velocity.engine.costs import Schedule
from velocity.engine.outcomes import OutcomeNotYet, OutcomeRefused, censor, measure, settled_bar, usable_bar, window
from velocity.engine.view import MarketView
from velocity.ledger import AppendLog, LedgerRefused
from velocity.ledger.log import SIM_MODES
from velocity.ledger.outcome import HELD, MAX_HORIZON, OutcomeInvalid, run_schedule
from velocity.ledger.outcome import MEASURED as MEASURABLE  # the actions the ledger takes an outcome for: all six

# The writer's patience, in sessions after the end session (Policy). PROPOSED; owner RESEARCH; evidence UNVERIFIED (no
# study of pull delays or halt lengths yet): a trading week, since a failed daily pull is retried by the next one and
# most halts end within a session or two. Rollback: any value from 1 up is safe, since a censoring is not final (a
# repair measures it again). Not in config/knobs.toml today: it decides when a research record is written, never what
# Velocity trades; whether it joins the knob budget is open (S11-P12, for Atlas and Juno).
PATIENCE = 5
# Why a pair is not yet measured: its horizon has not closed; its end session's bar, the window's only gap, is not
# stored after that close yet (missing, or pulled before it: LOOK_AHEAD); or another refusal with a reason waits for a
# repair.
NOT_YET = ("HORIZON_OPEN", "END_BAR_PENDING", "AWAITING_REPAIR")
COUNTS = ("past", "before", "measured", "censored", "not_yet", "defects")  # Tally.by_action's counts, per action
OTHER = "OTHER"  # Tally.by_action's key for a decision record whose action is not one of Velocity's


@dataclass(frozen=True)
class Policy:
    """When the writer stops waiting (DE3-2 (a)). ``patience``: how many sessions after the end session's close a
    refusal with a reason stays "not yet" before it is censored. At least 1, so a run at the end session's own close
    event, before that session's bar is stored, never censors (Juno's S11-P07 outcomes review, DE3-2; round 3, R3-3)."""

    patience: int = PATIENCE

    def __post_init__(self) -> None:
        if type(self.patience) is not int or not 1 <= self.patience <= MAX_HORIZON:
            why = ("at the end session's close its bar is not stored yet, so 0 would censor at once"
                   if type(self.patience) is int and self.patience < 1 else f"{MAX_HORIZON} is the horizon bound")
            raise ValueError(f"patience is a whole number of sessions from 1 to {MAX_HORIZON}, not {self.patience!r}: "
                             f"{why}")


@dataclass(frozen=True)
class Defect:
    """A pair the writer could not resolve, or a censored pair whose repair it could not write: nothing written.
    ``limit`` names the held-decision limit a HOLD, TRIM or EXIT hit (``velocity.engine.outcomes.HELD_LIMITS``; DE3-2
    (b)), so ``STOP_FIRED_WORKING``, a documented live state, is told apart from the anomalies (P3-6)."""

    decision_id: str
    horizon: int
    why: str
    limit: str | None = None


@dataclass(frozen=True)
class OverMeasured:
    """A current censoring that supersedes a measured outcome, directly or after another censoring (R3-3): the
    decision return of the newest measured outcome before it, and the return of the decision path it keeps (None when
    it keeps none). ``differs`` when the censoring changes the decision's return: a loss censored away shows here."""

    decision_id: str
    horizon: int
    reason: str
    measured: Decimal
    kept: Decimal | None

    @property
    def differs(self) -> bool:
        return self.kept != self.measured


@dataclass(frozen=True)
class Tally:
    """What one run of the writer found and wrote; every count is of pairs (a decision at one horizon).

    ``total`` counts every pair: each decision record at each horizon. ``past`` counts the pairs past their horizon
    (the end session closed at the view's now, or an outcome recorded), a decision record whose session or action
    cannot be read included (shown as a defect, never dropped), and ``before`` those whose horizon has not ended.
    ``measured`` and ``censored`` are the past pairs whose current outcome in the ledger has that status, after this
    run; ``not_yet`` counts the rest by why (``NOT_YET``); ``defects`` names the pairs left. ``by_action`` gives the
    same counts (``COUNTS``) for each action, HOLD, TRIM and EXIT among them (DE3-2 (b); ``OTHER`` for an action that
    is not Velocity's). ``censorings`` counts the current censorings by (reason, keeps a decision path), and
    ``over_measured`` lists the ones that supersede a measured outcome. ``written`` counts this run's appends:
    ``MEASURED`` (a first outcome), ``CENSORED`` and ``REMEASURED`` (a repair superseding a censoring).
    ``failed_repairs`` names censored pairs whose re-measure could not be written; they stay censored."""

    session: dt.date | None
    horizons: tuple[int, ...]
    total: int
    past: int
    before: int
    measured: int
    censored: int
    not_yet: Mapping[str, int]
    defects: tuple[Defect, ...]
    censorings: Mapping[tuple[str, bool], int]
    over_measured: tuple[OverMeasured, ...]
    written: Mapping[str, int]
    failed_repairs: tuple[Defect, ...]
    by_action: Mapping[str, Mapping[str, int]]

    @property
    def reconciles(self) -> bool:
        """Every pair is past or before; past pairs = measured + censored + not yet + defects (DE3-2 (a)), in total and
        for each action, whose counts add up to the totals (DE3-2 (b); Juno's P3-5)."""
        totals = {"past": self.past, "before": self.before, "measured": self.measured, "censored": self.censored,
                  "not_yet": sum(self.not_yet.values()), "defects": len(self.defects)}
        rows = list(self.by_action.values())
        return (self.total == self.past + self.before
                and all(c["past"] == c["measured"] + c["censored"] + c["not_yet"] + c["defects"]
                        for c in [totals, *rows])
                and all(sum(c[k] for c in rows) == totals[k] for k in COUNTS))


class _Unresolved(Exception):
    """A pair the writer leaves as it is: ``verdict`` is ``NOT_YET`` (``why`` one of ``NOT_YET``) or ``DEFECT``
    (``why`` in words, and the held-decision ``limit`` it hit, if any)."""

    def __init__(self, verdict: str, why: str, limit: str | None = None) -> None:
        super().__init__(why)
        self.verdict, self.why, self.limit = verdict, why, limit


def _no_reason(exc: OutcomeRefused) -> _Unresolved:
    """A refusal with no reason to censor: a defect, named with the limit it hit."""
    return _Unresolved("DEFECT", f"refused with no reason to censor: {exc}", exc.limit)


def _chains(log: AppendLog) -> dict[tuple[str, int], list[dict[str, Any]]]:
    """Each pair's outcome records, oldest first: the ledger takes one only when it supersedes the current one, so the
    last is the current one."""
    chains: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for rec in log.records("outcome"):
        if type(rec.get("decision_id")) is str and type(rec.get("horizon")) is int:
            chains.setdefault((rec["decision_id"], rec["horizon"]), []).append(rec)
    return chains


def _configs(log: AppendLog) -> dict[str, list[dict[str, Any]]]:
    """The ``config_loaded`` records by ``config_hash``: each run's settings, from which its schedule is built."""
    configs: dict[str, list[dict[str, Any]]] = {}
    for rec in log.records("config_loaded"):
        if type(rec.get("config_hash")) is str:
            configs.setdefault(rec["config_hash"], []).append(rec)
    return configs


def schedule_of(decision: Mapping[str, Any], configs: Mapping[str, Sequence[Mapping[str, Any]]],
                wired: Schedule | None) -> Schedule:
    """The cost schedule of ``decision``'s run (DE3-5): ``run_schedule`` of the ``config_loaded`` records of its
    ``config_hash`` (``Schedule.from_settings`` of that run's values) when the ledger holds any; else, for a DEV or
    BACKTEST run wired in code, ``wired``, the executor's schedule the caller names. Never the default ``Schedule()``.
    ``OutcomeInvalid`` when there is none, or the records disagree or name no slippage."""
    config_hash = decision.get("config_hash")
    records = configs.get(config_hash, ()) if type(config_hash) is str else ()
    if records:
        return run_schedule(records)
    sim = decision.get("mode") in SIM_MODES
    if sim and wired is not None:
        return wired
    raise OutcomeInvalid(f"no config_loaded record of its run's settings (config_hash {config_hash!r})"
                         + ("" if sim else ", which S14's startup writes before any decision")
                         + ": its run's cost schedule is unknown, and an outcome is never priced with the default")


@dataclass(frozen=True)
class _Run:
    """One run of the writer: what every pair reads, and where it writes."""

    log: AppendLog
    view: MarketView
    calendar: MarketCalendar
    closed: dt.date
    policy: Policy
    configs: Mapping[str, Sequence[Mapping[str, Any]]]
    wired: Schedule | None
    now: dt.datetime | None

    def schedule(self, decision: Mapping[str, Any]) -> Schedule:
        try:
            return schedule_of(decision, self.configs, self.wired)
        except OutcomeInvalid as exc:
            raise _Unresolved("DEFECT", str(exc)) from None

    def append(self, record: Mapping[str, Any]) -> None:
        try:
            self.log.append("outcome", record, now=self.now)
        except LedgerRefused as exc:
            raise _Unresolved("DEFECT", f"the ledger refused it: {exc}") from None

    def waiting(self, decision: Mapping[str, Any], days: list[dt.date]) -> str | None:
        """Why a refusal with a reason is still "not yet" (``NOT_YET``), or None once the patience is over: fewer
        than ``policy.patience`` sessions have closed after the window's end. ``END_BAR_PENDING`` while the end
        session has no settled bar (missing, or pulled before its close: R3-3) and every session before it has a
        usable one, a held decision's mark (its decision session's close; DE3-2 (b)) too; ``AWAITING_REPAIR`` for any
        other gap, so a halt inside the window shows at the close event too."""
        end = days[-1]
        if len(self.calendar.sessions(end, self.closed)) - 1 >= self.policy.patience:
            return None
        before = days[:-1]
        if decision.get("action") in HELD:  # its as_of was read for the window (_window)
            before = [dt.date.fromisoformat(decision["as_of"]), *before]
        found = {b.session: b for b in self.view.bars_between(decision["security_id"], before[0], end)}
        pending = end not in found or not settled_bar(found[end], self.calendar)
        whole = all(d in found and usable_bar(found[d], self.calendar) for d in before)
        return "END_BAR_PENDING" if pending and whole else "AWAITING_REPAIR"

    def first(self, decision: Mapping[str, Any], horizon: int, days: list[dt.date]) -> str:
        """The first outcome of a pair past its horizon: measured, or censored once the patience is over. Returns the
        status written; ``_Unresolved`` when not yet, or for a defect."""
        schedule = self.schedule(decision)
        try:
            record = measure(decision, self.view, self.calendar, horizon, schedule)
        except OutcomeNotYet:
            raise _Unresolved("NOT_YET", "HORIZON_OPEN") from None
        except OutcomeRefused as exc:
            if exc.reason is None:
                raise _no_reason(exc) from None
            why = self.waiting(decision, days)
            if why is not None:
                raise _Unresolved("NOT_YET", why) from None
            try:
                record = censor(decision, self.view, self.calendar, horizon, schedule)
            except (OutcomeNotYet, OutcomeRefused) as again:  # measure refused it at this same now: a defect
                raise _Unresolved("DEFECT", f"censor refused it after measure refused it ({exc}): {again}") \
                    from None
        self.append(record)
        return record["status"]

    def repair(self, decision: Mapping[str, Any], horizon: int, current: Mapping[str, Any]) -> bool:
        """Measure a censored pair again at a later now; True when the measured outcome superseded the censoring. A
        window still not measurable stays censored (False); ``_Unresolved`` for a refusal with no reason, no schedule
        of its run, or a write the ledger refuses."""
        try:
            later = self.view.now() > dt.datetime.fromisoformat(current["measured_at"])
        except (KeyError, TypeError, ValueError):
            raise _Unresolved("DEFECT", "its censoring has no readable measured_at "
                                        f"({current.get('measured_at')!r})") from None
        if not later:  # measured at this now or later: nothing new to read
            return False
        try:
            record = measure(decision, self.view, self.calendar, horizon, self.schedule(decision),
                             supersedes=current["hash"])
        except OutcomeNotYet:
            return False
        except OutcomeRefused as exc:
            if exc.reason is None:
                raise _no_reason(exc) from None
            return False
        self.append(record)
        return True


def _window(decision: Mapping[str, Any], calendar: MarketCalendar, horizon: int) -> list[dt.date]:
    """The pair's window (``outcomes.window``: ``entry_session`` to ``end_session``), or a defect when the decision's
    session cannot be read."""
    try:
        return window(calendar, dt.date.fromisoformat(decision["as_of"]), horizon)
    except (KeyError, TypeError, ValueError) as exc:  # exchange_calendars' errors are ValueErrors
        raise _Unresolved("DEFECT", f"its session cannot be read on the XNYS calendar: {exc}") from None


def _censorings(chains: Mapping[tuple[str, int], Sequence[Mapping[str, Any]]], pairs: Iterable[tuple[str, int]]
                ) -> tuple[dict[tuple[str, int], str], Counter[tuple[str, bool]], list[OverMeasured]]:
    """The status of each of ``pairs`` with a current outcome in ``chains`` (the ledger's records); the censorings by
    (reason, keeps a decision path); and those that supersede a measured outcome (R3-3)."""
    status: dict[tuple[str, int], str] = {}
    by_reason: Counter[tuple[str, bool]] = Counter()
    over: list[OverMeasured] = []
    for pair in pairs:
        chain = chains.get(pair)
        if not chain:
            continue
        current = chain[-1]
        status[pair] = current["status"]
        if current["status"] == "MEASURED":
            continue
        reason, kept = current["censored"]["reason"], current["censored"]["decision"]
        by_reason[(reason, kept is not None)] += 1
        replaced = [r for r in chain[:-1] if r["status"] == "MEASURED"]
        if replaced:
            over.append(OverMeasured(pair[0], pair[1], reason, to_decimal(replaced[-1]["returns"]["decision"]),
                                     None if kept is None else to_decimal(kept["return"])))
    return status, by_reason, over


def _horizons(horizons: Sequence[int]) -> tuple[int, ...]:
    found = tuple(horizons)
    if not found or len(set(found)) != len(found) or \
            any(type(h) is not int or not 1 <= h <= MAX_HORIZON for h in found):
        raise ValueError(f"horizons are distinct whole numbers of sessions from 1 to {MAX_HORIZON}, at least one, not "
                         f"{found!r}")
    return tuple(sorted(found))


def write_outcomes(log: AppendLog, view: MarketView, calendar: MarketCalendar, horizons: Sequence[int], *,
                   policy: Policy = Policy(), wired: Schedule | None = None,
                   now: dt.datetime | None = None) -> Tally:
    """One run of the writer at ``view``'s now (module docstring): every decision recorded in ``log``, at each of
    ``horizons``. ``wired`` is the executor's schedule of a DEV or BACKTEST run wired in code (no ``config_loaded``
    record), never used for another mode; ``now`` is each append's ``written_at`` (the ledger's wall clock when None).
    Returns the ``Tally``. A tally that does not reconcile is a fault of the writer itself and raises ``RuntimeError``;
    each record it wrote was checked by the ledger, and stays."""
    found = _horizons(horizons)
    if wired is not None and type(wired) is not Schedule:
        raise TypeError("wired is the executor's velocity.engine.costs.Schedule, or None")
    if type(policy) is not Policy:
        raise TypeError("policy is a velocity.engine.outcome_writer.Policy")
    closed = view.last_closed_session()
    chains = _chains(log)
    run = None if closed is None else _Run(log, view, calendar, closed, policy, _configs(log), wired, now)
    past: dict[tuple[str, int], str] = {}  # the past pairs, in ledger order, each with its action's key
    rows: dict[str, Counter[str]] = {action: Counter() for action in MEASURABLE}  # by_action's counts
    total = before = 0
    not_yet: Counter[str] = Counter()
    defects: list[Defect] = []
    failed: list[Defect] = []
    written: Counter[str] = Counter()
    for decision in list(log.records("decision")):  # read once: the loop appends to the same ledger
        action = decision.get("action")
        key = action if action in MEASURABLE else OTHER
        row = rows.setdefault(key, Counter())
        for horizon in found:
            total += 1
            pair = (decision["decision_id"], horizon)
            chain = chains.get(pair)
            current = chain[-1] if chain else None
            try:
                if current is not None:  # an outcome means its horizon had ended when it was measured
                    past[pair] = key
                    if current["status"] == "CENSORED" and run is not None and run.repair(decision, horizon, current):
                        written["REMEASURED"] += 1
                    continue
                if key == OTHER:
                    raise _Unresolved("DEFECT", f"its action {action!r} is not one of Velocity's decisions")
                days = _window(decision, calendar, horizon)
                if run is None or days[-1] > run.closed:
                    before += 1
                    row["before"] += 1
                    continue
                past[pair] = key
                written[run.first(decision, horizon, days)] += 1
            except _Unresolved as left:
                past[pair] = key
                if current is not None:  # it stays censored: its repair could not be written
                    failed.append(Defect(pair[0], horizon, left.why, left.limit))
                elif left.verdict == "NOT_YET":
                    not_yet[left.why] += 1
                    row["not_yet"] += 1
                else:
                    defects.append(Defect(pair[0], horizon, left.why, left.limit))
                    row["defects"] += 1
    status, by_reason, over = _censorings(_chains(log), past)
    for pair, key in past.items():
        rows[key]["past"] += 1
        if pair in status:
            rows[key][status[pair].lower()] += 1  # measured or censored
    measured = sum(1 for s in status.values() if s == "MEASURED")
    tally = Tally(closed, found, total, len(past), before, measured,
                  len(status) - measured, {why: not_yet[why] for why in NOT_YET}, tuple(defects), dict(by_reason),
                  tuple(over), dict(written), tuple(failed),
                  {key: {count: row[count] for count in COUNTS} for key, row in rows.items()})
    if not tally.reconciles:
        raise RuntimeError(f"the outcome writer's tally does not reconcile: {tally}")
    return tally
