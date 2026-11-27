"""Ticker collisions in the decision journal (S11-P03; Remy's T3 note of 2026-11-05, ask 2; ADR-010 point 8, cost T3).

T3: while another company's run, as new as the security's or newer, is fresh on its ticker and framework, the entry
rules and the risk gate keep the security's BUY at ``RESEARCH_AMBIGUOUS``, at most ``stale_days`` from that run's
generation. One such run is a pause that ends by itself. A second other-company run that arrives while the first still
blocks the same name, and is newer, chains the veto past the first run's end, and the name can stay off the book. That
is a **ticker collision**: another company's reports reach the archive under a US ticker of the list. It is fixed at
the source (the list or the producer's mapping), never by loosening the gate.

``ticker_collisions`` reads entry.v1's decision lines (``runner.run``'s journal, or the same lines read back), using
the competing runs a ``RESEARCH_AMBIGUOUS`` decision records (``research["competing_runs"]``,
``provider.competing_runs``). A run ``n`` chains a run ``b`` when ``b`` was known first, was still fresh when ``n``
became known, and ``n`` stays fresh longer (``b.known_at <= n.known_at <= b.stale_after < n.stale_after``):
- **at one close:** a decision names both;
- **across closes:** ``b`` was named by the security's previous decision that named any run, with only
  ``RESEARCH_AMBIGUOUS`` decisions since. This finds the other company's rerun that replaced its own blocking run,
  which no single close shows (the provider serves one run per company). Any other decision of the name (a BUY, a
  WATCH, a HOLD) ends the chain.
A run is told apart by its ``run_id`` with its file's ``sha256``: the decision record masks account-shaped text, so
two runs' ids can read the same (Juno's S11-P03 round 8, R8-1). Each arriving run is reported once per security. Two
runs generated together (one company's two frameworks) are one pause, not a chain. A competing run that carries the
decision's own security id (the security's ISIN run that may have replaced its ISIN-less one) is the security's own,
not another company's: it neither blocks nor arrives (Juno's S11-P03 round-3 review, R3-2). A rerun of the security's
own company that Velocity cannot tell apart (X5: a wrong ISIN under a name written another way) or an ISIN change
carries no id, so it looks the same, and it too is fixed at the source. A line whose competing runs cannot be read is
skipped and named, never the end of the report, and it ends the name's chain. A ``RESEARCH_AMBIGUOUS`` line whose
decision could not record its competing runs (``competing_runs_error``) is listed in ``skipped`` with that error, so a
gap in the record is never silent; the name was still blocked at that close, so its chain goes on (Juno's S11-P03
round-3 review, R3-5).

Reporting, not decision code (``velocity.reporting``): no rule reads its answer, and the seam scan keeps decision code
from importing it.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from velocity.research.provider import run_label

AMBIGUOUS = "RESEARCH_AMBIGUOUS"


@dataclass(frozen=True)
class TickerCollision:
    session: str
    security_id: str
    decision_id: str  # the first decision that shows it
    blocking: Mapping[str, object]  # the run that still blocked the name
    arriving: Mapping[str, object]  # the newer run that arrived while it did

    @property
    def text(self) -> str:
        return (f"{self.session} {self.security_id}: ticker collision. Run {self.arriving['run_id']} of "
                f"{run_label(self.arriving)} became known {self.arriving['known_at']} while run "
                f"{self.blocking['run_id']} of {run_label(self.blocking)} still blocked the name (fresh until "
                f"{self.blocking['stale_after']}). Fix it at the source (the list or the producer's mapping); the "
                "gate stays as it is (ADR-010 point 8, T3).")


@dataclass(frozen=True)
class CollisionReport:
    collisions: tuple[TickerCollision, ...]
    skipped: tuple[str, ...]  # decision lines whose competing runs could not be read or recorded, each with why


@dataclass(frozen=True)
class _Run:
    known_at: dt.datetime
    run_id: str
    stale_after: dt.datetime
    record: Mapping[str, object]
    sha256: str = ""  # the run's file hash ("" when the line names none)

    @property
    def key(self) -> tuple[str, str]:
        """Which run this is: its id with its file's hash, since a masked id ("DU*****21_LHX_S2601") can name two runs
        (Juno's S11-P03 round 8, R8-1)."""
        return self.run_id, self.sha256


class _NotRecorded(Exception):
    """A RESEARCH_AMBIGUOUS decision that could not record its competing runs (``competing_runs_error``)."""


def _competing(line: Mapping[str, Any]) -> list[_Run] | None:
    """The competing runs a RESEARCH_AMBIGUOUS decision names that do not carry the decision's security id, oldest
    known first; None for any other decision. Raises on a record it cannot read, and ``_NotRecorded`` when the decision
    says its record could not be made (R3-5)."""
    if AMBIGUOUS not in {r.get("code") for r in line.get("reasons") or ()}:
        return None
    research = line.get("research") or {}
    if research.get("competing_runs_error") is not None:
        raise _NotRecorded(f"the competing runs could not be recorded ({research['competing_runs_error']})")
    own = line.get("security_id")
    out = []
    for run in research.get("competing_runs") or ():
        if own is not None and run.get("security_id") == own:  # the security's own run: no other company (R3-2)
            continue
        known, stale = dt.datetime.fromisoformat(run["known_at"]), dt.datetime.fromisoformat(run["stale_after"])
        if known.utcoffset() is None or stale.utcoffset() is None:
            raise ValueError("a competing run's times are naive (ADR-008)")
        out.append(_Run(known, str(run["run_id"]), stale, run, str(run.get("sha256") or "")))
    return sorted(out, key=lambda r: (r.known_at, r.key))


def ticker_collisions(journal: Iterable[Mapping[str, Any]]) -> CollisionReport:
    """Every ticker collision in ``journal``'s decision lines, in the order first seen (module docstring)."""
    found: list[TickerCollision] = []
    skipped: list[str] = []
    before: dict[str, list[_Run]] = {}  # security -> the competing runs of its chain's latest naming decision
    reported: set[tuple[str, tuple[str, str]]] = set()  # (security, arriving run's key): each once
    for line in journal:
        if line.get("kind") != "decision":
            continue
        sid = str(line.get("security_id"))
        try:
            named = _competing(line)
        except _NotRecorded as gap:  # blocked, with no record of why: named in skipped, and the chain goes on (R3-5)
            skipped.append(f"{line.get('decision_id')}: {gap}")
            continue
        except Exception as exc:  # one bad line is skipped and named, and the name's chain starts again
            skipped.append(f"{line.get('decision_id')}: {type(exc).__name__}: {exc}")
            before[sid] = []
            continue
        if named is None:  # not blocked: the chain ends
            before[sid] = []
            continue
        if not named:  # blocked, no other company's run named (the ISIN-split case, its own runs): the chain goes on
            continue
        pool = sorted({r.key: r for r in (*before.get(sid, []), *named)}.values(),
                      key=lambda r: (r.known_at, r.key))
        for run in named:
            if (sid, run.key) in reported:
                continue
            blocker = next((b for b in pool if b.key != run.key
                            and b.known_at <= run.known_at <= b.stale_after < run.stale_after), None)
            if blocker is not None:
                reported.add((sid, run.key))
                session = line.get("as_of", line.get("session"))  # velocity.decision.v1; "session" before S11-P09
                found.append(TickerCollision(str(session), sid, str(line.get("decision_id")), blocker.record,
                                             run.record))
        before[sid] = named
    return CollisionReport(tuple(found), tuple(skipped))
